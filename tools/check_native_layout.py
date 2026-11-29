"""Audit the native 32X link outputs of a cartridge build without opening its ROM."""

import argparse
import hashlib
import json
from pathlib import Path
import re


HOST_START = 0x800
PROGRAM_START = 0x1000
DIRECTORY_START = 0x1F000
SDRAM_START = 0x06000000
SDRAM_END = SDRAM_START + 0x40000
ALIGNMENT = 4

MAP_SYMBOL = re.compile(r"^\s*(0x[0-9a-f]+)\s+(__load_end|__bss_start|__bss_end)\s*=\s*\.\s*$",
                        re.IGNORECASE | re.MULTILINE)
MAP_GUARD = re.compile(r"^\s*0x[0-9a-f]+\s+ASSERT\s*\(\s*\(\s*__bss_end\s*<\s*(0x[0-9a-f]+)\s*\),",
                       re.IGNORECASE | re.MULTILINE)


def link_addresses(text):
    symbols = {}
    for address, name in MAP_SYMBOL.findall(text):
        if name in symbols:
            raise ValueError(f"Duplicate {name} in target.map")
        symbols[name] = int(address, 16)
    if symbols.keys() != {"__load_end", "__bss_start", "__bss_end"}:
        raise ValueError("target.map is missing a load or BSS boundary")
    guards = MAP_GUARD.findall(text)
    if len(guards) != 1:
        raise ValueError("target.map must declare one exclusive static RAM limit")
    load, start, end = (symbols[name] for name in ("__load_end", "__bss_start", "__bss_end"))
    guard = int(guards[0], 16)
    if not SDRAM_START < load <= start <= end <= SDRAM_END or not SDRAM_START < guard <= SDRAM_END:
        raise ValueError("target.map addresses are outside the 32X SDRAM layout")
    if any(address % ALIGNMENT for address in (load, start, end)):
        raise ValueError("target.map load and BSS boundaries must be aligned")
    return load, end, guard


def program_boundary(assets):
    if not isinstance(assets, dict):
        raise ValueError("The receipt must list cartridge assets and their offsets")
    boundary = DIRECTORY_START
    reserved_by = "asset directory"
    for name, packet in sorted(assets.items()):
        if not isinstance(packet, dict) or type(packet.get("offset")) is not int:
            raise ValueError(f"Missing cartridge offset for {name}")
        offset = packet["offset"]
        if offset < PROGRAM_START:
            raise ValueError(f"Cartridge packet {name} starts inside the bootstrap window")
        if offset < boundary:
            boundary, reserved_by = offset, name
    return boundary, reserved_by


def budget(used, available):
    headroom = available - used
    return {"used_bytes": used, "limit_bytes": available, "headroom_bytes": headroom,
            "fits": headroom >= 0}


def check(directory, receipt_path=None):
    receipt_path = directory / "candidate-receipt.json" if receipt_path is None else receipt_path
    receipt = json.loads(receipt_path.read_bytes())
    if not isinstance(receipt, dict):
        raise ValueError("The candidate receipt must be an object")

    raw_program = (directory / "target.bin").stat().st_size
    host = (directory / "host.bin").stat().st_size
    if not raw_program or not host:
        raise ValueError("Native executable binaries must be nonempty")
    program = (raw_program + ALIGNMENT - 1) & -ALIGNMENT
    link_map = (directory / "target.map").read_text(encoding="utf-8")
    load, end, guard = link_addresses(link_map)
    static_ram = end - SDRAM_START
    if program != load - SDRAM_START:
        raise ValueError("target.bin size disagrees with the load extent in target.map")
    for field, expected in (("program_bytes", program), ("static_ram_end", static_ram)):
        if type(receipt.get(field)) is not int or receipt[field] != expected:
            raise ValueError(f"Receipt {field} disagrees with the linked artifacts")

    boundary, reserved_by = program_boundary(receipt.get("assets"))
    # The linker asserts an exclusive address, so the last valid aligned end
    # is below the guard even when the guard itself is aligned.
    static_limit = ((guard - 1) & -ALIGNMENT) - SDRAM_START
    regions = {
        "m68k": budget(host, PROGRAM_START - HOST_START),
        "sh2": {**budget(program, boundary - PROGRAM_START), "rom_boundary": boundary,
                "reserved_by": reserved_by},
        "static_sdram": {**budget(static_ram, static_limit), "exclusive_guard_address": guard},
    }
    cold_section = re.search(r"^\.romtext\s+(0x[0-9a-f]+)\s+(0x[0-9a-f]+)", link_map, re.MULTILINE)
    if cold_section or any(key.startswith("cold_code_") for key in receipt):
        cold = (directory / "cold.bin").read_bytes()
        if (not cold_section or not cold or int(cold_section[1], 16) != 0x0201F200 or
                int(cold_section[2], 16) != len(cold) or receipt.get("cold_code_offset") != 0x1F200 or
                receipt.get("cold_code_bytes") != len(cold) or
                receipt.get("cold_code_sha256") != hashlib.sha256(cold).hexdigest()):
            raise ValueError("Fixed parser code disagrees with its linked artifacts")
        regions["fixed_parsers"] = budget(len(cold), 0x35800 - 0x1F200)
    return {"fits": all(region["fits"] for region in regions.values()), "regions": regions}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build_directory", type=Path, help="Directory with target.bin, host.bin and target.map")
    parser.add_argument("--receipt", type=Path, help="Defaults to candidate-receipt.json in the build directory")
    parser.add_argument("--json", action="store_true", help="Print a machine-readable budget report")
    args = parser.parse_args(argv)
    try:
        result = check(args.build_directory, args.receipt)
    except (OSError, ValueError) as error:
        parser.error(str(error))

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        labels = {"m68k": "68000 bootstrap", "sh2": "SH-2 program", "static_sdram": "Static SDRAM",
                  "fixed_parsers": "Fixed ROM parsers"}
        for key, row in result["regions"].items():
            remaining = row["headroom_bytes"]
            status = f"{remaining:,} bytes free" if remaining >= 0 else f"{-remaining:,} bytes over"
            print(f"{labels[key]}  {row['used_bytes']:,} / {row['limit_bytes']:,} bytes, {status}")
        sh2 = result["regions"]["sh2"]
        print(f"SH-2 ROM boundary  0x{sh2['rom_boundary']:05X} ({sh2['reserved_by']})")
    return 0 if result["fits"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
