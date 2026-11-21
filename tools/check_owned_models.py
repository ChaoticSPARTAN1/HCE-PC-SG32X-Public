"""Validate all owned compiled model LOD streams without generating sprites."""
from pathlib import Path
import argparse
import json
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from installer import cache, core, inputs, models
from installer.layouts import LayoutCatalog


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xbox-input", required=True)
    parser.add_argument("--pc-input", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    inputs._reject_reparse(args.output)
    output = args.output.resolve()
    if not any(output.is_relative_to((ROOT / name).resolve()) for name in ("build", "private")) or output.exists():
        raise SystemExit("Use a new ignored project build/ or private/ directory")
    context = core.StageContext(core.Plan(args.xbox_input, args.pc_input, str(output)))
    result = core.hash_inputs(context, core.Cancellation())
    if result.status != core.Status.OK:
        raise SystemExit(result.status.value + ": " + result.detail)
    expected = {f["alias"]: f["sha256"] for f in context.state["input_manifest"]["files"]}
    schemas, scenes = LayoutCatalog(), []
    started = time.monotonic()
    for observation in context.state["observations"]:
        if observation.file.resource_type:
            continue
        document = cache.read_cache(observation, expected[observation.file.alias])
        records = []
        for tag in document.tags:
            if tag.group in ("mode", "mod2"):
                records.append(models.decode_model(document, tag.datum, schemas).summary())
        scenes.append({"alias": observation.file.alias, "models": records})
        print(observation.file.alias + ": " + str(len(records)) + " source models validated", flush=True)
    report = {"source_manifest_digest": context.state["source_manifest_digest"], "caches": scenes,
              "elapsed_seconds": round(time.monotonic() - started, 3),
              "scope": "all source LOD mesh streams and hierarchy/LOD bounds; no sprite, animation, target fit or visual acceptance"}
    output.mkdir(parents=True)
    (output / "model-summary.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
