"""Read source bitmap records and decode supported 2D planes without grading."""
from dataclasses import dataclass
import hashlib
import os
import struct
from pathlib import Path

from . import cache, inputs, world

MAX_PIXELS = 16 << 20
MAX_BLOB = 128 << 20
DXT = {14: (8, 1, "DXT1"), 15: (16, 2, "DXT3"), 16: (16, 3, "DXT5")}
PIXEL_BYTES = {0: 1, 1: 1, 2: 1, 3: 2, 6: 2, 8: 2, 9: 2, 10: 4, 11: 4, 17: 1}


def pillow_image():
    try:
        from PIL import Image
    except ImportError as error:
        raise BitmapUnsupported("Install the pinned Pillow dependency from installer/requirements.txt") from error
    if Image.__version__ != "13.0.0":
        raise BitmapUnsupported("Install Pillow 13.0.0 from installer/requirements.txt before processing images")
    return Image


def codec_identity():
    Image = pillow_image()
    from PIL import DdsImagePlugin
    return {"pillow_version": Image.__version__,
            "bcn_module_sha256": hashlib.sha256(Path(Image.core.__file__).read_bytes()).hexdigest(),
            "dds_adapter_sha256": hashlib.sha256(Path(DdsImagePlugin.__file__).read_bytes()).hexdigest()}


class BitmapUnsupported(inputs.InputError):
    """A source encoding is retained but its conversion is not implemented."""


@dataclass(frozen=True)
class P8Palette:
    raw_argb: bytes
    source_sha256: str

    def __post_init__(self):
        if (not isinstance(self.raw_argb, bytes) or len(self.raw_argb) != 1024 or
                hashlib.sha256(self.raw_argb).hexdigest() != self.source_sha256):
            raise inputs.InputError("An explicit verified 256-entry ARGB source-format palette is required")

    @property
    def rgba(self):
        return b"".join(self.raw_argb[i + 1:i + 4] + self.raw_argb[i:i + 1] for i in range(0, 1024, 4))


def read_p8_palette(path, expected_sha256):
    path = Path(path)
    inputs._reject_reparse(path)
    before = inputs._state(path.stat())
    if path.stat().st_size != 1024:
        raise inputs.InputError("P8 format palette must contain exactly 1024 bytes")
    raw = path.read_bytes()
    if inputs._state(path.stat()) != before:
        raise inputs.InputError("P8 format palette changed during reading")
    return P8Palette(raw, expected_sha256)


@dataclass(frozen=True)
class BitmapRecord:
    datum: int
    index: int
    width: int
    height: int
    depth: int
    type: int
    format: int
    flags: int
    registration: tuple
    mipmaps: int
    offset: int
    bytes: int

    def level_shape(self, level):
        if type(level) is not int or level < 0 or level > self.mipmaps:
            raise inputs.InputError("Bitmap mip level exceeds its source count")
        return max(1, self.width >> level), max(1, self.height >> level), max(1, self.depth >> level)

    def level_bytes(self, level):
        w, h, d = self.level_shape(level)
        if self.format in DXT:
            return ((w + 3) // 4) * ((h + 3) // 4) * d * DXT[self.format][0]
        if self.format not in PIXEL_BYTES:
            raise BitmapUnsupported("Source bitmap format requires a verified decoder")
        return w * h * d * PIXEL_BYTES[self.format]


def records(document, datum, schemas, cancelled=lambda: False):
    tag = world._dependency(document, datum, "bitm")
    if tag is None:
        raise inputs.InputError("Bitmap dependency is absent")
    layout, item = schemas.layout("Bitmap"), schemas.layout("BitmapData")
    count, pointer = world._reflexive(document.read_tag, tag.address + layout.field("bitmap data").offset,
                                     item.bytes, maximum=65535)
    result = []
    for index in range(count):
        inputs._check_cancel(cancelled)
        raw = document.read_tag(pointer + index * item.bytes, item.bytes)
        if raw[:4] != b"mtib":
            raise inputs.InputError("Bitmap record has the wrong class signature")
        w, h, d, kind, fmt, flags = struct.unpack_from("<6H", raw, 4)
        registration = struct.unpack_from("<2h", raw, 16)
        mipmaps = struct.unpack_from("<H", raw, 20)[0]
        offset, size = struct.unpack_from("<2I", raw, 24)
        if (not w or not h or not d or w * h * d > MAX_PIXELS or size > MAX_BLOB or
                mipmaps > max(w, h, d).bit_length() - 1 or kind > 3):
            raise inputs.InputError("Bitmap dimensions, type, mip count or byte bound is invalid")
        if kind != 1 and d != 1:
            raise inputs.InputError("Non-volume bitmap has an invalid depth")
        if bool(flags & 2) != (fmt in DXT or fmt == 18) or flags & 8 and flags & 2:
            raise inputs.InputError("Bitmap compression/swizzle flags contradict its format")
        if flags & 8 and any(v & (v - 1) for v in (w, h, d)):
            raise inputs.InputError("Swizzled bitmap dimensions must be powers of two")
        result.append(BitmapRecord(datum, index, w, h, d, kind, fmt, flags,
                                   registration, mipmaps, offset, size))
    return tuple(result)


class ResourceSession:
    """Read bounded external data from a source hashed before and after the session."""
    def __init__(self, observation, expected_hash, cancelled=lambda: False, *, resource_type=1):
        if resource_type not in (1, 2) or observation.file.resource_type != resource_type:
            raise inputs.InputError("Matching bitmap or sound resource source required")
        self.observation, self.expected, self.cancelled = observation, expected_hash, cancelled
        self.stream = None

    def _verify(self):
        self.stream.seek(0)
        digest = hashlib.sha256()
        consumed = 0
        while True:
            inputs._check_cancel(self.cancelled)
            block = self.stream.read(cache.CHUNK)
            if not block:
                break
            consumed += len(block)
            if consumed > self.observation.state[2]:
                raise inputs.InputError("Resource grew during its session")
            digest.update(block)
        if consumed != self.observation.state[2]:
            raise inputs.InputError("Resource was truncated during its session")
        cache._finish_source(self.stream, self.observation, digest, self.expected)

    def __enter__(self):
        self.stream = self.observation.file.path.open("rb")
        try:
            self._verify()
            return self
        except BaseException:
            self.stream.close()
            self.stream = None
            raise

    def read(self, offset, size):
        inputs._check_cancel(self.cancelled)
        if self.stream is None:
            raise inputs.InputError("Resource session is closed")
        if (type(offset) is not int or type(size) is not int or offset < 16 or size < 0 or
                size > MAX_BLOB or offset + size > self.observation.header["names_offset"]):
            raise inputs.InputError("Payload exceeds its resource data region")
        if inputs._state(os.fstat(self.stream.fileno())) != self.observation.state:
            raise inputs.InputError("Resource changed during reading")
        self.stream.seek(offset)
        data = self.stream.read(size)
        if len(data) != size:
            raise inputs.InputError("Resource read was truncated")
        return data

    def __exit__(self, error_type, error, traceback):
        try:
            if error_type is None:
                self._verify()
        finally:
            self.stream.close()
            self.stream = None


def _linear2d(data, width, height, pixel_bytes, cancelled):
    # Morton order consumes only address bits present in each dimension.
    result = bytearray(len(data))
    xbits, ybits = width.bit_length() - 1, height.bit_length() - 1
    for y in range(height):
        inputs._check_cancel(cancelled)
        for x in range(width):
            address, target_bit = 0, 0
            for bit in range(max(xbits, ybits)):
                if bit < xbits:
                    address |= ((x >> bit) & 1) << target_bit
                    target_bit += 1
                if bit < ybits:
                    address |= ((y >> bit) & 1) << target_bit
                    target_bit += 1
            destination = (y * width + x) * pixel_bytes
            result[destination:destination + pixel_bytes] = data[address * pixel_bytes:(address + 1) * pixel_bytes]
    return bytes(result)


def decode_plane(document, record, level=0, external=None, cancelled=lambda: False, palette=None):
    if not isinstance(record, BitmapRecord) or record.type != 0 or record.depth != 1:
        raise BitmapUnsupported("Only source 2D bitmap planes are currently decoded")
    if (min(record.width, record.height) <= 0 or record.width * record.height > MAX_PIXELS or
            record.bytes < 0 or record.bytes > MAX_BLOB or record.mipmaps < 0 or
            record.mipmaps > max(record.width, record.height).bit_length() - 1 or
            bool(record.flags & 2) != (record.format in DXT or record.format == 18) or
            record.flags & 8 and (record.flags & 2 or any(v & (v - 1) for v in (record.width, record.height)))):
        raise inputs.InputError("Bitmap plane record has invalid dimensions, mip count or flags")
    width, height, _ = record.level_shape(level)
    if record.format == 17 and palette is None:
        raise BitmapUnsupported("P8 bump conversion requires a separately verified source palette")
    if record.format == 17 and not isinstance(palette, P8Palette):
        raise inputs.InputError("P8 palette input is not a verified source-format palette")
    palette_rgba = palette.rgba if record.format == 17 else None
    if document.observation.header["version"] == 5 and record.format in DXT and min(width, height) < 4:
        raise BitmapUnsupported("Xbox sub-block mip data is not a valid source image")
    skip = sum(record.level_bytes(m) for m in range(level))
    size = record.level_bytes(level)
    if skip + size > record.bytes:
        raise inputs.InputError("Bitmap mip data exceeds its declared source payload")
    offset = record.offset + skip
    if record.flags & 256:
        if external is None:
            raise inputs.InputError("Bitmap requires its verified external resource")
        data = external.read(offset, size)
    else:
        if offset < 2048 or offset + size > len(document.data):
            raise inputs.InputError("Bitmap payload exceeds its source cache")
        data = document.data[offset:offset + size]
    inputs._check_cancel(cancelled)
    encoded_digest = hashlib.sha256(data).hexdigest()
    if record.flags & 8:
        data = _linear2d(data, width, height, PIXEL_BYTES[record.format], cancelled)
    if record.format in DXT:
        Image = pillow_image()
        _, decoder, name = DXT[record.format]
        try:
            image = Image.frombytes("RGBA", (width, height), data, "bcn", (decoder, name))
            rgba = image.tobytes()
        except (OSError, ValueError) as error:
            raise inputs.InputError("Source DXT block decode failed") from error
    else:
        rgba = bytearray(width * height * 4)
        stride = PIXEL_BYTES[record.format]
        for index in range(width * height):
            if index % width == 0:
                inputs._check_cancel(cancelled)
            value = int.from_bytes(data[index * stride:(index + 1) * stride], "little")
            fmt = record.format
            if fmt == 17:
                color = tuple(palette_rgba[value * 4:value * 4 + 4])
            elif fmt in (0, 1, 2, 3):
                gray = 255 if fmt == 0 else value & 255
                alpha = value & 255 if fmt in (0, 2) else value >> 8 if fmt == 3 else 255
                color = gray, gray, gray, alpha
            elif fmt in (10, 11):
                color = (value >> 16) & 255, (value >> 8) & 255, value & 255, value >> 24 if fmt == 11 else 255
            else:
                bits = {6: (0, 5, 6, 5), 8: (1, 5, 5, 5), 9: (4, 4, 4, 4)}[fmt]
                channels, shift = [], 0
                for width_bits in reversed(bits):
                    maximum = (1 << width_bits) - 1
                    channels.append(((value >> shift) & maximum) * 255 // maximum if maximum else 255)
                    shift += width_bits
                color = channels[2], channels[1], channels[0], channels[3]
            rgba[index * 4:index * 4 + 4] = bytes(color)
        rgba = bytes(rgba)
    result = {"width": width, "height": height, "rgba": rgba,
            "source_bytes": size, "source_sha256": encoded_digest,
            "rgba_sha256": hashlib.sha256(rgba).hexdigest(),
            "color_policy": "source RGBA decoded; no palette, gamma, tint or contrast modification"}
    if palette_rgba is not None:
        result["format_palette_sha256"] = palette.source_sha256
    return result
