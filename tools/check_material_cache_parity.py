"""Rebuild the partial source material stage twice and verify private cache parity."""
from dataclasses import asdict
from pathlib import Path
import argparse
import hashlib
import json
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from installer import bitmaps, core, inputs, stagecache

PRODUCERS = ("installer/core.py", "installer/inputs.py", "installer/cache.py", "installer/layouts.py",
             "installer/world.py", "installer/visibility.py", "installer/collision.py", "installer/placements.py",
             "installer/materials.py", "installer/tagrecords.py", "installer/bitmaps.py", "installer/stagecache.py",
             "tools/check_material_cache_parity.py")


def artifacts(context):
    metadata = {
        "scope": "partial source material base planes; not a game pack",
        "recipe": context.state["material_recipe"],
        "shaders": {alias: [asdict(record) for record in records]
                    for alias, records in sorted(context.state["world_shaders"].items())},
        "bitmaps": {alias: {str(datum): [asdict(record) for record in records]
                            for datum, records in sorted(groups.items())}
                    for alias, groups in sorted(context.state["world_bitmap_records"].items())},
        "planes": [{"alias": key[0], "datum": key[1], "index": key[2], "mip": key[3], **value}
                   for key, value in sorted(context.state["world_bitmap_planes"].items())],
        "unsupported": context.state["world_material_unsupported"],
    }
    result = {"source-material-metadata.json": stagecache.canonical(metadata)}
    for (digest, width, height), rgba in context.state["world_image_pool"].items():
        result["rgba_" + digest + "_" + str(width) + "x" + str(height) + ".bin"] = rgba
    return result


def identities(payloads):
    return {name: {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            for name, data in sorted(payloads.items())}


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
    producer_pin = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in PRODUCERS}
    codec = bitmaps.codec_identity()
    tool_digest = hashlib.sha256(stagecache.canonical({"producers": producer_pin, "codec": codec})).hexdigest()
    recipe_digest = hashlib.sha256(stagecache.canonical({"schema": 1, "stage": "source-material-base",
                                                        "palette_or_grading": False, "levels": "base-only"})).hexdigest()
    stores, receipts, source_digest, reference = [], [], None, None
    started = time.monotonic()
    for name in ("clean-a", "clean-b"):
        plan = core.Plan(args.xbox_input, args.pc_input, str(output))
        context = core.StageContext(plan)
        result = core.canonical_materials(context, core.Cancellation())
        if result.stage != "canonical_materials" or result.status != core.Status.NOT_IMPLEMENTED:
            raise SystemExit(result.status.value + ": " + result.stage + ": " + result.detail)
        digest = context.state["source_manifest_digest"]
        if source_digest is not None and digest != source_digest:
            raise SystemExit("Owned sources changed between independent clean runs")
        source_digest = digest
        if producer_pin != {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in PRODUCERS}:
            raise SystemExit("Source producer code changed during parity validation")
        if bitmaps.codec_identity() != codec:
            raise SystemExit("Bitmap codec changed during parity validation")
        payloads = artifacts(context)
        current = identities(payloads)
        if reference is not None and current != reference:
            raise SystemExit("Independent clean source-stage bytes differ")
        reference = current
        key = core.dag_key((source_digest,), tool_digest, recipe_digest, {"scope": "source-material-base"})
        store = stagecache.StageStore(output / name)
        receipt = store.commit(key, "source-material-base", payloads)
        stores.append(store)
        receipts.append(receipt)
        print(name + ": " + str(len(payloads)) + " source-stage artifacts verified", flush=True)
        del context, payloads
    if receipts[0] != receipts[1]:
        raise SystemExit("Independent stage manifests differ")
    incremental = stores[0].load(receipts[0])
    if identities(incremental) != reference:
        raise SystemExit("Incremental cache differs from independent clean source-stage bytes")
    report = {"source_stage_parity": True, "full_game_parity": False, "conversion_complete": False,
              "source_manifest_digest": source_digest, "producer_pin": producer_pin, "codec": codec,
              "stage_receipt": asdict(receipts[0]), "artifacts": reference,
              "artifact_bytes": sum(item["bytes"] for item in reference.values()),
              "elapsed_seconds": round(time.monotonic() - started, 3),
              "scope": "two independent material base-plane reads/conversions and one verified cache reuse; remaining formats/mips/shading/game install unfinished"}
    (output / "parity-summary.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("PASS independent clean/clean/cache source-stage byte parity; game conversion incomplete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
