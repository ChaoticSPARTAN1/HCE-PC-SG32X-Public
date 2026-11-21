"""Stage the pinned Chaotic 32X core as a local openFPGA homebrew package."""

import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
LOCK = Path(__file__).with_name("pocket_core_lock.json")
SOURCE_CORE = "Cores/Chaotic.32X"
SHORTNAME = "32XProbe"
PLATFORM = "chaotic32xprobe"
DISPLAY_NAME = "Chaotic 32X Probe"
CORE = f"Cores/Chaotic.{SHORTNAME}"
ASSETS = f"Assets/{PLATFORM}/common"
DATA_NAME = "SD-MAP-PROBE.DAT"


def checked_bytes(path, expected):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"SHA-256 mismatch: {path.name}")
    return data


def metadata_bytes(value):
    return (json.dumps(value, indent=4) + "\n").encode("ascii")


def stage(core_project, output, local_probe_data=None):
    lock = json.loads(LOCK.read_bytes())
    checked_bytes(core_project / lock["fit_report"]["path"], lock["fit_report"]["sha256"])
    checked_bytes(core_project / lock["build_bitstream"], lock["core_files"][f"{SOURCE_CORE}/bitstream.rbf_r"])
    for relative, expected in lock["build_sources"].items():
        checked_bytes(core_project / relative, expected)
    packaged = core_project / lock["packaged_source"]
    files = {
        relative: checked_bytes(packaged / relative, expected)
        for relative, expected in lock["core_files"].items()
    }
    core_path = f"{SOURCE_CORE}/core.json"
    core_json = json.loads(files[core_path])
    core = core_json["core"]
    meta = core["metadata"]
    if (f"Cores/{meta['author']}.{meta['shortname']}" != SOURCE_CORE or
            meta["platform_ids"] != ["chaotic32x"] or meta["version"] != lock["core_version"] or
            core["cores"][0]["filename"] != "bitstream.rbf_r"):
        raise ValueError("Packaged core identity differs from the verified profile")
    meta.update(shortname=SHORTNAME, platform_ids=[PLATFORM], description="32X homebrew SD streaming probe")
    files[core_path] = metadata_bytes(core_json)

    data_path = f"{SOURCE_CORE}/data.json"
    data = json.loads(files[data_path])
    slots = data["data"]["data_slots"]
    if [slot["id"] for slot in slots] != [0, 10, 20, 21, 22, 30]:
        raise ValueError("Unexpected Pocket data slots")
    stream = slots[-1]
    if (not stream.get("deferload") or stream["required"] or
            stream["parameters"] != "0x8" or stream["address"] != "0x20000000"):
        raise ValueError("Expected optional read-only deferred stream data")
    stream.update(filename=DATA_NAME, extensions=["dat"])
    files[data_path] = metadata_bytes(data)

    info_path = f"{SOURCE_CORE}/info.txt"
    info = files[info_path].decode("ascii").splitlines()
    for index, line in enumerate(info):
        if line.startswith("ROMs, BIOS and the stream file "):
            info[index] = f"ROMs, BIOS and {DATA_NAME} go in {ASSETS}."
        elif line.startswith("homebrew (development build)."):
            info[index] = f'homebrew (development build). Its own "{DISPLAY_NAME}" entry uses its own folder:'
    info = [line.replace("Assets/chaotic32x/common", ASSETS)
            for line in info if not line.startswith("Written with ")]
    files[info_path] = ("\n".join(info) + "\n").encode("ascii")

    platform_path = "Platforms/chaotic32x.json"
    platform = json.loads(files[platform_path])
    platform["platform"]["name"] = DISPLAY_NAME
    files[platform_path] = metadata_bytes(platform)
    files = {
        relative.replace(SOURCE_CORE, CORE).replace("chaotic32x.", PLATFORM + "."): content
        for relative, content in files.items()
    }

    if local_probe_data is not None:
        probe = lock["probe"]
        fixture = checked_bytes(local_probe_data, probe["payload_sha256"])
        for offset, length, expected in probe["payload_extents"]:
            if hashlib.sha256(memoryview(fixture)[offset:offset + length]).hexdigest() != expected:
                raise ValueError(f"Synthetic probe extent mismatch at byte {offset}")
        files[f"{ASSETS}/{DATA_NAME}"] = fixture
        probe_rom = Path(probe["path"])
        files[f"{ASSETS}/Chaotic 32X Stream Probe/{probe_rom.name}"] = checked_bytes(
            core_project / probe_rom, probe["rom_sha256"]
        )

    build = (ROOT / "build").resolve()
    output = output.resolve()
    if output == build or not output.is_relative_to(build) or output.exists():
        raise ValueError("Use a fresh project build subdirectory")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".pocket-core-", dir=output.parent) as temporary:
        pending = Path(temporary) / "package"
        inventory = {}
        for relative, content in files.items():
            path = pending / "sdcard" / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            expected = hashlib.sha256(content).hexdigest()
            checked_bytes(path, expected)
            inventory[relative] = {"bytes": len(content), "sha256": expected}
        receipt = {
            "core_version": lock["core_version"],
            "upstream_base": lock["upstream_base"],
            "hardware_submodule": lock["hardware_submodule"],
            "fit_report_sha256": lock["fit_report"]["sha256"],
            "fitter_seed": lock["fitter_seed"],
            "build_source_sha256": lock["build_sources"],
            "metadata_inputs": {
                relative: lock["core_files"][relative]
                for relative in (core_path, data_path, info_path, platform_path)
            },
            "core_id": CORE.split("/", 1)[1],
            "platform": PLATFORM,
            "stream_slot": {"id": 30, "filename": DATA_NAME, "read_only": True},
            "local_probe": local_probe_data is not None,
            "files": inventory,
        }
        (pending / "stage-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="ascii")
        pending.rename(output)
    return len(inventory)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core-project", required=True, type=Path, help="Local FPGA project with a packaged core")
    parser.add_argument("--output", required=True, type=Path, help="Fresh subdirectory under this project's build folder")
    parser.add_argument("--local-probe-data", type=Path, help="Include the known synthetic probe and payload for local use")
    args = parser.parse_args()
    try:
        count = stage(args.core_project, args.output, args.local_probe_data)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"Pocket core staging failed: {error}\n")
    print(f"Staged and verified {count} files. See {args.output / 'stage-receipt.json'}.")


if __name__ == "__main__":
    main()
