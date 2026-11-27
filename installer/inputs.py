"""Bounded read-only input discovery and immutable cache identities."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import stat
import struct


MAPS = (
    ("beavercreek", "Battle Creek", "xbox"),
    ("hangemhigh", "Hang 'Em High", "xbox"),
    ("chillout", "Chill Out", "xbox"),
    ("prisoner", "Prisoner", "xbox"),
    ("wizard", "Wizard", "xbox"),
    ("damnation", "Damnation", "xbox"),
    ("bloodgulch", "Blood Gulch", "xbox"),
    ("sidewinder", "Sidewinder", "xbox"),
    ("ratrace", "Rat Race", "xbox"),
    ("carousel", "Derelict", "xbox"),
    ("longest", "Longest", "xbox"),
    ("putput", "Chiron TL-34", "xbox"),
    ("boardingaction", "Boarding Action", "xbox"),
    ("dangercanyon", "Danger Canyon", "pc"),
    ("icefields", "Ice Fields", "pc"),
    ("timberland", "Timberland", "pc"),
    ("gephyrophobia", "Gephyrophobia", "pc"),
    ("deathisland", "Death Island", "pc"),
    ("infinity", "Infinity", "pc"),
)
MAX_CACHE_BYTES = 512 << 20
MAX_RESOURCE_BYTES = 1 << 30
SUPPORTED_BUILDS = {5: frozenset({"01.10.12.2276"}),
                    7: frozenset({"01.00.00.0564"})}


class InputError(ValueError):
    pass


class InputCancelled(Exception):
    pass


@dataclass(frozen=True)
class InputFile:
    alias: str
    path: Path
    version: int | None
    cache_id: str | None
    kind: int | None
    resource_type: int | None = None
    container_offset: int | None = None
    container_bytes: int | None = None


@dataclass(frozen=True)
class InputObservation:
    file: InputFile
    header: dict
    state: tuple


def _state(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _check_cancel(cancelled):
    if cancelled():
        raise InputCancelled()


def _reject_reparse(path: Path):
    current = path.absolute()
    while True:
        if current.exists() or current.is_symlink():
            info = current.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise InputError("Source/output links and reparse points are unsupported")
        if current == current.parent:
            return
        current = current.parent


def _paths(plan):
    paths = tuple(Path(value).absolute() for value in
                  (plan.xbox_input, plan.pc_input, plan.output_root))
    for path in paths:
        _reject_reparse(path)
    xbox, pc, output = tuple(path.resolve() for path in paths)
    if not xbox.is_dir() and not xbox.is_file():
        raise InputError("An explicit existing Xbox ISO or source folder is required")
    if pc.is_file():
        raise InputError("PC source input must be an extracted maps folder or installation folder")
    if not pc.is_dir():
        raise InputError("An explicit existing PC source folder is required")
    for source in (xbox, pc):
        if source.is_relative_to(output) or output.is_relative_to(source):
            raise InputError("Source and output folders must not overlap")
    if xbox.is_relative_to(pc) or pc.is_relative_to(xbox):
        raise InputError("Xbox and PC source locations must be separate")
    if output.exists() and not output.is_dir():
        raise InputError("Output path must be a folder")
    _protect_project_roots((xbox, pc), output)
    return xbox, pc, output


def _protect_project_roots(sources, output):
    own_root = Path(__file__).resolve().parents[1]
    if own_root.is_relative_to(output):
        raise InputError("Output overlaps the source project")
    if output.is_relative_to(own_root) and output.relative_to(own_root).parts[0] not in ("build", "private"):
        raise InputError("Use the project's ignored build or private folder for in-project output")
    protected = set()
    for source in sources:
        for parent in (source, *source.parents):
            if (parent / ".git").exists() or (parent / "AGENTS.md").is_file():
                if parent.resolve() != own_root.resolve():
                    protected.add(parent.resolve())
                break
    for sibling in own_root.parent.iterdir():
        if sibling.is_dir() and sibling.resolve() != own_root.resolve():
            if (sibling / ".git").exists() or (sibling / "AGENTS.md").is_file():
                protected.add(sibling.resolve())
    for project in protected:
        if output.is_relative_to(project) or project.is_relative_to(output):
            raise InputError("Output overlaps a read-only reference project")


def _staging_parent(output):
    own_root = Path(__file__).resolve().parents[1]
    parent = output if output in (own_root / "build", own_root / "private") else output.parent
    parent.mkdir(parents=True, exist_ok=True)
    _reject_reparse(parent)
    return parent


def _map_folder(root: Path):
    if (root / "ui.map").is_file():
        return root
    child = root / "maps"
    _reject_reparse(child)
    if child.is_dir() and (child / "ui.map").is_file():
        return child
    raise InputError("Select a map folder or its installation parent containing maps/ui.map")


def _discover_with_disc(plan, cancelled):
    _check_cancel(cancelled)
    xbox, pc, _ = _paths(plan)
    disc = None
    folders = {"pc": _map_folder(pc)}
    if xbox.is_file():
        from . import xiso
        disc = xiso.inspect_iso(xbox, cancelled)
    else:
        folders["xbox"] = _map_folder(xbox)
    requests = []
    for index in sorted(plan.maps):
        key, _, edition = MAPS[index]
        requests.append((edition, key, 1, None))
    requests.extend((("xbox", "ui", 2, None), ("pc", "ui", 2, None)))
    if not plan.diagnostic_subset:
        requests.append(("pc", "a50", 0, None))
    requests.extend((("pc", "bitmaps", None, 1), ("pc", "sounds", None, 2)))
    for folder in folders.values():
        names = [p.name.casefold() for p in folder.iterdir() if p.suffix.casefold() == ".map"]
        if len(names) != len(set(names)):
            raise InputError("Case-colliding cache filenames are unsupported")
    observations = []
    for edition, key, kind, resource_type in sorted(set(requests)):
        _check_cancel(cancelled)
        if edition == "xbox" and disc is not None:
            entry = disc.files.get("maps/" + key + ".map")
            if entry is None:
                raise InputError("Xbox ISO is missing required input: xbox/" + key + ".map")
            item = InputFile(edition + "/" + key + ".map", disc.path, 5, key, kind, None,
                             container_offset=entry.offset, container_bytes=entry.size)
        else:
            path = folders[edition] / (key + ".map")
            _reject_reparse(path)
            if not path.is_file():
                raise InputError("Missing required input: " + edition + "/" + key + ".map")
            if not path.resolve().is_relative_to(folders[edition].resolve()):
                raise InputError("Source file escapes its selected folder")
            item = InputFile(edition + "/" + key + ".map", path,
                             None if resource_type else (5 if edition == "xbox" else 7),
                             None if resource_type else key, kind, resource_type)
        observations.append(_observe(item))
    return tuple(observations), disc


def _discover(plan, cancelled):
    observations, _ = _discover_with_disc(plan, cancelled)
    return observations


def _ascii_field(raw: bytes, label: str):
    if b"\0" not in raw:
        raise InputError("Unterminated " + label)
    try:
        value = raw.split(b"\0", 1)[0].decode("ascii")
    except UnicodeDecodeError as error:
        raise InputError("Non-ASCII " + label) from error
    if not value or any(ord(c) < 32 or ord(c) > 126 for c in value):
        raise InputError("Invalid " + label)
    return value


def _observe(item: InputFile):
    with item.path.open("rb") as stream:
        before = os.fstat(stream.fileno())
        if item.container_offset is not None:
            if (item.container_bytes is None or item.container_offset < 0 or item.container_bytes < 0 or
                    item.container_offset + item.container_bytes > before.st_size):
                raise InputError("Container extent is outside the source image: " + item.alias)
            item_size = item.container_bytes
            stream.seek(item.container_offset)
        else:
            item_size = before.st_size
        if item.resource_type:
            if not 16 <= item_size <= MAX_RESOURCE_BYTES:
                raise InputError("Resource size exceeds supported bounds: " + item.alias)
            head = stream.read(16)
            resource_type, names, table, count = struct.unpack("<4I", head)
            if (resource_type != item.resource_type or not 0 < count <= 262144 or
                    not 16 <= names <= table <= item_size or
                    table + count * 12 > item_size):
                raise InputError("Invalid resource table bounds: " + item.alias)
            header = {"resource_type": resource_type, "resource_count": count,
                      "names_offset": names, "table_offset": table}
        else:
            if not 2048 < item_size <= MAX_CACHE_BYTES + (1 << 20):
                raise InputError("Cache file size exceeds supported bounds: " + item.alias)
            head = stream.read(2048)
            if len(head) != 2048 or head[:4] != b"daeh" or head[-4:] != b"toof":
                raise InputError("Invalid cache signatures: " + item.alias)
            version, declared, padding, tag_offset, tag_size = struct.unpack_from("<5I", head, 4)
            name = _ascii_field(head[32:64], "cache identity")
            build = _ascii_field(head[64:96], "cache build")
            kind = struct.unpack_from("<H", head, 96)[0]
            if (version != item.version or name != item.cache_id or kind != item.kind or
                    build not in SUPPORTED_BUILDS.get(version, ())):
                raise InputError("Wrong cache edition, identity, kind or build: " + item.alias)
            if (not 2048 < declared <= MAX_CACHE_BYTES or tag_offset < 2048 or
                    tag_size < 36 or tag_offset + tag_size > declared):
                raise InputError("Invalid cache/tag extent: " + item.alias)
            if version == 5 and padding > 4095:
                raise InputError("Invalid compressed cache padding: " + item.alias)
            if version == 7 and declared != item_size:
                raise InputError("PC declared size differs from the file: " + item.alias)
            header = {"version": version, "cache_id": name, "build": build, "kind": kind,
                      "declared_bytes": declared, "tag_offset": tag_offset,
                      "tag_bytes": tag_size, "padding_bytes": padding}
        if _state(before) != _state(os.fstat(stream.fileno())):
            raise InputError("Source changed during header inspection: " + item.alias)
    if _state(before) != _state(item.path.stat()):
        raise InputError("Source changed after header inspection: " + item.alias)
    return InputObservation(item, header, _state(before))


def _hash_observation(observation, cancelled, progress):
    item = observation.file
    expected_bytes = item.container_bytes if item.container_offset is not None else observation.state[2]
    hasher = hashlib.sha256()
    with item.path.open("rb") as stream:
        if _state(os.fstat(stream.fileno())) != observation.state:
            raise InputError("Source changed before hashing: " + item.alias)
        if item.container_offset is not None:
            if item.container_offset + expected_bytes > observation.state[2]:
                raise InputError("Container extent is outside the source image: " + item.alias)
            stream.seek(item.container_offset)
        total = 0
        while total < expected_bytes:
            _check_cancel(cancelled)
            block = stream.read(min(1 << 20, expected_bytes - total))
            if not block:
                break
            total += len(block)
            if total > expected_bytes:
                raise InputError("Source grew during hashing: " + item.alias)
            hasher.update(block)
            progress(item.alias, total, expected_bytes)
        if item.container_offset is None and stream.read(1):
            raise InputError("Source grew during hashing: " + item.alias)
        if total != expected_bytes or _state(os.fstat(stream.fileno())) != observation.state:
            raise InputError("Source changed during hashing: " + item.alias)
    if _state(item.path.stat()) != observation.state:
        raise InputError("Source changed after hashing: " + item.alias)
    return {"alias": item.alias, "bytes": total, "sha256": hasher.hexdigest(),
            "header": observation.header}


def _manifest(observations, map_indices, cancelled, progress):
    files = [_hash_observation(item, cancelled, progress) for item in observations]
    body = {"schema": 1, "scope": "owned-input identities; payload decoding not yet validated",
            "maps": [MAPS[index][0] for index in sorted(map_indices)], "files": files}
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return body, hashlib.sha256(encoded).hexdigest()
