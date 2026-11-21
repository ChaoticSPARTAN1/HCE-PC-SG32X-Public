"""Build a conservative complete-source Battle Creek hierarchy for target profiling."""
from pathlib import Path
import argparse
import hashlib
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from installer import cache, core, inputs, spatial, world
from installer.layouts import LayoutCatalog, LOCK_SHA256


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--xbox-input', required=True)
    parser.add_argument('--pc-input', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--leaf-size', type=int, default=8)
    args = parser.parse_args()
    inputs._reject_reparse(args.output)
    output = args.output.resolve()
    if not any(output.is_relative_to(ROOT / name) for name in ('build', 'private')) or output.exists():
        raise SystemExit('Choose a new ignored project build/ or private/ directory')
    context = core.StageContext(core.Plan(args.xbox_input, args.pc_input, str(output)))
    result = core.hash_inputs(context, core.Cancellation())
    if result.status != core.Status.OK:raise SystemExit(result.detail)
    observation = next(o for o in context.state['observations'] if o.file.alias == 'xbox/beavercreek.map')
    source = next(f for f in context.state['input_manifest']['files'] if f['alias'] == observation.file.alias)
    document = cache.read_cache(observation, source['sha256'])
    bsps = world.decode_geometry(document, LayoutCatalog())
    if len(bsps) != 1:raise SystemExit('This diagnostic recipe expects exactly one original BSP')
    tree = spatial.build_bvh(bsps[0], args.leaf_size)
    data = tree.binary()
    report = {'source_alias': observation.file.alias, 'source_sha256': source['sha256'],
              'layout_lock_sha256': LOCK_SHA256, 'faces': len(tree.face_indices),
              'nodes': len(tree.nodes), 'leaf_size': tree.leaf_size, 'max_depth': tree.max_depth,
              'binary_sha256': hashlib.sha256(data).hexdigest(), 'binary_bytes': len(data),
              'producer_sha256': hashlib.sha256((ROOT / 'installer/spatial.py').read_bytes()).hexdigest(),
              'scope': 'complete source topology; conservative outward Q16 bounds; target culling and FPS unqualified'}
    output.mkdir(parents=True)
    (output / 'world.bvh').write_bytes(data)
    (output / 'bvh-recipe.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report, indent=2))
    return 0


if __name__ == '__main__':raise SystemExit(main())
