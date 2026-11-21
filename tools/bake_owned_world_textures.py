"""Bake source-bound Battle Creek preview charts; this does not install a game."""
from pathlib import Path
import argparse
import hashlib
import json
import struct
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from installer import bitmaps, cache, core, inputs, texturebake, world
from installer.layouts import LayoutCatalog, LOCK_SHA256


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xbox-input", required=True)
    parser.add_argument("--pc-input", required=True)
    parser.add_argument("--scene", type=Path, required=True)
    parser.add_argument("--scene-sha256", required=True)
    parser.add_argument("--patch-size", type=int, choices=(16, 32), default=16)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--p8-palette", type=Path)
    parser.add_argument("--p8-palette-sha256")
    args = parser.parse_args()
    if bool(args.p8_palette) != bool(args.p8_palette_sha256):
        raise SystemExit("Palette path and exact identity must be supplied together")
    palette = bitmaps.read_p8_palette(args.p8_palette, args.p8_palette_sha256) if args.p8_palette else None
    for path in (args.scene, args.output):
        inputs._reject_reparse(path)
    scene_path, output = args.scene.resolve(), args.output.resolve()
    if (not scene_path.is_relative_to(ROOT / 'build') or
            not any(output.is_relative_to(ROOT / name) for name in ('build', 'private')) or output.exists()):
        raise SystemExit("Use a pinned ignored scene and a new ignored output directory")
    scene = scene_path.read_bytes()
    if hashlib.sha256(scene).hexdigest() != args.scene_sha256 or len(scene) < 64:
        raise SystemExit("Source scene identity mismatch")
    header = struct.unpack_from('>16I', scene)
    if (header[:3] != (0x574c4435, 1, len(scene)) or header[4] > 1 << 20 or header[6] > 252 or
            header[8] + header[4] * 16 > len(scene) or header[10] + header[6] * 2 > len(scene)):
        raise SystemExit("Source scene envelope is invalid")
    colors = struct.unpack_from('>' + str(header[6]) + 'H', scene, header[10])
    flat_words = []
    for face in range(header[4]):
        index = struct.unpack_from('>I', scene, header[8] + face * 16 + 12)[0]
        if index >= len(colors):
            raise SystemExit("Source scene flat color index is invalid")
        flat_words.append(colors[index])
    context = core.StageContext(core.Plan(args.xbox_input, args.pc_input, str(output)))
    result = core.hash_inputs(context, core.Cancellation())
    if result.status != core.Status.OK:
        raise SystemExit(result.status.value + ': ' + result.detail)
    observation = next(o for o in context.state['observations'] if o.file.alias == 'xbox/beavercreek.map')
    source = next(f for f in context.state['input_manifest']['files'] if f['alias'] == observation.file.alias)
    document = cache.read_cache(observation, source['sha256'])
    schemas = LayoutCatalog()
    bsps = world.decode_geometry(document, schemas)
    if len(bsps) != 1 or len(bsps[0].surfaces) != len(flat_words):
        raise SystemExit("Scene and full source BSP coverage disagree")
    bsp = bsps[0]
    checked = set()
    for material in bsp.materials:
        for face in range(material.first_surface, material.first_surface + material.surface_count):
            triangle = struct.unpack_from('>3I', scene, header[8] + face * 16)
            for index, local in zip(triangle, bsp.surfaces[face]):
                if index >= header[3] or header[7] + (index + 1) * 28 > len(scene):
                    raise SystemExit("Scene vertex reference exceeds its source stream")
                point = struct.unpack_from('>3i', scene, header[7] + index * 28)
                if any(abs(value / 65536 - original) > 1 / 65536 for value, original in
                       zip(point, material.positions[local])):
                    raise SystemExit("Scene face order/positions differ from the full original source")
            checked.add(face)
    if checked != set(range(len(flat_words))):
        raise SystemExit("Source scene geometry coverage is incomplete")
    started = time.monotonic()
    baked = texturebake.bake_world_patches(document, bsp, schemas, flat_words, args.patch_size, p8_palette=palette)
    metadata = {"source_alias": observation.file.alias, "source_sha256": source['sha256'],
                "scene_sha256": args.scene_sha256, "layout_lock_sha256": LOCK_SHA256,
                "producer_sha256": {str(path.relative_to(ROOT)).replace('\\', '/'):
                                      hashlib.sha256(path.read_bytes()).hexdigest()
                                      for path in (ROOT / 'installer/texturebake.py', ROOT / 'installer/source_math.py')},
                "patch_size": args.patch_size, "palette_rgb555": baked.palette_rgb555,
                "face_records": baked.face_records, "quality": baked.quality,
                "patch_sha256": hashlib.sha256(baked.patch_bytes).hexdigest(),
                "elapsed_seconds": round(time.monotonic() - started, 3),
                "scope": "partial source material charts; target and retail appearance unqualified"}
    output.mkdir(parents=True)
    (output / 'patches.bin').write_bytes(baked.patch_bytes)
    (output / 'texture-recipe.json').write_text(json.dumps(metadata, indent=2), encoding='utf-8')
    print(json.dumps(baked.quality, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
