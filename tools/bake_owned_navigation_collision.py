"""Bake a source BSP-space navigation guard, not complete collision physics."""
from pathlib import Path
import argparse
import hashlib
import json
import math
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from installer import cache, collision, core, inputs, layouts, tagrecords


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--xbox-input', required=True)
    parser.add_argument('--pc-input', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    inputs._reject_reparse(args.output)
    output = args.output.resolve()
    if output.exists() or not output.is_relative_to(ROOT / 'build'):
        raise SystemExit('Use a new owning build directory')
    context = core.StageContext(core.Plan(args.xbox_input, args.pc_input, str(output)))
    result = core.hash_inputs(context, core.Cancellation())
    if result.status != core.Status.OK:
        raise SystemExit(result.detail)
    expected = {f['alias']: f['sha256'] for f in context.state['input_manifest']['files']}
    observation = next(o for o in context.state['observations'] if o.file.alias == 'xbox/beavercreek.map')
    document = cache.read_cache(observation, expected[observation.file.alias])
    schemas = layouts.LayoutCatalog()
    bsps = collision.decode_collision(document, schemas)
    if len(bsps) != 1 or len(bsps[0].trees) != 1:
        raise SystemExit('One complete source collision partition is required')
    tree = bsps[0].trees[0]
    nodes, planes = bytearray(), bytearray()
    for plane, back, front in tree.nodes3d:
        collapse = lambda child: child if child == 0xffffffff or not child & 0x80000000 else 0x80000000
        nodes.extend(struct.pack('>3I', plane, collapse(back), collapse(front)))
    max_norm_error = 0
    for nx, ny, nz, distance in tree.planes:
        normal = tuple(round(value * (1 << 30)) for value in (nx, ny, nz))
        dist = round(distance * 65536)
        error = abs(sum(value * value for value in normal) - (1 << 60))
        if (any(abs(value) > 1 << 30 for value in normal) or error > 1 << 38 or
                sum(abs(value) for value in normal) > (1 << 31) - 1 or abs(dist) > 1 << 27):
            raise SystemExit('Plane exceeds the reviewed fixed-point navigation domain')
        max_norm_error = max(max_norm_error, error)
        planes.extend(struct.pack('>4i', *normal, dist))
    total = 32 + len(nodes) + len(planes)
    packet = struct.pack('>8I', 0x4e434231, 1, len(tree.nodes3d), len(tree.planes),
                         32, 32 + len(nodes), total, 4) + nodes + planes
    biped_tag = next(t for t in document.tags if t.group == 'bipd' and t.path == 'characters\\cyborg_mp\\cyborg_mp')
    record = tagrecords.read_tag(document, biped_tag.datum, schemas)
    wanted = ('collision radius', 'standing collision height', 'standing camera height')
    biped = {f['name']: f['values'][0] for f in record.fields if f['name'] in wanted}
    output.mkdir(parents=True)
    (output / 'navigation.ncb').write_bytes(packet)
    report = {'source_alias': observation.file.alias, 'source_sha256': expected[observation.file.alias],
              'source_manifest_digest': context.state['source_manifest_digest'],
              'packet_sha256': hashlib.sha256(packet).hexdigest(), 'packet_bytes': len(packet),
              'nodes': len(tree.nodes3d), 'planes': len(tree.planes), 'source_leaves': len(tree.leaves),
              'maximum_quantized_norm_squared_error': max_norm_error, 'conservative_margin_q16': 4,
              'source_biped': biped, 'source_biped_datum': biped_tag.datum,
              'scope': 'all source BSP3D partition nodes/planes; NULL is blocked by navigation policy; leaves collapse to known space; BSP2D/surface collision, thin geometry and full physics are not implemented'}
    (output / 'navigation-recipe.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':main()
