"""Cook authored waypoint masks for the indexed 32X HUD."""

import hashlib
import struct

from . import inputs


SIZE = 16
ROTATIONS = 8
FRAMES = 12
HEADER = struct.Struct(">4sI4B")
ART_BYTES = HEADER.size + FRAMES * SIZE * SIZE // 4
LOOKUP_BYTES = 4 * 256
PACKET_BYTES = ART_BYTES + LOOKUP_BYTES


def bake(document, schemas, hud, external, cancelled):
    from PIL import Image, ImageOps
    from .game_ui import _dependency, _field, _sequence_image

    bitmap = _dependency(hud.fields, "arrow bitmap", "bitm")
    bindings = {}
    for row in _field(hud.fields, "waypoint arrows")["records"]:
        name = bytes.fromhex(_field(row, "name")["source_bytes_hex"]).split(b"\0", 1)[0]
        bindings[name] = row
    names = (b"default", b"flag_blue", b"ball_blue")
    if not all(name in bindings for name in names):
        raise inputs.InputError("Source waypoint definitions are incomplete")
    arrows = [bindings[name] for name in names]
    margins = tuple(_field(hud.fields, side + " offset")["values"][0]
                    for side in ("top", "bottom", "left", "right"))
    if margins != (20.0,) * 4:
        raise inputs.InputError("Source waypoint viewport margins differ from the native HUD")
    tint = _field(arrows[0], "color")["values"][0]
    opacity = _field(arrows[0], "opacity")["values"][0]
    common_fields = ("color", "opacity", "off screen sequence index", "occluded sequence index")
    if any(_field(row, field)["values"] != _field(arrows[0], field)["values"]
           for row in arrows[1:] for field in common_fields):
        raise inputs.InputError("Source waypoints require different color or shared arrow parameters")
    sequences = (_field(arrows[0], "off screen sequence index")["values"][0],
                 *(_field(row, "on screen sequence index")["values"][0] for row in arrows),
                 _field(arrows[0], "occluded sequence index")["values"][0])
    masks, receipts = [], []
    for sequence in sequences:
        image, receipt = _sequence_image(document, schemas, bitmap, sequence, external, cancelled)
        alpha = image.getchannel("A")
        extent = alpha.getbbox()
        if not extent:
            raise inputs.InputError("Source waypoint mask is empty")
        masks.append(alpha.crop(extent))
        receipts.append(receipt)
    edge, *icons = masks
    shapes = [edge.rotate(45 * angle, Image.Resampling.BICUBIC, expand=True) for angle in range(ROTATIONS)]
    art = bytearray()
    for shape in (*shapes, *icons):
        fitted = ImageOps.pad(shape, (SIZE, SIZE), Image.Resampling.LANCZOS, color=0)
        shades = [min(3, (alpha + 32) // 64) for alpha in fitted.tobytes()]
        if not any(shades):
            raise inputs.InputError("Scaled waypoint mask is empty")
        art.extend(a << 6 | b << 4 | c << 2 | d for a, b, c, d in
                   zip(shades[::4], shades[1::4], shades[2::4], shades[3::4], strict=True))
    red, green, blue = tint.to_bytes(3, "big")
    if not 0 < opacity <= 1:
        raise inputs.InputError("Source waypoint opacity is invalid")
    packet = HEADER.pack(b"WPT1", PACKET_BYTES, red, green, blue, round(255 * opacity)) + art
    return packet + bytes(LOOKUP_BYTES), {
        "art_sha256": hashlib.sha256(packet).hexdigest(), "source": receipts,
        "tint_rgb": [red, green, blue], "opacity": opacity, "margins": margins,
        "frames": FRAMES, "frame_size": [SIZE, SIZE],
        "scope": "Source icon masks with eight sampled arrow rotations and per-map palette blending",
    }
