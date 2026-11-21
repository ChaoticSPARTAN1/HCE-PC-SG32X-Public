"""Pack the owned-input MPV1 images for the resident map picker."""

import struct

from . import inputs


WIDTH = 128
HEIGHT = 104
PREVIEW_HEADER = struct.Struct(">4s16H")
PREVIEW_BYTES = PREVIEW_HEADER.size + WIDTH * HEIGHT // 2
CATALOG_HEADER = struct.Struct(">4sIHHI")
CATALOG_FILE = "map-preview-catalog.mpvc"


def pack(packets):
    """Return a fixed-stride MPVC catalog in native map registry order."""
    keys = tuple(key for key, _, _ in inputs.MAPS)
    if packets.keys() != set(keys):
        raise inputs.InputError("The map preview catalog requires all 19 map previews")
    ordered = []
    for key in keys:
        packet = packets[key]
        if not isinstance(packet, bytes) or len(packet) != PREVIEW_BYTES:
            raise inputs.InputError("Invalid map preview extent for " + key)
        magic, *palette = PREVIEW_HEADER.unpack_from(packet)
        if magic != b"MPV1" or any(color & 0x8000 for color in palette):
            raise inputs.InputError("Invalid map preview header or palette for " + key)
        ordered.append(packet)
    size = CATALOG_HEADER.size + PREVIEW_BYTES * len(ordered)
    return CATALOG_HEADER.pack(b"MPVC", size, len(ordered), PREVIEW_BYTES, 0) + b"".join(ordered)
