"""Read original font metrics and alpha glyphs without substituting letterforms."""
from dataclasses import dataclass
import hashlib
import struct

from . import inputs, world


@dataclass(frozen=True)
class SourceGlyph:
    code_unit: int
    advance: int
    width: int
    height: int
    origin_x: int
    origin_y: int
    hardware_index: int
    pixels_offset: int
    alpha: bytes


@dataclass(frozen=True)
class SourceFont:
    datum: int
    path: str
    ascending: int
    descending: int
    leading_height: int
    leading_width: int
    encoding: int
    glyphs: tuple[SourceGlyph, ...]
    character_tables: tuple
    source_pixels: bytes

    def summary(self):
        return {"datum": self.datum, "path": self.path, "glyphs": len(self.glyphs),
                "ascending": self.ascending, "descending": self.descending,
                "leading_height": self.leading_height, "leading_width": self.leading_width,
                "encoding": self.encoding, "character_tables": len(self.character_tables),
                "pixels_bytes": len(self.source_pixels),
                "pixels_sha256": hashlib.sha256(self.source_pixels).hexdigest(),
                "scope": "original metrics and alpha bytes; target font packing/layout not completed"}


def decode_font(document, datum, schemas, cancelled=lambda: False):
    tag = world._dependency(document, datum, "font")
    if tag is None:
        raise inputs.InputError("Original source font tag is required")
    layout = schemas.layout("Font")
    raw = document.read_tag(tag.address, layout.bytes)
    get = lambda name, fmt: struct.unpack_from(fmt, raw, layout.field(name).offset)
    size, _, _, pointer, _ = get("pixels", "<5I")
    if size > 64 << 20 or size and not pointer:
        raise inputs.InputError("Source font pixel data exceeds its offline bound")
    pixels = document.read_tag(pointer, size) if size else b""
    encoding = get("encoding type", "<H")[0]
    if encoding > 1:
        raise inputs.InputError("Source font encoding is unsupported")
    glyph_layout = schemas.layout("FontCharacter")
    count, start = world._reflexive(document.read_tag, tag.address + layout.field("characters").offset,
                                   glyph_layout.bytes, maximum=65535)
    glyphs = []
    for index in range(count):
        inputs._check_cancel(cancelled)
        row = document.read_tag(start + index * glyph_layout.bytes, glyph_layout.bytes)
        unit, advance, width, height, x, y, hardware = struct.unpack_from("<H5hH", row)
        offset = struct.unpack_from("<i", row, glyph_layout.field("pixels offset").offset)[0]
        empty = width == 0 or height == 0
        pixel_count = 0 if empty else width * height
        if (abs(width) > 4096 or abs(height) > 4096 or
                not empty and (width < 0 or height < 0) or
                offset < ( -1 if empty else 0) or max(offset, 0) + pixel_count > size):
            raise inputs.InputError("Source font glyph pixel extent is invalid")
        glyphs.append(SourceGlyph(unit, advance, width, height, x, y, hardware, offset,
                                  pixels[offset:offset + pixel_count] if pixel_count else b""))
    table_layout = schemas.layout("FontCharacterTables")
    index_layout = schemas.layout("FontCharacterIndex")
    if index_layout.bytes != 2:
        raise inputs.InputError("Source character table width differs from the pinned format")
    count, pointer = world._reflexive(document.read_tag, tag.address + layout.field("character tables").offset,
                                     table_layout.bytes, maximum=256)
    tables = []
    for index in range(count):
        inputs._check_cancel(cancelled)
        length, address = world._reflexive(document.read_tag, pointer + index * table_layout.bytes +
                                           table_layout.field("character table").offset, 2, maximum=256)
        table = tuple(v[0] for v in struct.iter_unpack("<H", document.read_tag(address, length * 2))) if length else ()
        if any(v != 65535 and v >= len(glyphs) for v in table):
            raise inputs.InputError("Source character table references an invalid glyph")
        tables.append(table)
    metrics = tuple(get(name, "<h")[0] for name in
                    ("ascending height", "descending height", "leading height", "leading width"))
    return SourceFont(datum, tag.path, *metrics, encoding, tuple(glyphs), tuple(tables), pixels)
