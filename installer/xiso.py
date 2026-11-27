"""Bounded read-only XDVDFS (Xbox ISO / XISO) container inspection."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import stat
import struct

from . import inputs

SECTOR = 2048
MAGIC = b"MICROSOFT*XBOX*MEDIA"
REDUMP_PARTITION_OFFSET = 0x18300000
MAX_IMAGE_BYTES = 16 << 30
MAX_DIRECTORY_BYTES = 1 << 20
MAX_ENTRIES = 100000
MAX_DEPTH = 32
MAX_XBE_BYTES = 32 << 20
MIN_XBE_BYTES = 0x178
_UNSAFE_NAME = re.compile(r'[\x00-\x1f<>:"/\\|?*]')
_RESERVED_NAMES = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)}
)


@dataclass(frozen=True)
class DiscEntry:
    path: str
    offset: int
    size: int


@dataclass(frozen=True)
class DiscInventory:
    path: Path
    state: tuple
    partition_offset: int
    format_name: str
    executable: DiscEntry
    files: dict[str, DiscEntry]


def _read_extent(stream, image_size: int, offset: int, count: int) -> bytes:
    if offset < 0 or count < 0 or offset > image_size or count > image_size - offset:
        raise inputs.InputError("Xbox disc extent is outside the image")
    stream.seek(offset)
    data = stream.read(count)
    if len(data) != count:
        raise inputs.InputError("Xbox disc extent is truncated")
    return data


def _detect_partition(stream, image_size: int) -> tuple[int, str]:
    candidates = ((0, "xiso"), (REDUMP_PARTITION_OFFSET, "xgd1_redump"))
    for base, label in candidates:
        vd_offset = base + 32 * SECTOR
        if vd_offset + SECTOR > image_size:
            continue
        sector = _read_extent(stream, image_size, vd_offset, SECTOR)
        if sector[:20] == MAGIC and sector[-20:] == MAGIC:
            return base, label
    raise inputs.InputError("Expected an XDVDFS Xbox ISO image or an extracted map folder")


def _walk_directory_tree(stream, image_size: int, partition_offset: int, cancelled) -> dict[str, DiscEntry]:
    volume = _read_extent(stream, image_size, partition_offset + 32 * SECTOR, SECTOR)
    root_sector, root_bytes = struct.unpack_from("<II", volume, 20)
    pending = [("", partition_offset + root_sector * SECTOR, root_bytes, 0)]
    seen_dirs = set()
    seen_paths = set()
    files: dict[str, DiscEntry] = {}
    count = 0

    while pending:
        inputs._check_cancel(cancelled)
        prefix, offset, length, depth = pending.pop()
        if depth > MAX_DEPTH or length <= 0 or length > MAX_DIRECTORY_BYTES:
            raise inputs.InputError("Xbox disc directory exceeds depth or size bounds")
        if (offset, length) in seen_dirs:
            raise inputs.InputError("Xbox disc directory graph contains a cycle or alias")
        seen_dirs.add((offset, length))
        data = _read_extent(stream, image_size, offset, length)
        nodes = [0]
        visited = set()
        occupied = []

        while nodes:
            inputs._check_cancel(cancelled)
            at = nodes.pop()
            if at in visited or (at & 3) or at + 14 > len(data):
                raise inputs.InputError("Xbox disc directory entry pointer is invalid")
            visited.add(at)
            left, right, sector, size, attributes, name_size = struct.unpack_from("<HHIIBB", data, at)
            end = at + 14 + name_size
            if not name_size or end > len(data) or any(at < b and end > a for a, b in occupied):
                raise inputs.InputError("Xbox disc directory entry is truncated or overlaps")
            occupied.append((at, end))
            try:
                name = data[at + 14:end].decode("ascii")
            except UnicodeDecodeError as error:
                raise inputs.InputError("Xbox disc contains non-ASCII filenames") from error
            stem = name.split(".", 1)[0].casefold()
            if (name in (".", "..") or name[-1] in (" ", ".") or
                    _UNSAFE_NAME.search(name) or stem in _RESERVED_NAMES):
                raise inputs.InputError("Xbox disc contains an unsafe filename")
            relative = prefix + name
            key = relative.casefold()
            if key in seen_paths:
                raise inputs.InputError("Xbox disc contains duplicate or case-colliding paths")
            seen_paths.add(key)
            count += 1
            if count > MAX_ENTRIES:
                raise inputs.InputError("Xbox disc entry count exceeds supported bounds")
            entry_offset = partition_offset + sector * SECTOR
            if entry_offset > image_size or size > image_size - entry_offset:
                raise inputs.InputError("Xbox disc file or directory extent escapes the image")
            if attributes & 0x10:
                if size:
                    pending.append((relative + "/", entry_offset, size, depth + 1))
            else:
                files[key] = DiscEntry(relative, entry_offset, size)
            if right:
                nodes.append(right * 4)
            if left:
                nodes.append(left * 4)

    return files


def inspect_iso(path: Path, cancelled=lambda: False) -> DiscInventory:
    """Inspect an Xbox ISO read-only and validate its root default.xbe."""
    inputs._check_cancel(cancelled)
    inputs._reject_reparse(path)
    before = path.stat()
    if not stat.S_ISREG(before.st_mode):
        raise inputs.InputError("Xbox ISO input must be a regular file")
    if before.st_size < 33 * SECTOR or before.st_size > MAX_IMAGE_BYTES:
        raise inputs.InputError("Xbox ISO image size is outside supported bounds")

    with path.open("rb") as stream:
        if inputs._state(os.fstat(stream.fileno())) != inputs._state(before):
            raise inputs.InputError("Xbox ISO changed before inspection")
        partition_offset, format_name = _detect_partition(stream, before.st_size)
        files = _walk_directory_tree(stream, before.st_size, partition_offset, cancelled)
        xbe = files.get("default.xbe")
        if xbe is None:
            raise inputs.InputError("Xbox ISO is missing required root default.xbe")
        if not MIN_XBE_BYTES <= xbe.size <= MAX_XBE_BYTES:
            raise inputs.InputError("Xbox ISO default.xbe size exceeds supported bounds")
        magic = _read_extent(stream, before.st_size, xbe.offset, 4)
        if magic != b"XBEH":
            raise inputs.InputError("Xbox ISO default.xbe header is invalid")
        if inputs._state(os.fstat(stream.fileno())) != inputs._state(before):
            raise inputs.InputError("Xbox ISO changed during inspection")

    if inputs._state(path.stat()) != inputs._state(before):
        raise inputs.InputError("Xbox ISO changed after inspection")
    return DiscInventory(path, inputs._state(before), partition_offset, format_name, xbe, files)


def hash_entry(inventory: DiscInventory, entry: DiscEntry, cancelled=lambda: False,
               progress=lambda alias, completed, total: None) -> str:
    """Hash a single verified extent inside the inspected Xbox ISO."""
    hasher = hashlib.sha256()
    with inventory.path.open("rb") as stream:
        if inputs._state(os.fstat(stream.fileno())) != inventory.state:
            raise inputs.InputError("Xbox ISO changed before hashing")
        stream.seek(entry.offset)
        remaining = entry.size
        done = 0
        while remaining:
            inputs._check_cancel(cancelled)
            block = stream.read(min(1 << 20, remaining))
            if not block:
                raise inputs.InputError("Xbox ISO entry ended early during hashing")
            hasher.update(block)
            done += len(block)
            remaining -= len(block)
            progress("xbox/" + entry.path, done, entry.size)
        if inputs._state(os.fstat(stream.fileno())) != inventory.state:
            raise inputs.InputError("Xbox ISO changed during hashing")
    if inputs._state(inventory.path.stat()) != inventory.state:
        raise inputs.InputError("Xbox ISO changed after hashing")
    return hasher.hexdigest()
