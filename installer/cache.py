"""Read supported cache envelopes and indexes without executing source data."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import hashlib
import os
import struct
import zlib

from . import inputs

CHUNK = 1 << 20
BASES = {5: 0x803A6000, 7: 0x40440000}
INDEX_HEADERS = {5: 36, 7: 40}
MAX_NAME_BYTES = 1024


@dataclass(frozen=True)
class TagEntry:
    index: int
    group: str
    datum: int
    path: str
    address: int
    indexed: int


@dataclass(frozen=True)
class CacheDocument:
    observation: inputs.InputObservation
    data: bytes
    tag_base: int
    scenario_datum: int
    tags: tuple[TagEntry, ...]

    def read_tag(self, address: int, size: int) -> bytes:
        offset = address - self.tag_base
        header = self.observation.header
        if offset < 0 or size < 0 or offset + size > header["tag_bytes"]:
            raise inputs.InputError("Tag pointer is outside the cache tag region")
        start = header["tag_offset"] + offset
        return self.data[start:start + size]

    def summary(self):
        return {"alias": self.observation.file.alias,
                "version": self.observation.header["version"],
                "decompressed_bytes": len(self.data), "tag_base": self.tag_base,
                "scenario_datum": self.scenario_datum, "tag_count": len(self.tags),
                "groups": dict(sorted(Counter(tag.group for tag in self.tags).items())),
                "decoded_sha256": hashlib.sha256(self.data).hexdigest(),
                "scope": "envelope and tag index; asset structures not decoded"}


def _cstring(data, offset, boundary):
    if not 0 <= offset < boundary <= len(data):
        raise inputs.InputError("String pointer is outside its source region")
    end = data.find(b"\0", offset, min(boundary, offset + MAX_NAME_BYTES + 1))
    if end < 0:
        raise inputs.InputError("Source path is unterminated or exceeds its bound")
    try:
        text = data[offset:end].decode("ascii")
    except UnicodeDecodeError as error:
        raise inputs.InputError("Source path is not supported ASCII") from error
    if not text or any(ord(char) < 32 or ord(char) > 126 for char in text):
        raise inputs.InputError("Invalid source path text")
    return text


def _finish_source(stream, observation, digest, expected_hash):
    if (inputs._state(os.fstat(stream.fileno())) != observation.state or
            inputs._state(observation.file.path.stat()) != observation.state):
        raise inputs.InputError("Source changed while decoding: " + observation.file.alias)
    if digest.hexdigest() != expected_hash:
        raise inputs.InputError("Source differs from the immutable input manifest: " + observation.file.alias)


def _cache_bytes(observation, expected_hash, cancelled, progress):
    item, header = observation.file, observation.header
    if item.version not in BASES:
        raise inputs.InputError("Unsupported cache version")
    expected_bytes = item.container_bytes if item.container_offset is not None else observation.state[2]
    digest = hashlib.sha256()
    with item.path.open("rb") as stream:
        if inputs._state(os.fstat(stream.fileno())) != observation.state:
            raise inputs.InputError("Source changed before decoding: " + item.alias)
        if item.container_offset is not None:
            if item.container_offset + expected_bytes > observation.state[2]:
                raise inputs.InputError("Container extent is outside the source image")
            stream.seek(item.container_offset)
        prefix = stream.read(2048)
        digest.update(prefix)
        result = bytearray(prefix)
        read_bytes = len(prefix)
        decoder = zlib.decompressobj() if item.version == 5 else None
        padding = 0
        while read_bytes < expected_bytes:
            inputs._check_cancel(cancelled)
            block = stream.read(min(CHUNK, expected_bytes - read_bytes))
            if not block:
                break
            digest.update(block)
            read_bytes += len(block)
            if read_bytes > expected_bytes:
                raise inputs.InputError("Source grew during decoding")
            if decoder is None:
                if len(result) + len(block) > header["declared_bytes"]:
                    raise inputs.InputError("PC payload exceeds its declared extent")
                result.extend(block)
            else:
                while block and not decoder.eof:
                    inputs._check_cancel(cancelled)
                    remaining = header["declared_bytes"] - len(result)
                    try:
                        output = decoder.decompress(block, min(CHUNK, remaining + 1))
                    except zlib.error as error:
                        raise inputs.InputError("Invalid compressed Xbox payload") from error
                    if len(output) > remaining:
                        raise inputs.InputError("Compressed payload exceeds the declared output size")
                    result.extend(output)
                    tail = decoder.unused_data if decoder.eof else decoder.unconsumed_tail
                    if not output and tail == block and not decoder.eof:
                        raise inputs.InputError("Compressed payload made no progress")
                    block = tail
                if decoder.eof:
                    padding += len(block)
                    if padding > header["padding_bytes"] or any(block):
                        raise inputs.InputError("Unexpected Xbox trailing data or padding")
            progress(item.alias, read_bytes, expected_bytes)
        if item.container_offset is None and stream.read(1):
            raise inputs.InputError("Source grew during decoding")
        if read_bytes != expected_bytes or len(result) != header["declared_bytes"]:
            raise inputs.InputError("Truncated cache or inconsistent decompressed size")
        if decoder is not None and (not decoder.eof or padding != header["padding_bytes"]):
            raise inputs.InputError("Incomplete compressed stream or padding")
        _finish_source(stream, observation, digest, expected_hash)
    return bytes(result)


def read_cache(observation, expected_hash, cancelled=lambda: False,
               progress=lambda alias, completed, total: None):
    data = _cache_bytes(observation, expected_hash, cancelled, progress)
    header = observation.header
    start, size = header["tag_offset"], header["tag_bytes"]
    version = header["version"]
    minimum = INDEX_HEADERS[version]
    if size < minimum or start + size > len(data):
        raise inputs.InputError("Tag index header is outside the decoded cache")
    table, scenario, _, count = struct.unpack_from("<4I", data, start)
    if data[start + minimum - 4:start + minimum] != b"sgat":
        raise inputs.InputError("Invalid tag-index signature")
    base = BASES[version]
    offset = table - base
    if not 0 < count <= 65535 or offset < minimum or offset + count * 32 > size:
        raise inputs.InputError("Invalid tag table extent")
    tags = []
    for index in range(count):
        inputs._check_cancel(cancelled)
        group, _, _, datum, name, address, indexed, _ = struct.unpack_from(
            "<8I", data, start + offset + index * 32)
        group_bytes = group.to_bytes(4, "big")
        if any(char < 32 or char > 126 for char in group_bytes):
            raise inputs.InputError("Invalid primary tag class")
        if datum & 0xFFFF != index:
            raise inputs.InputError("Tag datum does not match its table index")
        if not base <= name < base + size:
            raise inputs.InputError("Tag path is outside tag memory")
        path = _cstring(data, start + name - base, start + size)
        tags.append(TagEntry(index, group_bytes.decode("ascii"), datum, path, address, indexed))
    scenario_index = scenario & 0xFFFF
    if scenario_index >= count or tags[scenario_index].group != "scnr":
        raise inputs.InputError("Scenario datum is invalid")
    if tags[scenario_index].datum != scenario:
        raise inputs.InputError("Scenario datum generation differs from its tag")
    return CacheDocument(observation, data, base, scenario, tuple(tags))


def read_resource_index(observation, expected_hash, cancelled=lambda: False,
                        progress=lambda alias, completed, total: None):
    item, header = observation.file, observation.header
    names, table, count = header["names_offset"], header["table_offset"], header["resource_count"]
    end = table + count * 12
    if end - names > 20 << 20:
        raise inputs.InputError("Resource name/index working set exceeds its offline bound")
    metadata = bytearray()
    digest = hashlib.sha256()
    consumed = 0
    with item.path.open("rb") as stream:
        if inputs._state(os.fstat(stream.fileno())) != observation.state:
            raise inputs.InputError("Resource changed before reading")
        while True:
            inputs._check_cancel(cancelled)
            block = stream.read(CHUNK)
            if not block:
                break
            digest.update(block)
            high = consumed + len(block)
            if high > observation.state[2]:
                raise inputs.InputError("Resource grew while reading")
            low_capture, high_capture = max(names, consumed), min(end, high)
            if high_capture > low_capture:
                metadata.extend(block[low_capture - consumed:high_capture - consumed])
            consumed = high
            progress(item.alias, consumed, observation.state[2])
        if consumed != observation.state[2] or len(metadata) != end - names:
            raise inputs.InputError("Truncated resource or metadata section")
        _finish_source(stream, observation, digest, expected_hash)
    rows = []
    for index in range(count):
        inputs._check_cancel(cancelled)
        name, length, offset = struct.unpack_from("<3I", metadata, table - names + index * 12)
        if name >= table - names or offset + length > names or (length and offset < 16):
            raise inputs.InputError("Resource entry is outside its path/data region")
        path = _cstring(metadata, name, table - names)
        rows.append({"index": index, "path": path, "bytes": length, "offset": offset})
    return {"alias": item.alias, "resource_type": item.resource_type,
            "resource_count": count, "entries": rows,
            "scope": "resource index only; bitmap/audio decoding not implemented"}
