"""Retain original sound parameters, permutation chains and bounded sample data."""
from dataclasses import dataclass
import hashlib
import struct

from . import audio_codec, inputs, tagrecords, world


@dataclass(frozen=True)
class SourcePermutation:
    pitch_range: int
    permutation: int
    next_permutation: int
    encoding: int
    buffer_size: int
    samples_descriptor: tuple
    samples: bytes
    mouth: bytes
    subtitle: bytes


@dataclass(frozen=True)
class SourceSound:
    datum: int
    path: str
    sample_rate: int
    channels: int
    metadata: object
    permutations: tuple[SourcePermutation, ...]

    def summary(self):
        return {"datum": self.datum, "path": self.path, "sample_rate": self.sample_rate,
                "channels": self.channels, "permutations": len(self.permutations),
                "encoded_bytes": sum(len(p.samples) for p in self.permutations),
                "formats": sorted(set(p.encoding for p in self.permutations)),
                "sample_sha256": [hashlib.sha256(p.samples).hexdigest() for p in self.permutations],
                "scope": "source records and bytes only; no runtime voice, loop or mixing implementation"}


def root_permutations(sound, pitch_range=0):
    """Return sorted root permutation indices for one pitch range."""
    rows = [perm for perm in sound.permutations if perm.pitch_range == pitch_range]
    continuations = {perm.next_permutation for perm in rows if perm.next_permutation != -1}
    return tuple(sorted(perm.permutation for perm in rows if perm.permutation not in continuations))


def _field(fields, name):
    for field in fields:
        if field["name"] == name:
            return field
    raise inputs.InputError("Required sound field is absent from the pinned layout")


def _value(fields, name):
    return _field(fields, name)["values"][0]


def _payload(document, field, maximum, external, cancelled):
    descriptor = struct.unpack("<5I", bytes.fromhex(field["source_bytes_hex"]))
    size, flags, offset, pointer, _ = descriptor
    inputs._check_cancel(cancelled)
    if size > maximum:
        raise inputs.InputError("Sound payload exceeds its offline source bound")
    if not size:
        return descriptor, b""
    if field["name"] == "samples":
        if flags & 1:
            if external is None or external.observation.file.resource_type != 2:
                raise inputs.InputError("A verified sound resource session is required")
            return descriptor, external.read(offset, size)
        if offset < 2048 or offset + size > len(document.data):
            raise inputs.InputError("Internal sound samples exceed the decoded source cache")
        return descriptor, document.data[offset:offset + size]
    return descriptor, document.read_tag(pointer, size)


def decode_sound(document, datum, schemas, external=None, cancelled=lambda: False):
    tag = world._dependency(document, datum, "snd!")
    if tag is None:
        raise inputs.InputError("Original source sound tag is required")
    if tag.indexed:
        raise audio_codec.AudioUnsupported("Indexed external sound metadata requires a verified adapter")
    record = tagrecords.read_tag(document, datum, schemas, cancelled)
    rate, channels = _value(record.fields, "sample rate"), _value(record.fields, "channel count")
    if rate not in (0, 1) or channels not in (0, 1):
        raise inputs.InputError("Sound sample rate or channel enum is invalid")
    pitches = _field(record.fields, "pitch ranges")["records"]
    if len(pitches) > 8:
        raise inputs.InputError("Sound pitch range count exceeds its source bound")
    permutations, total = [], 0
    for pitch_index, pitch in enumerate(pitches):
        rows = _field(pitch, "permutations")["records"]
        if len(rows) > 32767 or _value(pitch, "actual permutation count") > len(rows):
            raise inputs.InputError("Sound permutation count is invalid")
        links = [_value(row, "next permutation index") for row in rows]
        if any(link != -1 and not 0 <= link < len(rows) for link in links):
            raise inputs.InputError("Sound continuation references an invalid permutation")
        # A split sample chain must terminate; validate each node once.
        done = set()
        for index in range(len(rows)):
            seen, cursor = set(), index
            while cursor != -1 and cursor not in done:
                if cursor in seen:
                    raise inputs.InputError("Sound permutation continuation contains a cycle")
                seen.add(cursor)
                cursor = links[cursor]
            done.update(seen)
        for index, row in enumerate(rows):
            descriptor, samples = _payload(document, _field(row, "samples"), 4 << 20, external, cancelled)
            _, mouth = _payload(document, _field(row, "mouth data"), 8192, external, cancelled)
            _, subtitle = _payload(document, _field(row, "subtitle data"), 512, external, cancelled)
            total += len(samples) + len(mouth) + len(subtitle)
            if total > 128 << 20:
                raise inputs.InputError("Sound tag payload exceeds its total offline bound")
            permutations.append(SourcePermutation(pitch_index, index, links[index], _value(row, "format"),
                                _value(row, "buffer size"), descriptor, samples, mouth, subtitle))
    return SourceSound(datum, tag.path, (22050, 44100)[rate], channels + 1, record, tuple(permutations))
