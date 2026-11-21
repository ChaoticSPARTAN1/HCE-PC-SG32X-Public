"""Check source world shader bindings and supported bitmap planes offline."""
from collections import Counter
from pathlib import Path
import argparse
import json
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from installer import bitmaps, cache, core, materials, world
from installer.layouts import LayoutCatalog


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xbox-input", required=True)
    parser.add_argument("--pc-input", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    if not any(output.is_relative_to((ROOT / name).resolve()) for name in ("build", "private")):
        raise SystemExit("Development reports must remain under ignored build/ or private/")
    if output.exists():
        raise SystemExit("Choose a new evidence directory")
    context = core.StageContext(core.Plan(args.xbox_input, args.pc_input, str(output)))
    token = core.Cancellation()
    result = core.hash_inputs(context, token)
    if result.status != core.Status.OK:
        raise SystemExit(result.status.value + ": " + result.detail)
    expected = {f["alias"]: f["sha256"] for f in context.state["input_manifest"]["files"]}
    schemas, scenes, encodings = LayoutCatalog(), [], Counter()
    resource = next(o for o in context.state["observations"] if o.file.resource_type == 1)
    started = time.monotonic()
    with bitmaps.ResourceSession(resource, expected[resource.file.alias]) as external:
        for observation in context.state["observations"]:
            if observation.file.kind != 1:
                continue
            document = cache.read_cache(observation, expected[observation.file.alias])
            geometry = world.decode_geometry(document, schemas)
            shader_ids = {m.shader_datum for bsp in geometry for m in bsp.materials if m.shader_datum != 0xFFFFFFFF}
            shaders = tuple(materials.read_shader(document, datum, schemas) for datum in sorted(shader_ids))
            bitmap_ids = {datum for shader in shaders for datum in shader.bitmap_datums}
            bitmap_ids.update(b.lightmap_bitmap_datum for b in geometry if b.lightmap_bitmap_datum != 0xFFFFFFFF)
            decoded, unsupported = [], []
            for datum in sorted(bitmap_ids):
                for record in bitmaps.records(document, datum, schemas):
                    identity = {"datum": datum, "index": record.index, "format": record.format,
                                "width": record.width, "height": record.height, "type": record.type}
                    try:
                        plane = bitmaps.decode_plane(document, record, external=external)
                        encodings[(observation.header["version"], record.format)] += 1
                        decoded.append({**identity, **{k: v for k, v in plane.items() if k != "rgba"}})
                    except bitmaps.BitmapUnsupported as error:
                        unsupported.append({**identity, "reason": str(error)})
            scenes.append({"alias": observation.file.alias, "shaders": len(shaders),
                           "shader_groups": dict(Counter(s.group for s in shaders)),
                           "bound_bitmaps": len(bitmap_ids), "decoded_base_planes": decoded,
                           "unsupported_planes": unsupported})
            print(observation.file.alias + ": " + str(len(decoded)) + " decoded planes; " +
                  str(len(unsupported)) + " explicitly unsupported", flush=True)
    report = {"source_manifest_digest": context.state["source_manifest_digest"], "maps": scenes,
              "decoded_encodings": [{"version": key[0], "format": key[1], "count": count}
                                    for key, count in sorted(encodings.items())],
              "elapsed_seconds": round(time.monotonic() - started, 3),
              "scope": "source shader metadata and 2D base planes only; no final shading, palette or target visual acceptance"}
    output.mkdir(parents=True)
    (output / "material-summary.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
