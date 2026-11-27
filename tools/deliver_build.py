"""Deliver a validated development candidate and preserve older project builds."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
SSF_HEADER = b"SEGA SSF".ljust(16, b" ")
BUILD_NAME = re.compile(r"Halo-CE-32X-Build[0-9]{3}-[A-Za-z0-9_-]+\.32x\Z")


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def contained(path: Path, parent: Path) -> Path:
    resolved = path.resolve()
    if not resolved.is_relative_to(parent.resolve()):
        raise ValueError("Resolved path escapes the intended directory")
    return resolved


def reject_links(path: Path, parent: Path) -> None:
    contained(path, parent)
    current = path
    while current != parent:
        if current.exists() or current.is_symlink():
            info = current.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise ValueError("Reparse points and links are unsupported for delivery")
        current = current.parent
        if not current.is_relative_to(parent):
            raise ValueError("Path is outside the intended directory")


def query_volume(drive: str) -> dict:
    if not re.fullmatch(r"[A-Z]:", drive):
        raise ValueError("A single volume letter is required")
    script = (
        "$v=Get-Volume -DriveLetter " + drive[0] + ";"
        "[pscustomobject]@{FileSystem=$v.FileSystem;Size=$v.Size;"
        "UniqueId=$v.UniqueId}|ConvertTo-Json -Compress"
    )
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        check=True, capture_output=True, text=True,
    )
    return json.loads(result.stdout)


def verify_volume(expected: dict, actual: dict) -> None:
    for field in ("FileSystem", "Size", "UniqueId"):
        if str(expected[field]).casefold() != str(actual[field]).casefold():
            raise ValueError("Live volume does not match the recorded target identity")


def validate_candidate(receipt_path: Path) -> tuple[dict, Path]:
    contained(receipt_path, ROOT / "private")
    receipt = json.loads(receipt_path.read_text(encoding="utf-8-sig"))
    if receipt.get("visual_validation") != "PASS":
        raise ValueError("Actual emulator visual validation is required")
    source = contained(Path(receipt["rom_path"]), ROOT / "build")
    if source.suffix.lower() != ".32x" or source.stat().st_size < 2048:
        raise ValueError("Expected a real 32X cartridge candidate")
    if digest(source) != receipt["rom_sha256"]:
        raise ValueError("Candidate hash differs from the validated ROM")
    with source.open("rb") as stream:
        header = stream.read(2048)
        directory = None
        if header[0x100:0x110] == SSF_HEADER:
            stream.seek(0x1f000)
            directory = stream.read(0x1000)
    validate_rom_header(header, source.stat().st_size, receipt["bootstrap_sha256"], directory=directory)
    capture = contained(Path(receipt["capture_path"]), ROOT)
    if digest(capture) != receipt["capture_sha256"]:
        raise ValueError("Visual evidence differs from the validated capture")
    return receipt, source


def validate_rom_header(header: bytes, rom_size: int, startup_hash: str, *, directory: bytes | None = None) -> None:
    if len(header) < 2048:
        raise ValueError("32X cartridge identification is missing")
    system = header[0x100:0x110]
    if system == SSF_HEADER:
        if (not 0x400000 <= rom_size <= 0x1000000 or rom_size & 0x7ffff or
                struct.unpack_from(">I", header, 0x1a4)[0] != rom_size - 1 or
                header[0x3c0:0x3d0] != b"HCE32X GAME".ljust(16, b" ") or
                not directory or len(directory) < 20):
            raise ValueError("Banked 32X cartridge envelope is invalid")
        magic, version, length, map_id, count = struct.unpack_from(">4s4I", directory)
        if ((magic, version, length) != (b"GCP1", 2, rom_size) or map_id >= 19 or
                not 1 <= count <= 29 or len(directory) < 20 + 12 * count):
            raise ValueError("Banked 32X asset directory is invalid")
        ids = set()
        for index in range(count):
            raw_id, offset, size = struct.unpack_from(">3I", directory, 20 + index * 12)
            kind = raw_id & 0x7fffffff
            far = raw_id >> 31
            if (kind in ids or not 1 <= kind <= 29 or not size or offset & 3 or
                    not 0x18000 <= offset < rom_size or size > rom_size - offset):
                raise ValueError("Banked 32X asset extent is invalid")
            if kind == 26 and size != 36 and (not 60 <= size <= 428 or (size - 44) % 16):
                raise ValueError("Banked 32X objective packet size is invalid")
            if kind == 27 and size != 36 + 128 * 104 // 2:
                raise ValueError("Banked 32X map preview packet size is invalid")
            if kind == 28 and (not 52 <= size <= 1168 or (size - 16) % 36):
                raise ValueError("Banked 32X teleporter packet size is invalid")
            if kind == 29 and (not 64 <= size <= 3088 or (size - 16) % 48):
                raise ValueError("Banked 32X ladder packet size is invalid")
            if (far and (kind not in (9, 13, 17, 21, 23) or offset < 0x380000 or
                         size > 0x80000 - (offset & 0x7ffff)) or
                    not far and offset + size > 0x380000):
                raise ValueError("Banked 32X asset page is invalid")
            ids.add(kind)
        if not {1, 2, 3, 4, 5} <= ids:
            raise ValueError("Banked 32X cartridge lacks required assets")
    elif not system.startswith(b"SEGA 32X"):
        raise ValueError("32X cartridge identification is missing")
    # The sixteen-byte module name is descriptive, not a fixed magic value.
    source, destination, length, master, slave = struct.unpack_from(">5I", header, 0x3D4)
    if source < 0x800 or length == 0 or source + length > rom_size:
        raise ValueError("SH2 ROM copy extent is invalid")
    if destination + length > 256 * 1024:
        raise ValueError("SH2 copy exceeds main SDRAM")
    low, high = 0x06000000 + destination, 0x06000000 + destination + length
    if any(entry & 1 or not low <= entry < high for entry in (master, slave)):
        raise ValueError("SH2 entry is outside the loaded program")
    if hashlib.sha256(header[0x3F0:0x800]).hexdigest() != startup_hash:
        raise ValueError("Cartridge startup differs from the validated private input")


def copy_and_archive(source: Path, target_root: Path, filename: str,
                     expected_hash: str, archive_stamp: str) -> dict:
    """File operation core, also exercised against isolated test directories."""
    if not BUILD_NAME.fullmatch(filename):
        raise ValueError("A unique project build filename is required")
    if not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{8}", archive_stamp):
        raise ValueError("Invalid archive stamp")
    if digest(source) != expected_hash:
        raise ValueError("Source changed before delivery")
    target_root = target_root.absolute()
    destination_dir = target_root / "4 Homebrew" / "Halo CE 32X"
    reject_links(destination_dir, target_root)
    destination_dir.mkdir(parents=True, exist_ok=True)
    destination = destination_dir / filename
    reject_links(destination, target_root)
    if destination.exists():
        if not destination.is_file() or digest(destination) != expected_hash:
            raise ValueError("Existing target must never be overwritten")
    else:
        partial = destination.with_suffix(".32x.partial")
        reject_links(partial, target_root)
        with source.open("rb") as input_stream, partial.open("xb") as output_stream:
            shutil.copyfileobj(input_stream, output_stream)
            output_stream.flush()
            os.fsync(output_stream.fileno())
        if digest(partial) != expected_hash or digest(source) != expected_hash:
            raise ValueError("Copy verification failed; incomplete file retained")
        partial.rename(destination)
    if digest(destination) != expected_hash:
        raise ValueError("Readback hash verification failed")

    backup_root = destination_dir / "Older Builds"
    reject_links(backup_root, target_root)
    backup_root.mkdir(exist_ok=True)
    archive = backup_root / archive_stamp
    moves = []
    for old in sorted(destination_dir.iterdir()):
        if old == destination or not old.is_file() or not BUILD_NAME.fullmatch(old.name):
            continue
        reject_links(old, target_root)
        previous_hash = digest(old)
        reject_links(archive, target_root)
        archive.mkdir(exist_ok=True)
        archived = archive / old.name
        reject_links(archived, target_root)
        if archived.exists():
            raise ValueError("Existing archive file must never be overwritten")
        old.rename(archived)
        if digest(archived) != previous_hash:
            raise ValueError("Archived file hash changed")
        moves.append({"name": old.name, "sha256": previous_hash})
    return {"filename": filename, "rom_sha256": expected_hash,
            "bytes": destination.stat().st_size, "archived": moves,
            "archive_folder": "4 Homebrew/Halo CE 32X/Older Builds",
            "readback_verified": True}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--receipt", required=True, type=Path)
    parser.add_argument("--filename", required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    receipt, source = validate_candidate(args.receipt)
    identity = json.loads((ROOT / "private/card-audit/identity.json").read_text(encoding="utf-8-sig"))
    verify_volume(identity, query_volume(identity["Drive"]))
    if not args.apply:
        print(json.dumps({"status": "PLAN ONLY", "filename": args.filename,
                          "rom_sha256": receipt["rom_sha256"]}))
        return 0
    verify_volume(identity, query_volume(identity["Drive"]))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + receipt["rom_sha256"][:8]
    result = copy_and_archive(source, Path(identity["Drive"] + "/"), args.filename,
                              receipt["rom_sha256"], stamp)
    verify_volume(identity, query_volume(identity["Drive"]))
    result["inspected_at_utc"] = datetime.now(timezone.utc).isoformat()
    result["hardware_runtime_accepted"] = False
    record = ROOT / "private/delivery" / (stamp + ".json")
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
