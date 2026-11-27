"""Cook the original tracker artwork and bind its translucency to a map palette."""

import hashlib
import struct

from . import hud_waypoints, inputs


SIZE = 32
PHASES = 12
SWEEP_TICKS = 63
ART_BYTES = 4 + 16 * 4 + PHASES * SIZE * SIZE // 2
LOOKUP_BYTES = 16 * 256
PACKET_BYTES = ART_BYTES + LOOKUP_BYTES


def bake(document, schemas, unit, interface, hud, external, cancelled):
    from PIL import Image, ImageChops

    from .game_ui import _color, _dependency, _field, _sequence_image

    evidence = {}
    layers = []
    for name in ("background", "foreground"):
        prefix = "motion sensor " + name
        bitmap = _dependency(unit.fields, prefix + " interface bitmap", "bitm")
        sequence = _field(unit.fields, prefix + " sequence index")["values"][0]
        tint = _field(unit.fields, prefix + " default color")["values"][0].to_bytes(4, "big")
        image, receipt = _sequence_image(document, schemas, bitmap, sequence, external, cancelled)
        if image.size != (64, 64):
            raise inputs.InputError("Tracker source layers require the compiled 64-pixel viewport")
        # The compact 256-color indexed HUD needs vibrant Halo CE blue contrast across dark/warm world palettes.
        alpha_gain = 4.8 if name == "background" else 1.8
        opacity = min(255, round(tint[0] * alpha_gain))
        base_rgb = (28, 92, 184) if name == "background" else (90, 182, 255)
        lifted = tuple(max(base_rgb[c], tint[1 + c]) for c in range(3))
        layer = Image.new("RGBA", image.size, (*lifted, 0))
        layer.putalpha(image.getchannel("A").point(lambda value: (value * opacity + 127) // 255))
        layers.append(layer)
        evidence[name] = {**receipt, "argb": tint.hex(), "target_opacity": opacity}

    sweep_sources = []
    for name in ("sweep bitmap", "sweep bitmap mask"):
        bitmap = _dependency(interface, "motion sensor " + name, "bitm")
        image, receipt = _sequence_image(document, schemas, bitmap, 0, external, cancelled)
        if image.size != (64, 64):
            raise inputs.InputError("Tracker sweep and mask dimensions differ from the source layers")
        sweep_sources.append(image)
        evidence[name] = receipt
    sweep, mask = sweep_sources
    intensity = ImageChops.multiply(sweep.convert("L"), sweep.getchannel("A"))
    background, foreground = layers
    center = tuple(_field(unit.fields, "motion sensor center anchor offset")["values"])
    if any(not 0 <= value < 64 for value in center):
        raise inputs.InputError("Tracker center is outside its source viewport")
    frames = Image.new("RGBA", (SIZE, SIZE * PHASES))
    sweep_tint = _color(_field(hud.fields, "icon color")["values"][1:])
    for phase in range(PHASES):
        time = (phase + 0.5) * SWEEP_TICKS / (30 * PHASES)
        scale = 1 / ((time + 0.0625) * 1.1) if time < 2.0375 else 0.4
        # Sample the source sweep texture around its center, then clip to the HUD mask.
        offset_x, offset_y = (32 - (coord + 1) * scale for coord in center)
        ring = intensity.transform((64, 64), Image.Transform.AFFINE,
                                   (scale, 0, offset_x, 0, scale, offset_y),
                                   Image.Resampling.BILINEAR, fillcolor=0)
        sweep_image = Image.new("RGBA", (64, 64), (*sweep_tint, 0))
        sweep_image.putalpha(ImageChops.multiply(ring, mask.getchannel("A")).point(lambda value: min(255, 3 * value)))
        frame = Image.alpha_composite(Image.alpha_composite(background, sweep_image), foreground)
        frames.paste(frame.resize((SIZE, SIZE), Image.Resampling.BOX), (0, phase * SIZE))

    indexed = frames.quantize(colors=15, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
    rgba = indexed.getpalette("RGBA")
    pixels = indexed.tobytes()
    palette = [(0, 0, 0, 0)]
    remap = {}
    for code in sorted(set(pixels)):
        color = tuple(rgba[code * 4:code * 4 + 4])
        if color[3] < 4:
            remap[code] = 0
        else:
            remap[code] = len(palette)
            palette.append(color)
    if len(palette) > 16:
        raise inputs.InputError("Tracker alpha palette lacks a transparent entry")
    palette.extend([(0, 0, 0, 0)] * (16 - len(palette)))
    art = (b"RDR3" + bytes(channel for color in palette for channel in color) +
           bytes(remap[a] << 4 | remap[b] for a, b in zip(pixels[::2], pixels[1::2], strict=True)))
    return art + bytes(LOOKUP_BYTES), {
        "art_sha256": hashlib.sha256(art).hexdigest(), "source": evidence,
        "source_center": center, "frame_size": [SIZE, SIZE], "phases": PHASES,
        "sweep_ticks": SWEEP_TICKS, "sweep_tint_rgb": sweep_tint,
        "timing_scope": "Original 2.1-second sweep sampled at twelve phases",
        "blend_scope": "Source background, masked sweep and foreground with increased alpha for the 32X palette",
    }


def _rgb(word):
    return tuple(((word >> shift) & 31) * 255 // 31 for shift in (0, 5, 10))


def bind_palette(ui, textures, sky, *, pink=False):
    """Fill the tracker lookup without modifying the world, sky or HUD palettes."""
    from PIL import Image

    if not textures or len(textures) < 64 or textures[:4] != b"TXP5":
        raise inputs.InputError("Tracker blend requires the verified direct texture palette")
    count = struct.unpack_from(">I", textures, 20)[0]
    offset = struct.unpack_from(">I", textures, 28)[0]
    if not 1 <= count <= 252 or offset > len(textures) - 2 * count:
        raise inputs.InputError("Tracker texture palette is invalid")
    words = list(struct.unpack_from(f">{count}H", textures, offset))
    if sky:
        if len(sky) < 20 or sky[:4] != b"SKY1":
            raise inputs.InputError("Tracker sky palette is invalid")
        first, size = struct.unpack_from(">2I", sky, 12)
        if first != count or size > 253 - count or 20 + 2 * size > len(sky):
            raise inputs.InputError("Tracker sky palette extent is invalid")
        words.extend(struct.unpack_from(f">{size}H", sky, 20))
    colors = {i: _rgb(word) for i, word in enumerate(words)}
    if pink:
        colors[0] = _rgb(0x723F)
    colors[253], colors[254], colors[255] = _rgb(struct.unpack_from(">H", ui, 16)[0]), _rgb(
        struct.unpack_from(">H", ui, 40)[0]), (0, 0, 0)
    has_waypoints = ui.startswith(b"GUI4")
    tracker_end = len(ui) - (hud_waypoints.PACKET_BYTES if has_waypoints else 0)
    art = tracker_end - PACKET_BYTES
    if (art < 48 or ui[art:art + 4] not in (b"RDR1", b"RDR2", b"RDR3") or
            any(ui[tracker_end - LOOKUP_BYTES:tracker_end])):
        raise inputs.InputError("Tracker palette source is missing or already bound")
    keys = [i for i in colors if i != 0]
    palette = Image.new("P", (1, 1))
    palette.putpalette([channel for i in keys + [255] * (256 - len(keys)) for channel in colors[i]])
    def blend(rgba):
        blended = bytearray()
        for r, g, b, alpha in struct.iter_unpack(">4B", rgba):
            for index in range(256):
                background = colors.get(index, colors[255])
                blended.extend((old * (255 - alpha) + new * alpha + 127) // 255
                               for old, new in zip(background, (r, g, b), strict=True))
        image = Image.frombytes("RGB", (256, len(rgba) // 4), bytes(blended))
        mapped = image.quantize(palette=palette, dither=Image.Dither.NONE).tobytes()
        return bytes(range(256)) + bytes(keys[i] if i < len(keys) else 255 for i in mapped[256:])

    tracker = ui[:tracker_end - LOOKUP_BYTES] + blend(ui[art + 4:art + 68])
    if not has_waypoints:
        return tracker
    magic, size, red, green, blue, opacity = hud_waypoints.HEADER.unpack_from(ui, tracker_end)
    if magic != b"WPT1" or size != hud_waypoints.PACKET_BYTES or opacity != 128 or any(ui[-hud_waypoints.LOOKUP_BYTES:]):
        raise inputs.InputError("Waypoint palette source is missing or already bound")
    waypoint_tints = bytes(value for shade in range(4) for value in (red, green, blue, opacity * shade // 3))
    return tracker + ui[tracker_end:-hud_waypoints.LOOKUP_BYTES] + blend(waypoint_tints)
