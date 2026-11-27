"""Cook source-backed shell, HUD, and PWM clips from validated installation inputs."""

from array import array
from contextlib import ExitStack
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory

from . import audio_codec, audio_source, bitmaps, cache, fonts, hud_waypoints, inputs, map_previews, menu_ring, sandbox, tagrecords, title_badge
from .layouts import LayoutCatalog, LOCK_SHA256


UI_ALIAS = "xbox/ui.map"
PROFILE_ROOT = r"ui\shell\main_menu\multiplayer_type_select\split_screen\4way_profile_select"
PWM_RATE = 22050
GUI_HEADER = struct.Struct(">4sIHHI")
GLYPH = struct.Struct(">bbBBBBH")
IMAGE = struct.Struct(">HHI")
CLIP = struct.Struct(">BBHII")
SPRITES = (
    (r"ui\shell\main_menu\halo_logo", 0, (272, 83), True),
    (r"ui\shell\bitmaps\split_screen_bkd", 0, (146, 40), "fill"),
    (PROFILE_ROOT + r"\4way_profile_border", 0, (146, 40), "fill"),
    (r"ui\shell\bitmaps\postgame_carnage_report", 0, (320, 162), "fill"),
    (r"ui\hud\bitmaps\hud_health_base", 0, (60, 15), True),
    (r"ui\hud\bitmaps\combined\hud_reticles", 0, (21, 21), True),
) + tuple((r"ui\shell\bitmaps\colors_sm", index, (30, 36), True) for index in range(18))
MAIN_ROOT = r"ui\shell\main_menu"
MULTIPLAYER_ROOT = MAIN_ROOT + r"\multiplayer_type_select"
SHELL_ART = (
    (r"ui\shell\bitmaps\gradient", 0, (4, 224), False),
    *((MAIN_ROOT + "\\menu_" + name, 0, (128, 15), True)
      for name in ("load_campaign", "multiplayer", "settings", "game_demos")),
    (r"ui\shell\bitmaps\list_item_bkd", 1, (116, 15), False),
    (MULTIPLAYER_ROOT + r"\header_multiplayer", 0, (131, 28), False),
    (MULTIPLAYER_ROOT + r"\connected\4way_profile_select\header_select_profile", 0, (155, 28), False),
    (MULTIPLAYER_ROOT + r"\mp_map_select\header_select_map", 0, (153, 28), False),
    (MAIN_ROOT + r"\gametype_select\header_select_gametype", 0, (186, 28), False),
)
SHELL_LISTS = (
    (MAIN_ROOT + r"\main_menu_select_list", ("LOAD CAMPAIGN", "MULTIPLAYER", "SETTINGS", "GAME DEMOS")),
    (MULTIPLAYER_ROOT + r"\multiplayer_type_select_list",
     ("COOPERATIVE PLAY", "SPLIT SCREEN", "SYSTEM LINK PLAY", "EDIT GAMETYPES")),
)


def _digest(payload):
    return hashlib.sha256(payload).hexdigest()


def _tag(document, group, path):
    matches = [tag for tag in document.tags if tag.group == group and tag.path == path]
    if len(matches) != 1:
        raise inputs.InputError("Required source UI tag is absent or ambiguous: " + path)
    return matches[0]


def _field(fields, name):
    found = [item for item in fields if item["name"] == name]
    if len(found) != 1:
        raise inputs.InputError("Required source UI field is absent or ambiguous: " + name)
    return found[0]


def _read(document, schemas, group, path, cancelled):
    return tagrecords.read_tag(document, _tag(document, group, path).datum, schemas, cancelled)


def _dependency(record, name, group):
    bound = _field(record, name)["dependency"]
    if bound["group"] != group:
        raise inputs.InputError("Source UI dependency has no compatible tag: " + name)
    return bound


def _color(rgb):
    return tuple(int(round(max(0.0, min(1.0, channel)) * 255)) for channel in rgb)


def _bgr555(rgb):
    red, green, blue = ((channel * 31 + 127) // 255 for channel in rgb)
    return red | (green << 5) | (blue << 10)


def _shell_bindings(document, schemas, cancelled):
    bindings = []
    for path, expected in SHELL_LISTS:
        widget = _read(document, schemas, 'DeLa', path, cancelled)
        children = []
        for row in _field(widget.fields, 'child widgets')['records']:
            child = _dependency(row, 'widget tag', 'DeLa')
            record = tagrecords.read_tag(document, child['datum'], schemas, cancelled)
            label = _dependency(record.fields, 'text label unicode strings list', 'ustr')
            strings = tagrecords.read_tag(document, label['datum'], schemas, cancelled)
            index = _field(record.fields, 'string list index')['values'][0]
            entries = _field(strings.fields, 'strings')['records']
            if not 0 <= index < len(entries):
                raise inputs.InputError('Source menu label index is invalid')
            descriptor = bytes.fromhex(_field(entries[index], 'string')['source_bytes_hex'])
            size, _, _, pointer, _ = struct.unpack('<5I', descriptor)
            if not 2 <= size <= 1024 or size % 2:
                raise inputs.InputError('Source menu label exceeds its UTF-16 bound')
            raw = document.read_tag(pointer, size)
            text = raw.decode('utf-16-le').rstrip('\0')
            if not text.isascii():
                raise inputs.InputError('Source menu label is outside the native font subset')
            events = _field(record.fields, 'event handlers')['records']
            links = [field['dependency']['path'] for event in events for field in event
                     if field['name'] == 'widget tag' and field['dependency']['group'] == 'DeLa']
            children.append({'path': child['path'], 'label': text, 'label_sha256': _digest(raw), 'targets': links})
        if tuple(child['label'] for child in children) != expected:
            raise inputs.InputError('Xbox menu order differs from the native shell profile')
        bindings.append({'path': widget.path, 'sha256': widget.source_records_sha256, 'children': children})
    return bindings


def _sprite(document, schemas, spec, cancelled):
    from PIL import Image

    path, index, dimensions, trim = spec
    tag = _tag(document, "bitm", path)
    records = bitmaps.records(document, tag.datum, schemas, cancelled)
    if not 0 <= index < len(records):
        raise inputs.InputError("Required source UI bitmap index is absent: " + path)
    plane = bitmaps.decode_plane(document, records[index], cancelled=cancelled)
    image = Image.frombytes("RGBA", (plane["width"], plane["height"]), plane["rgba"])
    extent = image.getchannel("A").getbbox()
    if not extent:
        raise inputs.InputError("Required source UI bitmap is empty: " + path)
    if trim == "fill":
        image = image.crop(extent).resize(dimensions, Image.Resampling.LANCZOS)
    elif trim:
        image = image.crop(extent)
        image.thumbnail(dimensions, Image.Resampling.LANCZOS)
        canvas = Image.new("RGBA", dimensions)
        canvas.paste(image, ((dimensions[0] - image.width) // 2, (dimensions[1] - image.height) // 2))
        image = canvas
    else:
        image = image.resize(dimensions, Image.Resampling.LANCZOS)
    return image, {
        "path": path, "datum": tag.datum, "index": index,
        "source_size": [plane["width"], plane["height"]],
        "source_alpha_extent": extent, "target_size": dimensions, "trim": trim,
        "source_bytes_sha256": plane["source_sha256"], "source_rgba_sha256": plane["rgba_sha256"],
        "target_rgba_sha256": _digest(image.tobytes()),
    }


def _armor_ramps(document, schemas, cancelled):
    """Sample the same armor highlights across the 18 original profile thumbnails."""
    from statistics import median

    tag = _tag(document, "bitm", r"ui\shell\bitmaps\colors_sm")
    rows = bitmaps.records(document, tag.datum, schemas, cancelled)[:18]
    frames = [bitmaps.decode_plane(document, row, cancelled=cancelled) for row in rows]
    if len(frames) != 18 or len({(frame["width"], frame["height"]) for frame in frames}) != 1:
        raise inputs.InputError("Source profile thumbnails lack a shared armor color layout")
    images = [frame["rgba"] for frame in frames]
    candidates = []
    for pos in range(0, len(images[0]), 4):
        if not pos % 4096:
            inputs._check_cancel(cancelled)
        if any(image[pos + 3] < 128 for image in images):
            continue
        channels = zip(*(image[pos:pos + 3] for image in images))
        contrast = sum(max(channel) - min(channel) for channel in channels)
        candidates.append((contrast, pos))
    if len(candidates) < 64:
        raise inputs.InputError("Source profile thumbnails lack opaque shared color samples")
    samples = [pos for _, pos in sorted(candidates, reverse=True)[:64]]
    colors = [tuple(round(median(image[pos + c] for pos in samples)) for c in range(3)) for image in images]
    ramps = [[_bgr555(tuple((value * shade + 127) // 255 for value in color)) for shade in (128, 192, 255)]
             for color in colors]
    return {"path": tag.path, "datum": tag.datum, "rgb": colors, "ramps_bgr555": ramps,
            "source_sha256": [frame["source_sha256"] for frame in frames],
            "sample_offsets": samples}


def _sequence_image(document, schemas, bitmap, sequence_index, external, cancelled):
    from PIL import Image

    tag = tagrecords.read_tag(document, bitmap["datum"], schemas, cancelled)
    sequences = _field(tag.fields, "bitmap group sequence")["records"]
    if not 0 <= sequence_index < len(sequences):
        raise inputs.InputError("HUD sequence exceeds its bitmap group")
    sequence = sequences[sequence_index]
    sprites = _field(sequence, "sprites")["records"]
    uv = None
    if sprites:
        sprite = sprites[0]
        index = _field(sprite, "bitmap index")["values"][0]
        uv = tuple(_field(sprite, side)["values"][0] for side in ("left", "top", "right", "bottom"))
        if not (0 <= uv[0] < uv[2] <= 1 and 0 <= uv[1] < uv[3] <= 1):
            raise inputs.InputError("HUD sprite UV bounds are invalid")
    else:
        index = _field(sequence, "first bitmap index")["values"][0]
        if _field(sequence, "bitmap count")["values"][0] <= 0:
            raise inputs.InputError("HUD sequence has no frames")
    records = bitmaps.records(document, tag.datum, schemas, cancelled)
    if not 0 <= index < len(records):
        raise inputs.InputError("HUD bitmap index exceeds the source table")
    plane = bitmaps.decode_plane(document, records[index], external=external, cancelled=cancelled)
    image = Image.frombytes("RGBA", (plane["width"], plane["height"]), plane["rgba"])
    extent = (0, 0, image.width, image.height)
    if uv is not None:
        extent = tuple(round(v * n) for v, n in zip(uv, (image.width, image.height) * 2))
        if extent[0] >= extent[2] or extent[1] >= extent[3]:
            raise inputs.InputError("HUD sprite rounds to an empty source rectangle")
        image = image.crop(extent)
    return image, {
        "source_alias": document.observation.file.alias, "bitmap_path": tag.path, "bitmap_datum": tag.datum,
        "sequence_index": sequence_index, "bitmap_index": index, "source_rectangle": extent,
        "source_bytes_sha256": plane["source_sha256"], "source_rgba_sha256": plane["rgba_sha256"],
    }


def _reticle(document, schemas, weapon, external, cancelled, *, mounted=False):
    from PIL import Image

    bind = _dependency(weapon.fields, "hud interface", "wphi")
    hud = tagrecords.read_tag(document, bind["datum"], schemas, cancelled)
    candidates = []
    for row in _field(hud.fields, "crosshairs")["records"]:
        if _field(row, "crosshair type")["values"][0] != 0:
            continue
        bitmap = _dependency(row, "crosshair bitmap", "bitm")
        for overlay in _field(row, "crosshair overlays")["records"]:
            flags = _field(overlay, "flags")["values"][0]
            if not flags & 4:
                candidates.append((bitmap, overlay))
    if not candidates:
        raise bitmaps.BitmapUnsupported("No source unzoomed aim overlay")
    bitmap, overlay = candidates[0]
    sequence_index = _field(overlay, "sequence index")["values"][0]
    image, evidence = _sequence_image(document, schemas, bitmap, sequence_index, external, cancelled)
    if mounted:
        # Crosshairs are centered independently of the weapon panel anchor.
        scale_x, scale_y = (_field(overlay, axis + " scale")["values"][0] for axis in ("width", "height"))
        offset_x, offset_y = _field(overlay, "anchor offset")["values"]
        offset = (round(offset_x / 2), round(offset_y * 7 / 15))
        target = (max(1, round(image.width * scale_x / 2)), max(1, round(image.height * scale_y * 7 / 15)))
        extent = tuple(size + 2 * abs(position) for size, position in zip(target, offset, strict=True))
        evidence.update(anchor_offset=[offset_x, offset_y], width_scale=scale_x, height_scale=scale_y,
                        target_anchor_offset=offset)
    else:
        target = (max(1, (image.width + 1) // 2), max(1, (image.height * 7 + 7) // 15))
        extent = target
    if extent[0] > 320 or extent[1] > 224:
        raise bitmaps.BitmapUnsupported("Reticle does not fit the 320x224 HUD")
    image = image.resize(target, Image.Resampling.LANCZOS)
    if mounted and extent != target:
        canvas = Image.new("RGBA", extent)
        canvas.paste(image, tuple(2 * max(0, position) for position in offset))
        image = canvas
    return image, {
        **evidence,
        "weapon_path": weapon.path, "weapon_datum": weapon.datum,
        "weapon_source_records_sha256": weapon.source_records_sha256,
        "hud_path": hud.path, "hud_datum": hud.datum, "hud_source_records_sha256": hud.source_records_sha256,
        "target_size": extent,
        "target_rgba_sha256": _digest(image.tobytes()), "other_unzoomed_overlays": len(candidates) - 1,
    }


def _mounted_reticles(documents, schemas, external, cancelled):
    from . import gameplay_vehicles
    from .gameplay import _fields

    assets = []
    for kind, (alias, path) in enumerate(sandbox.VEHICLES):
        document = documents.get(alias)
        if document is None:
            assets.append(((1, 1), b"\0", {"vehicle_id": kind, "vehicle_path": path, "reason": "Source map not selected"}))
            continue
        vehicle = _read(document, schemas, "vehi", path, cancelled)
        _, binding = gameplay_vehicles._gun(document, _fields(vehicle.fields), schemas, cancelled)
        if binding is None:
            assets.append(((1, 1), b"\0", {"vehicle_id": kind, "vehicle_path": path, "reason": "No supported source mounted trigger"}))
            continue
        weapon = _read(document, schemas, "weap", binding["weapon"]["path"], cancelled)
        image, receipt = _reticle(document, schemas, weapon, external, cancelled, mounted=True)
        hud = tagrecords.read_tag(document, receipt["hud_datum"], schemas, cancelled)
        elements = {name: len(_field(hud.fields, name)["records"]) for name in
                    ("static elements", "meter elements", "number elements", "overlay elements")}
        pixels = bytearray((image.width * image.height + 7) // 8)
        for index, alpha in enumerate(image.getchannel("A").tobytes()):
            if alpha >= 96:
                pixels[index // 8] |= 0x80 >> (index & 7)
        if not any(pixels):
            raise inputs.InputError("Source mounted reticle became empty on conversion: " + path)
        assets.append((image.size, pixels, {**receipt, "vehicle_id": kind, "vehicle_path": path,
                         "vehicle_source_records_sha256": vehicle.source_records_sha256,
                         "source_trigger": binding["source_trigger"], "weapon_panel_elements": elements,
                         "target_index_sha256": _digest(pixels)}))
    return assets


def _multiplayer_hud(documents, schemas, external, cancelled):
    from PIL import Image

    source = documents["xbox/beavercreek.map"]
    unit = _read(source, schemas, "unhi", r"ui\hud\cyborg_mp", cancelled)
    globals_tag = _read(source, schemas, "matg", r"globals\globals", cancelled)
    interface, = _field(globals_tag.fields, "interface bitmaps")["records"]
    hud = tagrecords.read_tag(source, _dependency(interface, "hud globals", "hudg")["datum"], schemas, cancelled)
    radar_range = round(_field(hud.fields, "motion sensor range")["values"][0] * 256)
    if not 256 <= radar_range <= 128 * 256:
        raise inputs.InputError("Motion tracker range is outside the supported HUD profile")
    assets = []

    def add(document, bitmap, sequence, size, *, meter=False, trim=True, intensity=False, fit=False):
        image, receipt = _sequence_image(document, schemas, bitmap, sequence, external, cancelled)
        if trim:
            box = image.getchannel("A").getbbox()
            if box is not None:
                image = image.crop(box)
        if fit:
            image.thumbnail(size, Image.Resampling.LANCZOS)
            target = Image.new("RGBA", size)
            target.paste(image, ((size[0] - image.width) // 2, (size[1] - image.height) // 2))
            image = target
        else:
            image = image.resize(size, Image.Resampling.LANCZOS)
        pixels = bytearray((image.width * image.height + (1 if meter else 7)) // (2 if meter else 8))
        for i, (red, _, _, alpha) in enumerate(image.getdata()):
            if alpha < 65 or (intensity and red < 100):
                continue
            if meter:
                value = 1 + (red * 14 + 127) // 255
                pixels[i // 2] |= value << (4 if i % 2 == 0 else 0)
            else:
                pixels[i // 8] |= 0x80 >> (i % 8)
        assets.append((size, pixels, {**receipt, "target_size": size, "target_index_sha256": _digest(pixels)}))

    def unit_image(prefix, key, size, **options):
        bitmap = _dependency(unit.fields, prefix + " " + key, "bitm")
        sequence = _field(unit.fields, prefix + " sequence index")["values"][0]
        add(source, bitmap, sequence, size, **options)

    unit_image("shield panel background", "interface bitmap", (50, 8))
    unit_image("shield panel meter", "meter bitmap", (48, 7), meter=True)
    unit_image("health panel meter", "meter bitmap", (39, 4), meter=True)
    unit_image("motion sensor background", "interface bitmap", (32, 32), trim=False)
    unit_image("motion sensor foreground", "interface bitmap", (32, 32), trim=False, intensity=True)
    add(source, _dependency(interface, "motion sensor blip bitmap", "bitm"), 0, (5, 5))
    for path in (r"ui\hud\default", r"ui\hud\plasma_flare"):
        grenade = _read(source, schemas, "grhi", path, cancelled)
        overlay = _field(grenade.fields, "total grenades overlays")["records"][0]
        bitmap = _dependency(grenade.fields, "total grenades overlay bitmap", "bitm")
        add(source, bitmap, _field(overlay, "sequence index")["values"][0], (7, 7))
    for alias, path in sandbox.WEAPONS:
        document = documents[alias]
        weapon = _read(document, schemas, "weap", path, cancelled)
        interface_tag = _dependency(weapon.fields, "hud interface", "wphi")
        weapon_hud = tagrecords.read_tag(document, interface_tag["datum"], schemas, cancelled)
        icon = _field(weapon_hud.fields, "messaging information sequence index")["values"][0]
        document_hud = _read(document, schemas, "hudg", hud.path, cancelled)
        add(document, _dependency(document_hud.fields, "icon bitmap", "bitm"), icon, (28, 10), fit=True)
    for alias, path in sandbox.WEAPONS:
        document = documents[alias]
        weapon = _read(document, schemas, "weap", path, cancelled)
        bind = _dependency(weapon.fields, "hud interface", "wphi")
        weapon_hud = tagrecords.read_tag(document, bind["datum"], schemas, cancelled)
        elements = _field(weapon_hud.fields, "meter elements")["records"]
        if not elements:
            child = _dependency(weapon_hud.fields, "child hud", "wphi")
            inherited = tagrecords.read_tag(document, child["datum"], schemas, cancelled)
            elements = _field(inherited.fields, "meter elements")["records"]
        if not elements:
            assets.append(((1, 1), b"\0", {"weapon_path": path, "reason": "Source HUD has no weapon meter"}))
            continue
        meter = elements[0]
        add(document, _dependency(meter, "meter bitmap", "bitm"),
            _field(meter, "sequence index")["values"][0], (40, 7), meter=True)
    from . import motion_tracker

    mounts = _mounted_reticles(documents, schemas, external, cancelled)
    assets.extend(mounts)
    tracker, tracker_receipt = motion_tracker.bake(source, schemas, unit, interface, hud, external, cancelled)
    waypoints, waypoint_receipt = hud_waypoints.bake(source, schemas, hud, external, cancelled)
    return radar_range, assets, {"unit": unit.source_records_sha256, "globals": globals_tag.source_records_sha256,
                                 "sensor_range_q8": radar_range, "motion_tracker": tracker_receipt,
                                 "mounted_reticles": [receipt for _, _, receipt in mounts],
                                 "waypoints": waypoint_receipt}, tracker, waypoints


def cook_ui(document, schemas, cancelled=lambda: False, *, documents=None, bitmap_resource=None):
    """Return GUI1 bytes and a source binding receipt. No input or output is mutated."""
    from PIL import Image

    if document.observation.file.alias != UI_ALIAS:
        raise inputs.InputError("The selected Xbox user-interface cache is required")
    tag = _tag(document, "font", r"ui\small_ui")
    font = fonts.decode_font(document, tag.datum, schemas, cancelled)
    by_code = {glyph.code_unit: glyph for glyph in font.glyphs}
    glyph_table, glyph_pixels = bytearray(), bytearray()
    for code in range(32, 127):
        glyph = by_code.get(code)
        if glyph is None or not 0 < glyph.advance <= 32:
            raise inputs.InputError("Source menu font is missing a required ASCII glyph")
        w, h = (glyph.width, glyph.height) if glyph.alpha else (0, 0)
        x, y = -glyph.origin_x, -glyph.origin_y
        if not (0 <= w <= 32 and 0 <= h <= 32 and -128 <= x <= 127 and -128 <= y <= 127):
            raise inputs.InputError("Source glyph bounds exceed the target UI packet")
        glyph_table.extend(GLYPH.pack(x, y, w, h, glyph.advance, 0, len(glyph_pixels)))
        glyph_pixels.extend(1 if alpha >= 96 else 0 for alpha in glyph.alpha)

    bindings = []
    for path in (PROFILE_ROOT + r"\4way_start2join_screen", PROFILE_ROOT + r"\4way_start2join",
                 PROFILE_ROOT + r"\qtr_screen_start2join", PROFILE_ROOT + r"\qtr_screen_profile_selected"):
        record = _read(document, schemas, "DeLa", path, cancelled)
        raw = bytes.fromhex(_field(record.fields, "bounds")["source_bytes_hex"])
        bindings.append({"path": path, "datum": record.datum,
                         "bounds_tlbr": struct.unpack("<4h", raw),
                         "source_records_sha256": record.source_records_sha256})
    hud = _read(document, schemas, "hudg", r"ui\hud\default", cancelled)
    hud_alpha, *hud_rgb = _field(hud.fields, "icon color")["values"]
    tint = _read(document, schemas, "DeLa", PROFILE_ROOT + r"\qtr_screen_profile_selected_text", cancelled)
    _, *text_rgb = _field(tint.fields, "text color")["values"]
    pairs = [_sprite(document, schemas, spec, cancelled) for spec in SPRITES]
    documents = documents or {}
    for alias, path in sandbox.WEAPONS:
        scene = documents.get(alias)
        if scene is None:
            pairs.append((Image.new("RGBA", (1, 1)), {"weapon_path": path, "reason": "Source map not selected"}))
            continue
        weapon = _read(scene, schemas, "weap", path, cancelled)
        try:
            pairs.append(_reticle(scene, schemas, weapon, bitmap_resource, cancelled))
        except bitmaps.BitmapUnsupported as error:
            pairs.append((Image.new("RGBA", (1, 1)), {"weapon_path": path, "reason": str(error)}))
    shell = _shell_bindings(document, schemas, cancelled)
    pairs.extend(_sprite(document, schemas, spec, cancelled) for spec in SHELL_ART)
    radar_range, hud_assets, hud_evidence, tracker, waypoints = (0, (), None, b"", b"")
    if {alias for alias, _ in sandbox.WEAPONS} <= documents.keys():
        radar_range, hud_assets, hud_evidence, tracker, waypoints = _multiplayer_hud(documents, schemas, bitmap_resource, cancelled)
    images, receipts = zip(*pairs)
    opaque = bytearray()
    for image in images:
        opaque.extend(channel for red, green, blue, alpha in image.getdata()
                      if alpha >= 96 for channel in (red, green, blue))
    if not opaque:
        raise inputs.InputError("Source UI graphics do not supply palette samples")
    # Padding supplies a complete row without changing the source histogram materially.
    row_bytes = 256 * 3
    opaque.extend(opaque[:3] * (((-len(opaque)) % row_bytes) // 3))
    atlas = Image.frombytes("RGB", (256, len(opaque) // row_bytes), bytes(opaque))
    quantized = atlas.quantize(colors=11, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    palette_raw = quantized.getpalette()
    colors = [tuple(palette_raw[i:i + 3]) for i in range(0, 33, 3)]
    palette_rgb = [_color(hud_rgb), *colors, _color(channel * hud_alpha for channel in hud_rgb),
                   (255, 255, 255), _color(text_rgb), min(colors, key=lambda c: (sum(c), c))]
    palette_image = Image.new("P", (1, 1))
    palette_image.putpalette([channel for color in colors + [colors[-1]] * 245 for channel in color])

    image_count = len(images) + len(hud_assets)
    body_start = GUI_HEADER.size + 32 + len(glyph_table) + image_count * IMAGE.size
    image_table, body = bytearray(), bytearray(glyph_pixels)
    for image, receipt in zip(images, receipts):
        inputs._check_cancel(cancelled)
        mapped = image.convert("RGB").quantize(palette=palette_image, dither=Image.Dither.NONE).tobytes()
        pixels = bytes(min(color, 10) + 1 if alpha >= 96 else 0
                       for color, alpha in zip(mapped, image.getchannel("A").tobytes()))
        image_table.extend(IMAGE.pack(image.width, image.height, body_start + len(body)))
        packed = bytearray(pixels[::2])
        for i, low in enumerate(pixels[1::2]):
            packed[i] = packed[i] << 4 | low
        if len(pixels) & 1:
            packed[-1] <<= 4
        body.extend(packed)
        receipt["target_index_sha256"] = _digest(pixels)
    for size, pixels, _ in hud_assets:
        image_table.extend(IMAGE.pack(*size, body_start + len(body)))
        body.extend(pixels)
    packet = (GUI_HEADER.pack(b"GUI4" if waypoints else b"GUI3" if tracker else b"GUI2", body_start + len(body) + len(tracker) + len(waypoints),
                              95, image_count, radar_range) + struct.pack(">16H", *map(_bgr555, palette_rgb)) +
              glyph_table + image_table + body + tracker + waypoints)
    return bytes(packet), {
        "font": font.summary(), "target_glyph_mask_sha256": _digest(glyph_pixels),
        "indexed_image_format": "GUI2/GUI4 high-nibble-first palette indices; glyphs and multiplayer HUD encodings retained",
        "armor_colors": _armor_ramps(document, schemas, cancelled),
        "source_widgets": bindings, "source_shell_lists": shell, "images": receipts, "palette_rgb": palette_rgb,
        "multiplayer_hud": hud_evidence, "multiplayer_hud_images": [row[2] for row in hud_assets],
        "hud_source": {"path": hud.path, "datum": hud.datum, "source_records_sha256": hud.source_records_sha256},
        "menu_text_source": {"path": tint.path, "datum": tint.datum, "source_records_sha256": tint.source_records_sha256},
        "conversion": "ASCII glyph alpha and image alpha threshold 96, 11-color common image palette, BGR555, source widget bounds adapted to 320x224. HUD icon RGB and alpha-derived dim tint come from source HUD globals.",
        "scope": "Source-derived artwork, glyphs and four-quadrant split-screen lobby. Layout and target pad prompts are adaptations.",
    }


@dataclass(frozen=True)
class AudioClip:
    clip_id: int
    repeat: int
    samples: bytes
    binding: dict


MAX_AUDIO_CLIPS = 160


def cook_sound(document, datum, schemas, clip_id, repeat, external=None, cancelled=lambda: False, *, permutation=0):
    """Decode one original pitch/permutation chain, with deterministic downmix and box resampling."""
    if (repeat not in (1, 2, 4, 8) or type(clip_id) is not int or not 0 <= clip_id < 255 or
            type(permutation) is not int or permutation < 0):
        raise inputs.InputError("Unsupported target audio clip, sample rate, or permutation")
    source = audio_source.decode_sound(document, datum, schemas, external, cancelled)
    by_id = {perm.permutation: perm for perm in source.permutations if perm.pitch_range == 0}
    pcm = bytearray()
    evidence = []
    cursor = permutation
    while cursor != -1:
        perm = by_id.get(cursor)
        if perm is None or not perm.samples:
            raise inputs.InputError("Source audio continuation is absent or empty: " + source.path)
        decoded = audio_codec.decode_pcm16(perm.samples, perm.encoding, source.channels, cancelled)
        pcm.extend(decoded)
        evidence.append({"permutation": cursor, "next": perm.next_permutation, "format": perm.encoding,
                         "encoded_sha256": _digest(perm.samples), "pcm_sha256": _digest(decoded)})
        cursor = perm.next_permutation
    if not len(pcm) or len(pcm) > 64 << 20:
        raise inputs.InputError("Decoded source audio exceeds its target cook bound")
    data = array("h")
    data.frombytes(pcm)
    if sys.byteorder != "little":
        data.byteswap()
    step = source.sample_rate * repeat // PWM_RATE * source.channels
    samples = bytearray()
    for first in range(0, len(data), step):
        if not (first // step) % 4096:
            inputs._check_cancel(cancelled)
        chunk = data[first:first + step]
        signed = (sum(chunk) + 128 * len(chunk)) // (256 * len(chunk))
        samples.append(max(-128, min(127, signed)) & 255)
    binding = {
        "clip_id": clip_id, "source_alias": document.observation.file.alias,
        "datum": datum, "path": source.path, "pitch_range": 0, "permutations": evidence,
        "source_records_sha256": source.metadata.source_records_sha256,
        "source_channels": source.channels, "source_rate": source.sample_rate,
        "target_pwm_periods_per_sample": repeat, "target_bytes": len(samples),
        "target_sha256": _digest(samples),
    }
    if permutation:
        binding["start_permutation"] = permutation
    return AudioClip(clip_id, repeat, bytes(samples), binding)


def pack_audio(clips):
    clips = sorted(clips, key=lambda clip: clip.clip_id)
    if not 1 <= len(clips) <= MAX_AUDIO_CLIPS or len({c.clip_id for c in clips}) != len(clips):
        raise inputs.InputError("Audio bank needs unique clip IDs within its descriptor budget")
    table, samples = bytearray(), bytearray()
    start = GUI_HEADER.size + len(clips) * CLIP.size
    offsets = {}
    for clip in clips:
        if (not 0 <= clip.clip_id < 255 or clip.repeat not in (1, 2, 4, 8) or
                not isinstance(clip.samples, bytes) or not clip.samples):
            raise inputs.InputError("Invalid packed PCM clip")
        key = clip.repeat, clip.samples
        if key not in offsets:
            offsets[key] = start + len(samples)
            samples.extend(clip.samples)
        table.extend(CLIP.pack(clip.clip_id, clip.repeat, 0, offsets[key], len(clip.samples)))
    if start + len(samples) > 4 << 20:
        raise inputs.InputError("Audio bank exceeds its four MiB packet bound")
    return bytes(GUI_HEADER.pack(b"GUA1", start + len(samples), len(clips), PWM_RATE, 0) + table + samples)


def _lsnd_sound(document, schemas, bind, role, cancelled):
    if bind["group"] != "lsnd" or bind["datum"] == 0xFFFFFFFF:
        raise inputs.InputError("Source looping sound dependency is absent")
    looping = tagrecords.read_tag(document, bind["datum"], schemas, cancelled)
    tracks = _field(looping.fields, "tracks")["records"]
    if not tracks:
        raise inputs.InputError("Source looping sound has no tracks: " + looping.path)
    sound = _dependency(tracks[0], role, "snd!")
    return sound, looping


def _attachment_lsnds(record):
    result = []
    for row in _field(record.fields, "attachments")["records"]:
        dep = _field(row, "type")["dependency"]
        if dep["group"] == "lsnd" and dep["datum"] != 0xFFFFFFFF:
            result.append(dep)
    return result


def _mix_pcm8(sources, clip_id, repeat, source_alias, *, mix_note="Simultaneous signed PCM8 sum"):
    from itertools import zip_longest

    samples = bytes(max(-128, min(127, sum((v ^ 128) - 128 for v in row))) & 255
                    for row in zip_longest(*(c.samples for c in sources), fillvalue=0))
    receipt = {
        "clip_id": clip_id, "source_alias": source_alias,
        "target_pwm_periods_per_sample": repeat, "target_bytes": len(samples),
        "target_sha256": _digest(samples),
        "components": [clip.binding for clip in sources], "mix": mix_note,
    }
    return AudioClip(clip_id, repeat, samples, receipt)


def _effect_sounds(document, schemas, bind, cancelled, *, immediate=False):
    if bind["group"] == "snd!":
        return [(bind, None)]
    if bind["group"] != "effe":
        return []
    effect = tagrecords.read_tag(document, bind["datum"], schemas, cancelled)
    result = []
    for event in _field(effect.fields, "events")["records"]:
        if immediate and _field(event, "delay bounds")["values"] != (0.0, 0.0):
            continue
        for part in _field(event, "parts")["records"]:
            dep = _field(part, "type")["dependency"]
            if dep["group"] == "snd!":
                result.append((dep, effect))
    return result


def _fire_dependencies(document, schemas, trigger, cancelled, *, immediate=False):
    return [sound for row in _field(trigger, "firing effects")["records"]
            for sound in _effect_sounds(document, schemas, _field(row, "firing effect")["dependency"],
                                        cancelled, immediate=immediate)]


def _animation_clips(document, schemas, weapon, spec, external, cancelled, *, repeat=2):
    dep = _field(weapon.fields, "first person animations")["dependency"]
    if dep["group"] != "antr":
        return [], [{"clip_id": clip_id, "source": weapon.path,
                     "reason": "First-person animation graph is absent"} for clip_id, _ in spec]
    graph = tagrecords.read_tag(document, dep["datum"], schemas, cancelled)
    refs = _field(graph.fields, "sound references")["records"]
    rows = _field(graph.fields, "animations")["records"]
    by_name = {}
    for row in rows:
        name = bytes.fromhex(_field(row, "name")["text_bytes_hex"]).decode("ascii", errors="replace")
        by_name.setdefault(name, []).append(row)
    clips, missing = [], []
    for entry in spec:
        clip_id, name = entry[0], entry[1]
        entry_repeat = entry[2] if len(entry) > 2 else repeat
        matches = by_name.get(name, ())
        reason = "No unique original animation matching " + name
        if len(matches) == 1:
            row = matches[0]
            ref = _field(row, "sound")["values"][0]
            frame = _field(row, "sound frame index")["values"][0]
            reason = "Animation has no sound reference"
            if ref >= len(refs):
                raise inputs.InputError("Weapon animation sound reference exceeds its graph")
            if ref >= 0:
                bound = _dependency(refs[ref], "sound", "snd!")
                if frame != 0:
                    reason = "Original animation cue needs deferred event timing"
                else:
                    try:
                        clip = cook_sound(document, bound["datum"], schemas, clip_id, entry_repeat, external, cancelled)
                    except audio_codec.AudioUnsupported as error:
                        reason = str(error)
                    else:
                        clip.binding.update({"weapon_path": weapon.path, "weapon_datum": weapon.datum,
                                             "weapon_source_records_sha256": weapon.source_records_sha256,
                                             "animation_graph_path": graph.path, "animation_graph_datum": graph.datum,
                                             "animation_graph_sha256": graph.source_records_sha256,
                                             "animation": name, "animation_sound_frame": frame,
                                             "animation_sound_reference": ref})
                        clips.append(clip)
                        continue
        missing.append({"clip_id": clip_id, "source": weapon.path, "reason": reason})
    return clips, missing


def _weapon_clips(documents, schemas, external, cancelled):
    clips, missing = [], []
    for index, (alias, path) in enumerate(sandbox.WEAPONS):
        clip_id = 16 + index
        if alias not in documents:
            missing.append({"clip_id": clip_id, "source": path, "reason": "Source map not selected"})
            continue
        document = documents[alias]
        weapon = _read(document, schemas, "weap", path, cancelled)
        reload_full_anim = "first-person exit-full" if index == 6 else "first-person reload-full"
        spec = [
            (32 + index, reload_full_anim, 8),
            (48 + index, "first-person reload-empty", 8),
            (64 + index, "first-person melee", 8),
        ]
        if index == 6:
            # Shotgun pump-action rack (crisp repeat=2) plus ready and reload phase cues.
            spec.extend((
                (88, "first-person fire-1", 2),
                (89, "first-person ready", 8),
                (90, "first-person enter", 8),
                (91, "first-person exit-empty", 8),
            ))
        animation_clips, animation_missing = _animation_clips(document, schemas, weapon, spec, external, cancelled,
                                                              repeat=8)
        clips.extend(animation_clips)
        missing.extend(animation_missing)
        triggers = _field(weapon.fields, "triggers")["records"]
        if not triggers:
            missing.append({"clip_id": clip_id, "source": path, "reason": "No source trigger"})
            continue
        matches = _fire_dependencies(document, schemas, triggers[0], cancelled)
        if not matches and index == 9:
            # Flamethrower binds its continuous flame jet and ignition via attachment lsnds.
            lsnds = _attachment_lsnds(weapon)
            if not lsnds:
                missing.append({"clip_id": clip_id, "source": path, "reason": "No fire lsnd attachment"})
                continue
            fire_snd, fire_lsnd = _lsnd_sound(document, schemas, lsnds[0], "loop", cancelled)
            clip = cook_sound(document, fire_snd["datum"], schemas, clip_id, 8, external, cancelled)
            clip.binding.update({"weapon_path": path, "weapon_datum": weapon.datum,
                                 "weapon_source_records_sha256": weapon.source_records_sha256,
                                 "loop_track_path": fire_lsnd.path, "loop_track_datum": fire_lsnd.datum,
                                 "loop_track_sha256": fire_lsnd.source_records_sha256, "loop_role": "loop"})
            clips.append(clip)
            if len(lsnds) > 1:
                ign_snd, ign_lsnd = _lsnd_sound(document, schemas, lsnds[1], "loop", cancelled)
                ign = cook_sound(document, ign_snd["datum"], schemas, 110, 8, external, cancelled)
                ign.binding.update({"weapon_path": path, "weapon_datum": weapon.datum,
                                    "loop_track_path": ign_lsnd.path, "loop_track_datum": ign_lsnd.datum,
                                    "loop_track_sha256": ign_lsnd.source_records_sha256, "loop_role": "loop"})
                clips.append(ign)
            continue
        if not matches:
            missing.append({"clip_id": clip_id, "source": path, "reason": "No fire cue in the primary trigger effect"})
            continue
        sound, effect = matches[0]
        # Plasma Pistol shares the plasma rifle fire sound tag; select permutation 1 for a distinct tap waveform.
        fire_perm = 1 if index == 7 else 0
        try:
            clip = cook_sound(document, sound["datum"], schemas, clip_id, 2, external, cancelled,
                              permutation=fire_perm)
        except audio_codec.AudioUnsupported as error:
            missing.append({"clip_id": clip_id, "source": sound["path"], "reason": str(error)})
            continue
        clip.binding.update({"weapon_path": path, "weapon_datum": weapon.datum,
                             "weapon_source_records_sha256": weapon.source_records_sha256,
                             "effect_path": effect.path if effect else None,
                             "effect_source_records_sha256": effect.source_records_sha256 if effect else None,
                             "verified_fire_alternatives": [dep["path"] for dep, _ in matches[1:]]})
        clips.append(clip)
    return clips, missing


def _mounted_clips(documents, schemas, external, cancelled):
    from . import gameplay_vehicles
    from .gameplay import _fields

    clips, missing = [], []
    # Distinct owned permutations for vehicle mounts sharing multi-permutation tags.
    mount_permutation = {1: 2, 2: 2, 3: 3}
    mount_repeat = {2: 4, 7: 4}
    primary = [(identity, 0, 96 + identity) for identity in range(len(sandbox.VEHICLES))]
    secondary = [(identity, 1, 104 + index) for index, identity in enumerate(gameplay_vehicles.SECONDARY_VEHICLES)]
    for identity, trigger_index, clip_id in (*primary, *secondary):
        alias, path = sandbox.VEHICLES[identity]
        if alias not in documents:
            missing.append({"clip_id": clip_id, "source": path, "reason": "Source map not selected"})
            continue
        document = documents[alias]
        vehicle = _read(document, schemas, "vehi", path, cancelled)
        _, binding = gameplay_vehicles._gun(document, _fields(vehicle.fields), schemas, cancelled,
                                             trigger_index=trigger_index)
        if binding is None:
            missing.append({"clip_id": clip_id, "source": path, "reason": "No supported original mounted trigger"})
            continue
        weapon = _read(document, schemas, "weap", binding["weapon"]["path"], cancelled)
        trigger = _field(weapon.fields, "triggers")["records"][trigger_index]
        effects = _field(trigger, "firing effects")["records"]
        matches = (_effect_sounds(document, schemas, _field(effects[0], "firing effect")["dependency"],
                                  cancelled, immediate=True) if effects else [])
        if not matches:
            missing.append({"clip_id": clip_id, "source": weapon.path, "reason": "No immediate mounted fire cue"})
            continue
        repeat = mount_repeat.get(identity, 2) if trigger_index == 0 else 2
        perm = mount_permutation.get(identity, 0) if trigger_index == 0 else 0
        try:
            sources = [cook_sound(document, dep["datum"], schemas, clip_id, repeat, external, cancelled,
                                  permutation=perm)
                       for dep, _ in matches]
        except audio_codec.AudioUnsupported as error:
            missing.append({"clip_id": clip_id, "source": weapon.path, "reason": str(error)})
            continue
        # Scorpion 90mm cannon mixes its firing blast (perm 2) with its tank shell flyby crack
        # so the cannon has a distinct owned waveform never identical to frag grenade or AR.
        if identity == 2 and trigger_index == 0:
            shell = tagrecords.read_tag(document, _dependency(trigger, "projectile", "proj")["datum"],
                                        schemas, cancelled)
            flyby_dep = _dependency(shell.fields, "flyby sound", "snd!")
            flyby = cook_sound(document, flyby_dep["datum"], schemas, 108, 4, external, cancelled)
            flyby.binding.update({"vehicle_id": identity, "vehicle_path": vehicle.path,
                                  "projectile_path": shell.path,
                                  "projectile_source_records_sha256": shell.source_records_sha256})
            clips.append(flyby)
            sources.append(flyby)
            susp_dep = _dependency(vehicle.fields, "suspension sound", "snd!")
            susp = cook_sound(document, susp_dep["datum"], schemas, 109, 4, external, cancelled)
            susp.binding.update({"vehicle_id": identity, "vehicle_path": vehicle.path,
                                 "vehicle_source_records_sha256": vehicle.source_records_sha256})
            clips.append(susp)
        if len(sources) == 1:
            clip = sources[0]
            receipt = dict(clip.binding)
            samples = clip.samples
        else:
            mixed = _mix_pcm8(sources, clip_id, repeat, alias)
            samples = mixed.samples
            receipt = dict(mixed.binding)
        receipt.update({"vehicle_id": identity, "vehicle_path": vehicle.path,
                        "vehicle_source_records_sha256": vehicle.source_records_sha256,
                        "weapon_path": weapon.path, "weapon_source_records_sha256": weapon.source_records_sha256,
                        "source_trigger": trigger_index, "effect_bindings": [
                            {"sound": dep["path"], "effect": effect.path if effect else None,
                             "effect_source_records_sha256": effect.source_records_sha256 if effect else None}
                            for dep, effect in matches]})
        clips.append(AudioClip(clip_id, repeat, samples, receipt))

    # Vehicle continuous engine/turret loops (161 + vehicle_id) for Voice 1.
    for identity, (alias, path) in enumerate(sandbox.VEHICLES):
        engine_clip_id = 161 + identity
        if alias not in documents:
            missing.append({"clip_id": engine_clip_id, "source": path, "reason": "Source map not selected"})
            continue
        document = documents[alias]
        vehicle = _read(document, schemas, "vehi", path, cancelled)
        lsnds = _attachment_lsnds(vehicle)
        if not lsnds:
            missing.append({"clip_id": engine_clip_id, "source": path, "reason": "No engine lsnd attachment"})
            continue
        eng_snd, eng_lsnd = _lsnd_sound(document, schemas, lsnds[0], "loop", cancelled)
        try:
            eng = cook_sound(document, eng_snd["datum"], schemas, engine_clip_id, 8, external, cancelled)
        except audio_codec.AudioUnsupported as error:
            missing.append({"clip_id": engine_clip_id, "source": eng_snd["path"], "reason": str(error)})
            continue
        eng.binding.update({"vehicle_id": identity, "vehicle_path": vehicle.path,
                            "vehicle_source_records_sha256": vehicle.source_records_sha256,
                            "loop_track_path": eng_lsnd.path, "loop_track_datum": eng_lsnd.datum,
                            "loop_track_sha256": eng_lsnd.source_records_sha256, "loop_role": "loop"})
        clips.append(eng)

    detonations = [(106, *sandbox.VEHICLES[3], 1, True), (107, *sandbox.WEAPONS[8], 0, False)]
    for clip_id, alias, path, trigger_index, mounted in detonations:
        if alias not in documents:
            missing.append({"clip_id": clip_id, "source": path, "reason": "Source map not selected"})
            continue
        document = documents[alias]
        if mounted:
            vehicle = _read(document, schemas, "vehi", path, cancelled)
            _, binding = gameplay_vehicles._gun(document, _fields(vehicle.fields), schemas, cancelled,
                                                 trigger_index=trigger_index)
            path = binding["weapon"]["path"]
        weapon = _read(document, schemas, "weap", path, cancelled)
        trigger = _field(weapon.fields, "triggers")["records"][trigger_index]
        projectile = tagrecords.read_tag(document, _dependency(trigger, "projectile", "proj")["datum"],
                                         schemas, cancelled)
        matches = _effect_sounds(document, schemas, _field(projectile.fields, "effect")["dependency"],
                                 cancelled, immediate=True)
        if len(matches) != 1:
            raise inputs.InputError("Detonation must bind one original immediate sound: " + projectile.path)
        sound, effect = matches[0]
        try:
            clip = cook_sound(document, sound["datum"], schemas, clip_id, 4, external, cancelled)
        except audio_codec.AudioUnsupported as error:
            missing.append({"clip_id": clip_id, "source": sound["path"], "reason": str(error)})
            continue
        clip.binding.update({"weapon_path": weapon.path, "source_trigger": trigger_index,
                             "projectile_path": projectile.path, "effect_path": effect.path,
                             "effect_source_records_sha256": effect.source_records_sha256})
        clips.append(clip)
    return clips, missing


def _combat_cues(documents, schemas, external, cancelled):
    if not {sandbox.WEAPONS[i][0] for i in (5, 7, 9)} <= documents.keys():
        return []
    source = documents[sandbox.WEAPONS[7][0]]
    pistol = _read(source, schemas, "weap", sandbox.WEAPONS[7][1], cancelled)
    triggers = _field(pistol.fields, "triggers")["records"]
    if len(triggers) != 2:
        raise inputs.InputError("Plasma Pistol requires its original charged trigger")

    def cue(clip_id, matches, *, doc=source, repeat=2, permutation=0):
        if len(matches) != 1:
            raise inputs.InputError("Combat effect must have one original immediate sound")
        sound, effect = matches[0]
        clip = cook_sound(doc, sound["datum"], schemas, clip_id, repeat, external, cancelled,
                          permutation=permutation)
        if effect:
            clip.binding.update(effect_path=effect.path, effect_source_records_sha256=effect.source_records_sha256)
        return clip

    result = []
    charged = cue(80, _fire_dependencies(source, schemas, triggers[1], cancelled, immediate=True), repeat=2)
    charged.binding.update(weapon_path=pistol.path, weapon_source_records_sha256=pistol.source_records_sha256,
                           source_trigger=1)
    result.append(charged)

    globals_ = _read(source, schemas, "matg", r"globals\globals", cancelled)
    throw, blast = [], []
    for index, row in enumerate(_field(globals_.fields, "grenades")["records"]):
        projectile = tagrecords.read_tag(source, _dependency(row, "projectile", "proj")["datum"], schemas, cancelled)
        throw.append(cue(81, _effect_sounds(source, schemas, _field(row, "throwing effect")["dependency"],
                                            cancelled, immediate=True), repeat=2))
        blast.append(cue(82 + index, _effect_sounds(source, schemas, _field(projectile.fields, "effect")["dependency"],
                                                    cancelled, immediate=True), repeat=4))
        blast[-1].binding.update(projectile_path=projectile.path,
                                 projectile_source_records_sha256=projectile.source_records_sha256)
    if len(throw) != 2 or throw[0].binding["datum"] != throw[1].binding["datum"]:
        raise inputs.InputError("Grenade types must both bind to their shared source throw cue")
    throw[0].binding["shared_throw_effects"] = [dict(clip.binding) for clip in throw]
    result.append(throw[0])
    result.extend(blast)

    overheating = []
    for index in (5, 9):
        alias, path = sandbox.WEAPONS[index]
        document = documents[alias]
        weapon = _read(document, schemas, "weap", path, cancelled)
        clips, _ = _animation_clips(document, schemas, weapon, ((84, "first-person overheating"),),
                                    external, cancelled, repeat=4)
        overheating.extend(clips)
    if (len(overheating) != 2 or overheating[0].samples != overheating[1].samples or
            overheating[0].binding["permutations"] != overheating[1].binding["permutations"]):
        raise inputs.InputError("Plasma Rifle and Flamethrower must both bind to the original shared overheat cue")
    overheating[0].binding["shared_weapon_animations"] = [dict(clip.binding) for clip in overheating]
    result.append(overheating[0])

    # Rocket Launcher detonation (permutation 1 of rocket explosion -> distinct from Frag perm 0).
    rocket_weap = _read(source, schemas, "weap", sandbox.WEAPONS[3][1], cancelled)
    rocket_trig = _field(rocket_weap.fields, "triggers")["records"][0]
    rocket_proj = tagrecords.read_tag(source, _dependency(rocket_trig, "projectile", "proj")["datum"],
                                      schemas, cancelled)
    rocket_blast = cue(85, _effect_sounds(source, schemas, _field(rocket_proj.fields, "effect")["dependency"],
                                          cancelled, immediate=True), repeat=4, permutation=1)
    rocket_blast.binding.update(weapon_path=rocket_weap.path, projectile_path=rocket_proj.path,
                                projectile_source_records_sha256=rocket_proj.source_records_sha256)
    result.append(rocket_blast)

    # Needler single needle detonation (86) and supercombine explosion (87).
    needler_weap = _read(source, schemas, "weap", sandbox.WEAPONS[4][1], cancelled)
    needler_trig = _field(needler_weap.fields, "triggers")["records"][0]
    needler_proj = tagrecords.read_tag(source, _dependency(needler_trig, "projectile", "proj")["datum"],
                                       schemas, cancelled)
    needle_det = cue(86, _effect_sounds(source, schemas, _field(needler_proj.fields, "effect")["dependency"],
                                        cancelled, immediate=True), repeat=4)
    needle_det.binding.update(weapon_path=needler_weap.path, projectile_path=needler_proj.path)
    needle_super = cue(87, _effect_sounds(source, schemas, _field(needler_proj.fields, "super detonation")["dependency"],
                                          cancelled, immediate=True), repeat=4)
    needle_super.binding.update(weapon_path=needler_weap.path, projectile_path=needler_proj.path)
    result.extend((needle_det, needle_super))

    # Plasma Pistol charge start (92), charge loop (93), and overheat (94).
    pp_lsnds = _attachment_lsnds(pistol)
    if pp_lsnds:
        for cid, role in ((92, "start"), (93, "loop")):
            snd, lsnd = _lsnd_sound(source, schemas, pp_lsnds[0], role, cancelled)
            clip = cook_sound(source, snd["datum"], schemas, cid, 4, external, cancelled)
            clip.binding.update(weapon_path=pistol.path, loop_track_path=lsnd.path,
                                loop_track_sha256=lsnd.source_records_sha256, loop_role=role)
            result.append(clip)
    pp_oh, _ = _animation_clips(source, schemas, pistol, ((94, "first-person o-h-s-enter"),),
                                external, cancelled, repeat=4)
    result.extend(pp_oh)

    # Fuel Rod Gun (plasma_cannon) overheat (95) via trigger empty effect (Xbox ADPCM).
    fr_alias, fr_path = sandbox.WEAPONS[8]
    if fr_alias in documents:
        fr_doc = documents[fr_alias]
        fr_weap = _read(fr_doc, schemas, "weap", fr_path, cancelled)
        fr_trig = _field(fr_weap.fields, "triggers")["records"][0]
        fr_fxs = _field(fr_trig, "firing effects")["records"]
        if fr_fxs:
            empty_dep = _field(fr_fxs[0], "empty effect")["dependency"]
            if empty_dep["group"] == "snd!" and empty_dep["datum"] != 0xFFFFFFFF:
                fr_oh = cook_sound(fr_doc, empty_dep["datum"], schemas, 95, 4, external, cancelled)
                fr_oh.binding.update(weapon_path=fr_weap.path,
                                     weapon_source_records_sha256=fr_weap.source_records_sha256)
                result.append(fr_oh)

    # Shield HUD cues (170..173) from ui\hud\cyborg_mp.
    unit_hud = _read(source, schemas, "unhi", r"ui\hud\cyborg_mp", cancelled)
    hud_sounds = _field(unit_hud.fields, "sounds")["records"]
    shield_map = ((0, 170, 2, "snd!"), (2, 171, 4, "lsnd"), (3, 172, 4, "lsnd"), (1, 173, 8, "lsnd"))
    for slot_idx, cid, rep, expected_group in shield_map:
        if slot_idx >= len(hud_sounds):
            continue
        dep = _field(hud_sounds[slot_idx], "sound")["dependency"]
        if dep["group"] != expected_group or dep["datum"] == 0xFFFFFFFF:
            continue
        if expected_group == "lsnd":
            snd, lsnd = _lsnd_sound(source, schemas, dep, "loop", cancelled)
            clip = cook_sound(source, snd["datum"], schemas, cid, rep, external, cancelled)
            clip.binding.update(unit_hud_path=unit_hud.path, loop_track_path=lsnd.path,
                                loop_track_sha256=lsnd.source_records_sha256, loop_role="loop")
        else:
            clip = cook_sound(source, dep["datum"], schemas, cid, rep, external, cancelled)
            clip.binding.update(unit_hud_path=unit_hud.path)
        result.append(clip)

    # Powerup pickup cues (174 overshield, 175 active camo, 176 health pack).
    for cid, eqip_path in ((174, r"powerups\over shield"),
                           (175, r"powerups\active camouflage"),
                           (176, r"powerups\health pack")):
        eqip = _read(source, schemas, "eqip", eqip_path, cancelled)
        snd = _dependency(eqip.fields, "pickup sound", "snd!")
        clip = cook_sound(source, snd["datum"], schemas, cid, 4, external, cancelled)
        clip.binding.update(equipment_path=eqip.path, equipment_source_records_sha256=eqip.source_records_sha256)
        result.append(clip)

    # Flesh hit (177), blood splatter (178), and external shield impact (179).
    for cid, effe_path in ((177, r"weapons\pistol\effects\impact h skin"),
                           (178, r"effects\blood collision human")):
        effe_tag = _tag(source, "effe", effe_path)
        matches = _effect_sounds(source, schemas, {"group": "effe", "datum": effe_tag.datum, "path": effe_path},
                                 cancelled, immediate=True)
        if matches:
            result.append(cue(cid, [matches[0]], repeat=2))
    materials = _field(globals_.fields, "materials")["records"]
    if len(materials) > 10:
        sh_dep = _field(materials[10], "melee hit sound")["dependency"]
        if sh_dep["group"] == "snd!" and sh_dep["datum"] != 0xFFFFFFFF:
            sh_ext = cook_sound(source, sh_dep["datum"], schemas, 179, 4, external, cancelled)
            sh_ext.binding.update(globals_path=globals_.path, material_index=10)
            result.append(sh_ext)
    return result


def _multiplayer_clips(document, schemas, cancelled):
    globals_ = _read(document, schemas, 'matg', r'globals\globals', cancelled)
    info, = _field(globals_.fields, 'multiplayer information')['records']
    slots = _field(info, 'sounds')['records']
    names = schemas.definitions['MultiplayerInformationSound']['options']
    if len(slots) > len(names):
        raise inputs.InputError('Source multiplayer audio exceeds the known sound slots')
    clips, missing = [], []
    for index, name in enumerate(names):
        clip_id = 112 + index
        dep = _field(slots[index], 'sound')['dependency'] if index < len(slots) else None
        if not dep or dep['datum'] == 0xFFFFFFFF:
            missing.append({'clip_id': clip_id, 'source': name, 'reason': 'Original sound slot is empty'})
            continue
        clip = cook_sound(document, dep['datum'], schemas, clip_id, 4, cancelled=cancelled)
        clip.binding.update(multiplayer_slot=index, multiplayer_cue=name)
        clips.append(clip)
    unit = tagrecords.read_tag(document, _dependency(info, 'unit', 'bipd')['datum'], schemas, cancelled)
    variants = _field(unit.fields, 'dialogue variants')['records']
    if len(variants) != 1:
        raise inputs.InputError('Multiplayer biped requires one original dialogue variant')
    dialogue = tagrecords.read_tag(document, _dependency(variants[0], 'dialogue', 'udlg')['datum'],
                                   schemas, cancelled)
    # Extract all 5 distinct owned Master Chief death grunts (quiet perms 0..1, violent perms 0..2).
    death_specs = (
        (156, 'death quiet', 0),
        (157, 'death violent', 0),
        (158, 'death quiet', 1),
        (159, 'death violent', 1),
        (160, 'death violent', 2),
    )
    for clip_id, name, perm in death_specs:
        sound = _dependency(dialogue.fields, name, 'snd!')
        clip = cook_sound(document, sound['datum'], schemas, clip_id, 4, cancelled=cancelled, permutation=perm)
        clip.binding.update(dialogue_path=dialogue.path, dialogue_cue=name)
        clips.append(clip)
    return clips, missing


def _live_multiplayer_clips(multiplayer):
    """Select all live match, KOTH, and death cues within the fixed cartridge budget."""
    live_sfx_ids = {139, 141, 142, 143, 156, 157, 158, 159, 160}
    live_announcer_ids = {113, 120, 121, 122, 123, 124, 125, 126, 127, 128, 129, 130,
                          131, 133, 134, 144, 145, 147, 148, 151, 152, 153}
    live = [clip for clip in multiplayer if clip.clip_id in live_sfx_ids]
    for clip in multiplayer:
        if clip.clip_id not in live_announcer_ids:
            continue
        # Keep match and KOTH announcer cues resident alongside the largest map's world packets.
        pcm = array('b', clip.samples)
        samples = bytes((sum(pcm[i:i + 2]) // len(pcm[i:i + 2])) & 255 for i in range(0, len(pcm), 2))
        live.append(AudioClip(clip.clip_id, 8, samples, {**clip.binding,
                              'target_pwm_periods_per_sample': 8, 'target_bytes': len(samples),
                              'target_sha256': _digest(samples)}))
    return live


def cook_map_previews(documents, schemas, external, cancelled):
    """Read each edition's map menu bitmap and bind its frames by the source labels."""
    from PIL import Image

    path = MULTIPLAYER_ROOT + r"\mp_map_select\mp_map_"
    packets = {}
    for edition, position in (("xbox", "center"), ("pc", "right")):
        document = documents[edition + "/ui.map"]
        widget = _read(document, schemas, "DeLa", path + position + "_pic", cancelled)
        bitmap = _dependency(widget.fields, "background bitmap", "bitm")
        bounds = bytes.fromhex(_field(widget.fields, "bounds")["source_bytes_hex"])
        top, left, bottom, right = struct.unpack("<4h", bounds)
        width, height = right - left, bottom - top
        labels = _read(document, schemas, "ustr", MAIN_ROOT + r"\mp_map_list", cancelled)
        frames = bitmaps.records(document, bitmap["datum"], schemas, cancelled)
        indices = {}
        for index, (field,) in enumerate(_field(labels.fields, "strings")["records"]):
            size, _, _, address, _ = struct.unpack("<5I", bytes.fromhex(field["source_bytes_hex"]))
            if not 2 <= size <= 256 or size % 2:
                raise inputs.InputError("Invalid source map menu label size")
            name = document.read_tag(address, size).decode("utf-16-le").rstrip("\0")
            indices.setdefault(name.replace("-", ""), []).append(index)
        for key, name, origin in inputs.MAPS:
            if origin != edition:
                continue
            matches = indices.get(name.replace("-", ""), ())
            if len(matches) != 1 or matches[0] >= len(frames):
                raise inputs.InputError("Missing or ambiguous source map preview: " + name)
            index = matches[0]
            frame = frames[index]
            if not (0 < width <= frame.width and 0 < height <= frame.height):
                raise inputs.InputError("Source map preview widget exceeds the bitmap bounds")
            plane = bitmaps.decode_plane(document, frame, external=external, cancelled=cancelled)
            image = Image.frombytes("RGBA", (frame.width, frame.height), plane["rgba"])
            size = (map_previews.WIDTH, map_previews.HEIGHT)
            image = image.crop((0, 0, width, height)).convert("RGB").resize(size, Image.Resampling.LANCZOS)
            indexed = image.quantize(colors=16, method=Image.Quantize.MEDIANCUT)
            colors = indexed.getpalette()
            palette = [sum(((channel * 31 + 127) // 255) << (5 * j)
                           for j, channel in enumerate(colors[i:i + 3]))
                       for i in range(0, 48, 3)]
            pixels = indexed.tobytes()
            packet = map_previews.PREVIEW_HEADER.pack(b"MPV1", *palette) + bytes(
                (pixels[i] << 4) | pixels[i + 1] for i in range(0, len(pixels), 2))
            packets[key] = (packet, {
                "file": key + ".mpv", "bytes": len(packet), "sha256": _digest(packet),
                "source_alias": document.observation.file.alias, "bitmap_path": bitmap["path"],
                "bitmap_datum": bitmap["datum"], "bitmap_index": index, "label_path": labels.path,
                "source_label_index": index, "source_bytes_sha256": plane["source_sha256"],
                "source_rgba_sha256": plane["rgba_sha256"], "source_rectangle": [0, 0, width, height],
                "widget_sha256": widget.source_records_sha256, "target_size": list(size),
            })
    return packets


def _cook_audio(document, documents, schemas, external, repeat, cancelled, badge=False):
    clips = []
    for clip_id, name in enumerate(("cursor", "forward", "back")):
        tag = _tag(document, "snd!", "sound\\sfx\\ui\\" + name)
        clips.append(cook_sound(document, tag.datum, schemas, clip_id, 2, cancelled=cancelled))
    music = _read(document, schemas, "lsnd", r"sound\music\title1\title1", cancelled)
    tracks = _field(music.fields, "tracks")["records"]
    if len(tracks) != 1:
        raise inputs.InputError("Title music must supply one original start/loop track")
    for clip_id, name in ((4, "start"), (5, "loop")):
        sound = _dependency(tracks[0], name, "snd!")
        clip = cook_sound(document, sound["datum"], schemas, clip_id, repeat, cancelled=cancelled)
        clip.binding.update({"loop_track_path": music.path, "loop_track_datum": music.datum,
                             "loop_track_sha256": music.source_records_sha256, "loop_role": name})
        clips.append(clip)
    weapon_clips, missing = _weapon_clips(documents, schemas, external, cancelled)
    missing.append({"clip_id": 3, "source": "Menu denial", "reason": "No verified original denial cue for this adapted action"})
    clips.extend(weapon_clips)
    clips.extend(_combat_cues(documents, schemas, external, cancelled))
    mounted_clips, mounted_missing = _mounted_clips(documents, schemas, external, cancelled)
    clips.extend(mounted_clips)
    missing.extend(mounted_missing)
    if badge:
        source = documents['xbox/beavercreek.map']
        effect = _read(source, schemas, 'effe', r'weapons\frag grenade\effects\explosion', cancelled)
        tag = _tag(source, 'snd!', r'sound\sfx\weapons\frag grenade\expl')
        links = [_field(part, 'type')['dependency']['datum'] for event in _field(effect.fields, 'events')['records']
                 for part in _field(event, 'parts')['records']]
        if tag.datum not in links:
            raise inputs.InputError('Title badge impact cue must be linked to the original frag explosion')
        clip = cook_sound(source, tag.datum, schemas, 6, 4, external, cancelled)
        samples = clip.samples[:1800]
        tail = min(64, len(samples))
        samples = samples[:-tail] + bytes((((v ^ 128) - 128) * (tail - i - 1) // tail) & 255
                                           for i, v in enumerate(samples[-tail:]))
        clips.append(AudioClip(6, 4, samples, {**clip.binding, 'effect_path': effect.path,
                                              'target_bytes': len(samples), 'target_sha256': _digest(samples),
                                              'adaptation': 'First impact transient with a short tail fade'}))
    return clips, {
        "clips": [clip.binding for clip in clips], "missing_bindings": sorted(missing, key=lambda item: item["clip_id"]),
        "conversion": "First original pitch/permutation chain, uniform channel mix, box resampling, signed PCM8. PWM output is 22050 Hz with sample hold for each clip's rate.",
    }


def build_ui(context, cancellation, output, *, music_repeat=4):
    """Cook UI/audio in a caller-owned fresh staging directory from the validated source manifest."""
    if music_repeat not in (2, 4):
        raise inputs.InputError("Menu music profile must use two or four PWM periods per sample")
    cancelled = cancellation.is_cancelled
    inputs._check_cancel(cancelled)
    observations = context.state.get("observations", ())
    manifest = context.state.get("input_manifest", {})
    expected = {item["alias"]: item["sha256"] for item in manifest.get("files", ())}
    required = {UI_ALIAS, "pc/ui.map", *(alias for alias, _ in sandbox.WEAPONS + sandbox.VEHICLES)}
    documents = {obs.file.alias: cache.read_cache(obs, expected[obs.file.alias], cancelled)
                 for obs in observations if obs.file.alias in required and obs.file.alias in expected}
    if UI_ALIAS not in documents:
        raise inputs.InputError("Run owned input hashing before cooking the source UI")
    schemas = LayoutCatalog()
    document = documents[UI_ALIAS]
    sound_resource = next((obs for obs in observations if obs.file.resource_type == 2), None)
    bitmap_resource = next((obs for obs in observations if obs.file.resource_type == 1), None)
    badge = title_badge.bake(context.plan.title_badge)
    with ExitStack() as stack:
        audio_bank = stack.enter_context(bitmaps.ResourceSession(sound_resource, expected[sound_resource.file.alias],
                                                                 resource_type=2)) if sound_resource else None
        bitmap_bank = stack.enter_context(bitmaps.ResourceSession(bitmap_resource, expected[bitmap_resource.file.alias])) if bitmap_resource else None
        gui, gui_receipt = cook_ui(document, schemas, cancelled, documents=documents, bitmap_resource=bitmap_bank)
        clips, audio_receipt = _cook_audio(document, documents, schemas, audio_bank, music_repeat, cancelled, bool(badge))
        multiplayer, absent = _multiplayer_clips(documents['xbox/beavercreek.map'], schemas, cancelled)
        ring, ring_receipt = menu_ring.bake(document, schemas, bitmap_bank, cancelled)
        previews = cook_map_previews(documents, schemas, bitmap_bank, cancelled)
    preview_catalog = map_previews.pack({key: packet for key, (packet, _) in previews.items()})
    multiplayer_audio = pack_audio(multiplayer)
    # Keep the complete bank in installer output and link all live combat/match/KOTH cues.
    live = _live_multiplayer_clips(multiplayer)
    audio = pack_audio([*clips, *live])
    audio_receipt['clips'].extend(clip.binding for clip in live)
    output = Path(output)
    inputs._reject_reparse(output)
    _, _, selected = inputs._paths(context.plan)
    if not output.resolve().is_relative_to(selected.resolve()):
        raise inputs.InputError("UI output escapes the validated installer staging root")
    receipt = {
        "schema": 1, "source_manifest_digest": context.state["source_manifest_digest"],
        "source_cache_sha256": {alias: expected[alias] for alias in sorted(documents)},
        "sound_resource_sha256": expected[sound_resource.file.alias] if sound_resource else None,
        "bitmap_resource_sha256": expected[bitmap_resource.file.alias] if bitmap_resource else None,
        "layout_lock_sha256": LOCK_SHA256, "bitmap_codec": bitmaps.codec_identity(),
        "ui": {"file": "ui.gui1", "bytes": len(gui), "sha256": _digest(gui), **gui_receipt},
        "audio": {"file": "audio.gua1", "bytes": len(audio), "sha256": _digest(audio), **audio_receipt},
        "multiplayer_audio": {"file": "multiplayer-audio.gua1", "bytes": len(multiplayer_audio),
                              "sha256": _digest(multiplayer_audio),
                              "clips": [clip.binding for clip in multiplayer], "missing_bindings": absent},
        "menu_ring": {"file": "menu-ring.mrg1", "bytes": len(ring), **ring_receipt},
        "map_previews": {key: row for key, (_, row) in previews.items()},
        "map_preview_catalog": {"file": map_previews.CATALOG_FILE, "bytes": len(preview_catalog),
                                "sha256": _digest(preview_catalog)},
    }
    if badge:
        receipt['title_badge'] = badge[1]
    inputs._check_cancel(cancelled)
    if output.exists():
        raise inputs.InputError("UI staging destination already exists")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="ui-cook-", dir=output.parent) as scratch:
        staging = Path(scratch) / "publish"
        staging.mkdir()
        if badge:
            (staging / 'title-badge.tbd').write_bytes(badge[0])
        (staging / "map-previews").mkdir()
        for packet, row in previews.values():
            (staging / "map-previews" / row["file"]).write_bytes(packet)
        for filename, data in (("ui.gui1", gui), ("audio.gua1", audio),
                               (map_previews.CATALOG_FILE, preview_catalog),
                               ("multiplayer-audio.gua1", multiplayer_audio), ("menu-ring.mrg1", ring),
                               ("ui-audio-receipt.json", (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode("utf-8"))):
            with (staging / filename).open("xb") as stream:
                stream.write(data)
        inputs._check_cancel(cancelled)
        staging.rename(output)
    return receipt
