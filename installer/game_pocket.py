"""Build a Pocket-native 68000 stream host for a frozen cartridge launcher."""

import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
from tempfile import TemporaryDirectory

from . import inputs


ROOT = Path(__file__).resolve().parents[1]
HOST_START, HOST_END = 0x800, 0x1000
CHECKSUM = 0x18E
ADAPTER = "runtime/game_banks/pocket_map_host.s"
ADAPTER_SHA256 = "e1f10047970933054cd48f010deae4610b0a0369968e8fbeb2cdf9fedd43afdc"
APPROVED_ADAPTERS = frozenset((ADAPTER_SHA256,
    "e6a3e475137b8bc3124c774c32703dc96474b51a8e9ab2151a79f09a8fc01b02"))
INCLUDES = (
    "diagnostic-navigation-timer/baseline/pad_service.s",
    "runtime/game_banks/bank_host.s",
    "runtime/game_banks/map_host.s",
)
MAP_INCLUDE = re.compile(rb'(?m)^([ \t]*\.include[ \t]+)"map_host\.s"([ \t]*\r?)$')
POCKET_REGISTERS = bytes.fromhex("00a130a0")
EVERDRIVE_REGISTERS = bytes.fromhex("00a130d1")


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _read_checked(path, expected):
    try:
        data = path.read_bytes()
    except OSError as error:
        raise inputs.InputError(f"Cannot read Pocket launcher input {path.name}") from error
    if _sha(data) != expected:
        raise inputs.InputError(f"Pocket launcher input {path.name} differs from its expected hash")
    return data


def _tools():
    base = ROOT / "tools-local/sgdk/bin"
    lock = json.loads((ROOT / "diagnostic/toolchain-lock.json").read_bytes())["md"]["files"]
    for name in ("as.exe", "ld.exe"):
        _read_checked(base / name, lock[name])
    return base, lock


def _assemble(name, root, tools, cancelled):
    source = root / f"{name}.s"
    object_file = root / f"{name}.o"
    target = root / f"{name}.bin"
    steps = (
        (tools / "as.exe", "-m68000", "--register-prefix-optional", "-I", root, source,
         "-o", object_file),
        (tools / "ld.exe", "-e", "entry", "-Ttext=0x800", "--oformat=binary",
         object_file, "-o", target),
    )
    for command in steps:
        inputs._check_cancel(cancelled)
        try:
            subprocess.run(command, cwd=root, check=True, capture_output=True)
        except (OSError, subprocess.CalledProcessError) as error:
            raise inputs.InputError(f"Pinned 68000 tool {command[0].name} failed") from error
    return target.read_bytes()


def _patch_rom(rom, baseline, pocket):
    capacity = HOST_END - HOST_START
    if not HOST_END <= len(rom) <= 0x1000000 or len(rom) & 1:
        raise inputs.InputError("Invalid Pocket launcher length")
    if not 0 < len(baseline) <= capacity or not 0 < len(pocket) <= capacity:
        raise inputs.InputError("68000 host must fit in its 0x800-byte cartridge window")
    if rom[HOST_START:HOST_START + len(baseline)] != baseline:
        raise inputs.InputError("Rebuilt baseline host differs from the input launcher")
    if any(rom[HOST_START + len(baseline):HOST_END]):
        raise inputs.InputError("Input launcher has occupied bytes after its baseline host")
    if POCKET_REGISTERS not in pocket or EVERDRIVE_REGISTERS in pocket:
        raise inputs.InputError("Replacement host does not use the Pocket stream registers")

    result = bytearray(rom)
    result[HOST_START:HOST_END] = pocket.ljust(capacity, b"\0")
    checksum = sum(value for (value,) in struct.iter_unpack(">H", memoryview(result)[0x200:])) & 0xFFFF
    struct.pack_into(">H", result, CHECKSUM, checksum)
    return result


def link(rom, receipt, work, cancelled=lambda: False, *, adapter_source=None):
    """Return the new launcher and its receipt. The data sidecar remains with the caller."""
    rom, work = Path(rom).resolve(), Path(work)
    if work.exists() or work.is_symlink():
        raise inputs.InputError("Use a fresh Pocket launcher output directory")
    work = work.resolve()
    inputs._check_cancel(cancelled)
    length = receipt.get("bytes")
    if (receipt.get("rom") != rom.name or type(length) is not int or
            not HOST_END <= length <= 0x1000000 or length & 1):
        raise inputs.InputError("Invalid baseline launcher receipt")
    if not rom.is_file() or rom.stat().st_size != length:
        raise inputs.InputError("Baseline launcher length differs from its receipt")
    original = _read_checked(rom, receipt["sha256"])
    if len(original) != length:
        raise inputs.InputError("Baseline launcher length differs from its receipt")

    snapshot = rom.parent / "source"
    sources = receipt["sources"]
    includes = {Path(name).name: _read_checked(snapshot / name, sources.get(name)) for name in INCLUDES}
    if adapter_source is None:
        adapter_hash = sources.get(ADAPTER)
        if adapter_hash not in APPROVED_ADAPTERS:
            raise inputs.InputError("Frozen launcher receipt has no pinned Pocket transport source")
        adapter_source = snapshot / ADAPTER
    else:
        try:
            adapter_hash = _sha(Path(adapter_source).read_bytes())
        except OSError as error:
            raise inputs.InputError("Cannot read the pinned Pocket transport source") from error
        if adapter_hash not in APPROVED_ADAPTERS:
            raise inputs.InputError("Pocket transport source differs from its expected hash")
    adapter = _read_checked(Path(adapter_source), adapter_hash)
    baseline_source = _read_checked(rom.parent / "banked-host.s", receipt["host_source_sha256"])
    pocket_source, count = MAP_INCLUDE.subn(rb'\1"pocket_map_host.s"\2', baseline_source)
    if count != 1:
        raise inputs.InputError("Expected exactly one baseline stream host include")

    tools, lock = _tools()
    work.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".pocket-host-", dir=work.parent) as directory:
        build = Path(directory)
        files = {**includes, "pocket_map_host.s": adapter,
                 "baseline.s": baseline_source, "pocket.s": pocket_source}
        for name, data in files.items():
            (build / name).write_bytes(data)
        baseline = _assemble("baseline", build, tools, cancelled)
        if _read_checked(rom.parent / "host.bin", _sha(baseline)) != baseline:
            raise inputs.InputError("Rebuilt baseline host differs from the frozen binary")
        pocket = _assemble("pocket", build, tools, cancelled)
    for name in ("as.exe", "ld.exe"):
        _read_checked(tools / name, lock[name])
    output = _patch_rom(original, baseline, pocket)
    inputs._check_cancel(cancelled)
    digest = _sha(output)
    output_rom = work / "game.32x"
    metadata = {
        "rom": output_rom.name,
        "sha256": digest,
        "bytes": len(output),
        "base_rom_sha256": receipt["sha256"],
        "adapter_source_sha256": adapter_hash,
        "baseline_host_sha256": _sha(baseline),
        "pocket_host_sha256": _sha(pocket),
        "pocket_host_bytes": len(pocket),
        "host_window": [HOST_START, HOST_END],
        "checksum_offset": CHECKSUM,
        "md_tools": lock,
    }
    work.mkdir(exist_ok=False)
    with output_rom.open("xb") as stream:
        stream.write(output)
    with (work / "candidate-receipt.json").open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(metadata, indent=2) + "\n")
    return output_rom, metadata
