"""Validate full selected source geometry; does not build a game image."""
from pathlib import Path
import argparse
import json
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from installer import cache, core, world, visibility, collision, placements
from installer.layouts import LayoutCatalog


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xbox-input", required=True)
    parser.add_argument("--pc-input", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--visibility", action="store_true")
    parser.add_argument("--collision", action="store_true")
    parser.add_argument("--placements", action="store_true")
    args = parser.parse_args()
    output = args.output.resolve()
    if not any(output.is_relative_to((ROOT / name).resolve()) for name in ("build", "private")):
        raise SystemExit("Development reports must stay under ignored build/ or private/")
    context = core.StageContext(core.Plan(args.xbox_input, args.pc_input, str(output)))
    token = core.Cancellation()
    result = core.hash_inputs(context, token)
    if result.status != core.Status.OK:
        raise SystemExit(result.status.value + ": " + result.detail)
    expected = {f["alias"]: f["sha256"] for f in context.state["input_manifest"]["files"]}
    schemas = LayoutCatalog()
    records = []
    started = time.monotonic()
    for observation in context.state["observations"]:
        if observation.file.kind != 1:
            continue
        document = cache.read_cache(observation, expected[observation.file.alias], token.is_cancelled)
        geometry = world.decode_geometry(document, schemas, token.is_cancelled)
        record = {"alias": observation.file.alias, "bsps": [g.summary() for g in geometry]}
        if args.visibility:
            record["visibility"] = [v.summary() for v in visibility.decode_visibility(document, schemas,
                                                                                     token.is_cancelled)]
        if args.collision:
            record["collision"] = [c.summary() for c in collision.decode_collision(document, schemas,
                                                                                   token.is_cancelled)]
        if args.placements:
            record["placements"] = placements.decode_placements(document, schemas, token.is_cancelled).summary()
        records.append(record)
        print(observation.file.alias + ": " + str(sum(len(g.surfaces) for g in geometry)) + " source surfaces")
        del geometry, document
    report = {"map_count": len(records), "maps": records,
              "source_manifest_digest": context.state["source_manifest_digest"],
              "elapsed_seconds": round(time.monotonic() - started, 3),
              "scope": "full referenced source geometry and bindings only; no runtime or full visual acceptance"}
    output.mkdir(parents=True, exist_ok=True)
    destination = output / "geometry-summary.json"
    if destination.exists():
        raise SystemExit("Choose a new output directory; prior evidence is immutable")
    destination.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("Geometry-validated maps: " + str(len(records)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
