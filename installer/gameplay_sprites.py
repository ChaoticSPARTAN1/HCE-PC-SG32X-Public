"""Render and pack source model bind-pose sprites for the gameplay prototype."""

from collections import Counter
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import struct

from . import bitmaps, cache, inputs, layouts, materials, models, sandbox, texturebake
from .gameplay import _dependency, _fields, _one, _record, _references, _source
from .objective_modes import BALL_SPRITE_ID, ball_weapon

WEAPON = 0
PLAYER = 1
PICKUP = 2
VEHICLE = 3
PALETTE_SIZE = 64
FLAG_SPRITE_BASE = 13


@dataclass(frozen=True)
class Sprite:
    kind: int
    identity: int
    angle: int
    width: int
    height: int
    rgba: bytes
    dimensions: tuple
    armor: bytes | None = None
    emissive: bytes | None = None


@dataclass(frozen=True)
class SpriteBake:
    packet: bytes
    dimensions: bytes
    sprites: tuple
    receipt: dict


@dataclass(frozen=True)
class FlagCloth:
    shader: int
    positions: tuple
    texture_uv: tuple = ((0, 0), (1, 0), (0, 1), (1, 1))

    def triangles(self):
        return ((0, 1, 2), (2, 1, 3))


def _image_for_shader(document, dependency, schemas, external, cancelled, shared, *, armor_mask=False):
    shader = materials.read_shader(document, dependency["datum"], schemas, cancelled)
    fields = _fields(shader.fields)
    bitmap = fields.get("base map")
    policy = "base map"
    if not bitmap or bitmap["group"] != "bitm":
        bitmap = next(_references(shader.fields, "bitm"), None)
        policy = "first source texture layer; multipass shader is approximated"
    if not bitmap:
        return None, {"shader": _source(shader), "status": "no verified bitmap layer", "group": shader.group}
    key = bitmap["datum"]
    if key not in shared:
        planes = bitmaps.records(document, key, schemas, cancelled)
        if not planes:
            return None, {"shader": _source(shader), "status": "no source plane", "group": shader.group}
        plane = planes[0]
        try:
            shared[key] = bitmaps.decode_plane(document, plane, external=external, cancelled=cancelled)
        except bitmaps.BitmapUnsupported as error:
            return None, {"shader": _source(shader), "status": str(error), "group": shader.group}
    image = shared[key]
    mask_receipt = {}
    mask = fields.get("multipurpose map")
    if armor_mask and shader.group == "soso" and _one(fields, "change color source") and mask and mask["group"] == "bitm":
        rows = bitmaps.records(document, mask["datum"], schemas, cancelled)
        if not rows:
            raise inputs.InputError("Source armor multipurpose texture has no image plane")
        plane = bitmaps.decode_plane(document, rows[0], external=external, cancelled=cancelled)
        image = {**image, "armor_mask": plane}
        mask_receipt = {"armor_mask": {"bitmap": mask, "channel": "blue", "sha256": plane["source_sha256"]}}
    return image, {"shader": _source(shader), "group": shader.group, "policy": policy, **mask_receipt,
                   "bitmap": bitmap, "source_sha256": image["source_sha256"],
                   "rgba_sha256": image["rgba_sha256"], "level": 0}


def _bind_model(document, dependency, schemas, external, cancelled, shared, *, armor_mask=False):
    model = models.decode_model(document, dependency["datum"], schemas, cancelled)
    fields = _fields(model.metadata.fields)
    geometry = []
    permutations = []
    for region in fields["regions"]:
        candidates = _fields(region)["permutations"]
        if not candidates:
            continue
        chosen = _fields(candidates[0])
        selected = _one(chosen, "super high")
        if selected < 0:
            raise inputs.InputError("First source model permutation has no super-high geometry")
        geometry.append(selected)
        permutations.append(selected)
    if not geometry:
        raise inputs.InputError("Source model contains no selected geometry")
    textures = []
    texture_receipts = []
    for row in fields["shaders"]:
        ref = _fields(row)["shader"]
        image, receipt = _image_for_shader(document, ref, schemas, external, cancelled, shared, armor_mask=armor_mask)
        textures.append(image)
        texture_receipts.append(receipt)
    parts = tuple(part for part in model.parts if part.geometry in geometry)
    scale = _one(fields, "base map u scale"), _one(fields, "base map v scale")
    receipt = {"model": _source(model.metadata), "geometry_ids": permutations,
               "vertex_streams": [part.summary() for part in parts], "textures": texture_receipts,
               "pose": "compiled model-space bind positions, first source permutation, super-high LOD",
               "excluded_parts": [part.part for part in parts if part.shader < 0 or not textures[part.shader]]}
    return parts, textures, scale, receipt


def _pose(point, yaw, pitch, roll):
    x, y, z = point
    cy, sy = math.cos(yaw), math.sin(yaw)
    cp, sp = math.cos(pitch), math.sin(pitch)
    cr, sr = math.cos(roll), math.sin(roll)
    horizontal = x * cy + y * sy
    depth = -x * sy + y * cy
    vertical = z * cp + depth * sp
    return horizontal * cr - vertical * sr, horizontal * sr + vertical * cr, depth * cp - z * sp


def _render(bound, kind, identity, angle, width, height, yaw, pitch, roll, cancelled):
    parts, textures, uv_scale, _ = bound
    projected = [tuple(_pose(point, yaw, pitch, roll) for point in part.positions) for part in parts]
    points = [point for rows in projected for point in rows]
    if not points:
        raise inputs.InputError("Source model bind pose is empty")
    low_x = min(p[0] for p in points)
    high_x = max(p[0] for p in points)
    low_y = min(p[1] for p in points)
    high_y = max(p[1] for p in points)
    if high_x <= low_x or high_y <= low_y:
        raise inputs.InputError("Source model projection is degenerate")
    scale = min((width - 2) / (high_x - low_x), (height - 2) / (high_y - low_y))
    center_x = (low_x + high_x) / 2
    center_y = (low_y + high_y) / 2
    image = bytearray(width * height * 4)
    depths = [math.inf] * (width * height)
    armor = bytearray(width * height) if any(tex and "armor_mask" in tex for tex in textures) else None
    for part, positions in zip(parts, projected):
        inputs._check_cancel(cancelled)
        if part.shader < 0 or not textures[part.shader]:
            continue
        tex = textures[part.shader]
        tw, th, rgba = tex["width"], tex["height"], tex["rgba"]
        mask = tex.get("armor_mask")
        position = tuple(((x - center_x) * scale + width / 2, (center_y - y) * scale + height / 2, z)
                         for x, y, z in positions)
        for indices in part.triangles():
            if len(set(indices)) != 3:
                continue
            a, b, c = (position[index] for index in indices)
            uvs = tuple(part.texture_uv[index] for index in indices)
            bax, bay = b[0] - a[0], b[1] - a[1]
            cax, cay = c[0] - a[0], c[1] - a[1]
            area = bax * cay - bay * cax
            if abs(area) < 1e-9:
                continue
            x0 = max(0, math.floor(min(a[0], b[0], c[0])))
            x1 = min(width, math.ceil(max(a[0], b[0], c[0])))
            y0 = max(0, math.floor(min(a[1], b[1], c[1])))
            y1 = min(height, math.ceil(max(a[1], b[1], c[1])))
            for y in range(y0, y1):
                ay = y + 0.5 - a[1]
                for x in range(x0, x1):
                    ax = x + 0.5 - a[0]
                    w1 = (ax * cay - ay * cax) / area
                    w2 = (bax * ay - bay * ax) / area
                    w0 = 1 - w1 - w2
                    if min(w0, w1, w2) < 0:
                        continue
                    depth = a[2] * w0 + b[2] * w1 + c[2] * w2
                    target = y * width + x
                    if depth >= depths[target]:
                        continue
                    u = (uvs[0][0] * w0 + uvs[1][0] * w1 + uvs[2][0] * w2) * uv_scale[0]
                    v = (uvs[0][1] * w0 + uvs[1][1] * w1 + uvs[2][1] * w2) * uv_scale[1]
                    texel = ((math.floor(v * th) % th) * tw + math.floor(u * tw) % tw) * 4
                    if rgba[texel + 3] < 128:
                        continue
                    depths[target] = depth
                    red, green, blue = rgba[texel:texel + 3]
                    image[target * 4:target * 4 + 4] = bytes((red, green, blue, 255))
                    if armor is not None:
                        shade = 0
                        if mask is not None:
                            mw, mh = mask["width"], mask["height"]
                            pixel = ((math.floor(v * mh) % mh) * mw + math.floor(u * mw) % mw) * 4
                            if mask["rgba"][pixel + 2] >= 128:
                                light = (3 * red + 6 * green + blue) // 10
                                shade = 3 if light >= 210 else 2 if light >= 125 else 1
                        armor[target] = shade
    if sum(1 for alpha in image[3::4] if alpha) < 4:
        raise inputs.InputError("Verified source layers produced an empty bind-pose sprite")
    dimensions = tuple(round(value * 65536) for value in (width / scale, height / scale, center_x, center_y))
    if min(dimensions[:2]) <= 0 or max(map(abs, dimensions)) > 1 << 26:
        raise inputs.InputError("Source model dimensions exceed the sprite projection bound")
    return Sprite(kind, identity, angle, width, height, bytes(image), dimensions, bytes(armor) if armor is not None else None)


def _packed_indexes(indexes, bits):
    if bits == 8:
        return indexes
    data = bytearray()
    pending, count = 0, 0
    for index in indexes:
        pending |= index << count
        count += bits
        if count >= 8:
            data.append(pending & 255)
            pending >>= 8
            count -= 8
    if count:
        data.append(pending)
    return data


def _row_spans(pixels, width, height, bits=8):
    offsets = [2 * (height + 1)]
    data = bytearray()
    for y in range(height):
        row = pixels[y * width:(y + 1) * width]
        x = 0
        while x < width:
            if row[x] == 0:
                x += 1
                continue
            end = row.find(b"\0", x)
            if end < 0:
                end = width
            data.extend((x, end - x))
            data.extend(_packed_indexes(row[x:end], bits))
            x = end
        offsets.append(offsets[0] + len(data))
    return struct.pack(">" + str(len(offsets)) + "H", *offsets) + data


def _pack(sprites, *, row_spans=False, armor=False, packed_spans=False, emissive_word=None, palette_sprites=None):
    histogram = Counter()
    for sprite in sprites if palette_sprites is None else palette_sprites:
        for i in range(0, len(sprite.rgba), 4):
            if sprite.rgba[i + 3]:
                histogram[texturebake._word(*sprite.rgba[i:i + 3])] += 1
    palette = texturebake._palette(histogram, (), PALETTE_SIZE)
    channels = [texturebake._channels(word) for word in palette]
    remap = {}
    armor_start = len(palette)

    def palette_index(word):
        if word not in remap:
            rgb = texturebake._channels(word)
            remap[word] = min(range(1, armor_start), key=lambda i: sum((a - b) ** 2 for a, b in zip(rgb, channels[i])))
        return remap[word]

    if armor:
        palette = (*palette, 0, 0, 0)
    if emissive_word is not None:
        palette = (*palette, emissive_word)
    bits = 6 if len(palette) <= 64 else 7
    directory_offset = 24 + 2 * len(palette)
    first_pixel = directory_offset + 12 * len(sprites)
    directory = bytearray()
    pixel_data = bytearray()
    for sprite in sprites:
        indexed = bytearray()
        for i in range(0, len(sprite.rgba), 4):
            if emissive_word is not None and sprite.emissive and sprite.emissive[i // 4]:
                indexed.append(len(palette) - 1)
            elif sprite.rgba[i + 3]:
                shade = sprite.armor[i // 4] if armor and sprite.armor else 0
                indexed.append(armor_start + shade - 1 if shade else
                               palette_index(texturebake._word(*sprite.rgba[i:i + 3])))
            else:
                indexed.append(0)
        encoding, payload = 0, indexed
        if row_spans:
            spans = _row_spans(indexed, sprite.width, sprite.height, bits if packed_spans else 8)
            if len(spans) < len(indexed):
                encoding, payload = (bits - 4 if packed_spans else 1), spans
        directory.extend(struct.pack(">4BHHI", sprite.kind, sprite.identity, sprite.angle, encoding,
                                     sprite.width, sprite.height, first_pixel + len(pixel_data)))
        pixel_data.extend(payload)
    version = 3 if row_spans and packed_spans else 2 if row_spans else 1
    header = struct.pack(">4s2I2H2I", f"GSP{version}".encode("ascii"), version,
                         first_pixel + len(pixel_data), len(sprites),
                         len(palette), directory_offset, first_pixel)
    return header + struct.pack(">" + str(len(palette)) + "H", *palette) + directory + pixel_data


def _pack_dimensions(sprites):
    header = struct.pack(">4s3I", b"GSD1", 1, 16 + 20 * len(sprites), len(sprites))
    rows = (struct.pack(">4B4i", sprite.kind, sprite.identity, sprite.angle, 0, *sprite.dimensions)
            for sprite in sprites)
    return header + b"".join(rows)


def _flag_sprites(document, schemas, external, cancelled, shared):
    globals_ = _record(document, r'globals\globals', 'matg', schemas, cancelled)
    info, = _fields(globals_.fields)['multiplayer information']
    weapon = _dependency(document, _fields(info)['flag'], schemas, cancelled)
    model_ref = _fields(weapon.fields)['model']
    model = _dependency(document, model_ref, schemas, cancelled)
    flag = _record(document, weapon.path, 'flag', schemas, cancelled)
    fields = _fields(flag.fields)
    if _one(fields, 'trailing edge shape') or _one(fields, 'attached edge shape'):
        raise inputs.InputError('Flag sprite requires the original flat-edged cloth')

    def tag_string(row, name):
        return next(field['text_bytes_hex'] for field in row if field['name'] == name)

    model_fields = _fields(model.fields)
    nodes = model_fields['nodes']
    markers = {tag_string(row, 'name'): _fields(row)['instances'] for row in model_fields['markers']}
    attachments = []
    for row in fields['attachment points']:
        instance, = markers[tag_string(row, 'marker name')]
        position = _fields(instance)
        node = _fields(nodes[_one(position, 'node index')])
        if _one(node, 'parent node index') != -1 or node['default rotation'] != (0, 0, 0, 1):
            raise inputs.InputError('Flag cloth requires the original unrotated root attachments')
        attachments.append(tuple(a + b for a, b in zip(position['translation'], node['default translation'])))
    top, bottom = attachments
    width = (_one(fields, 'width') - 1) * _one(fields, 'cell width')
    if width <= 0 or top[2] <= bottom[2]:
        raise inputs.InputError('Invalid source flag cloth size')
    parts, textures, scale, binding = _bind_model(document, model_ref, schemas, external, cancelled, shared)
    cloth = FlagCloth(len(textures), (top, (top[0] + width, top[1], top[2]),
                                      bottom, (bottom[0] + width, bottom[1], bottom[2])))
    sprites, cloth_receipts = [], []
    for team, color in enumerate(('red', 'blue')):
        image, receipt = _image_for_shader(document, fields[color + ' flag shader'], schemas,
                                          external, cancelled, shared)
        if image is None:
            raise inputs.InputError('Missing original team flag texture')
        cloth_receipts.append(receipt)
        sprites.append(_render(((*parts, cloth), [*textures, image], scale, binding), PICKUP,
                               FLAG_SPRITE_BASE + team, 0, 40, 56, 0, 0, 0, cancelled))
    return sprites, {'flag': _source(flag), 'weapon': _source(weapon), **binding,
                     'cloth_attachments': attachments, 'cloth_textures': cloth_receipts,
                     'scope': 'Source model and team cloth baked in a static extended pose'}


def bake_sprites(observations, expected_hashes, schemas=None, cancelled=lambda: False, *, row_spans=False, packed_spans=False, banshee=None, turrets=None):
    """Use only owned caches and their verified bitmap resource file."""
    from .pc_vehicle_bake import BAKES, bake_native

    turret_ids = {identity for identity, *_ in BAKES}
    schemas = schemas or layouts.LayoutCatalog()
    by_alias = {observation.file.alias: observation for observation in observations}
    sprites, receipts, unavailable, palette_sprites = [], [], [], []
    selected = {}
    for identity, (alias, path) in enumerate(sandbox.WEAPONS):
        selected.setdefault(alias, []).append((WEAPON, identity, "weap", path, "first person model"))
        selected[alias].append((PICKUP, identity, "weap", path, "model"))
    base = "xbox/beavercreek.map"
    selected[base].append((PLAYER, 0, "bipd", "characters\\cyborg_mp\\cyborg_mp", "model"))
    selected[base].extend((PICKUP, 10 + i, "eqip", path, "model") for i, path in enumerate((
        "weapons\\frag grenade\\frag grenade", "weapons\\plasma grenade\\plasma grenade")))
    from .gameplay import OVERSHIELD_ID, OVERSHIELD_PATH
    selected[base].append((PICKUP, OVERSHIELD_ID, "eqip", OVERSHIELD_PATH, "model"))
    # The two edition-specific world banks each cook the source skull from its own cache.
    ball_alias = "pc/gephyrophobia.map" if banshee is not None or turrets is not None else base
    selected.setdefault(ball_alias, []).append((PICKUP, BALL_SPRITE_ID, "weap", None, "model"))
    for identity, (alias, path) in enumerate(sandbox.VEHICLES):
        selected.setdefault(alias, []).append((VEHICLE, identity, "vehi", path, "model"))
    with bitmaps.ResourceSession(by_alias["pc/bitmaps.map"], expected_hashes["pc/bitmaps.map"], cancelled) as external:
        for alias, bindings in selected.items():
            document = cache.read_cache(by_alias[alias], expected_hashes[alias], cancelled)
            shared = {}
            for kind, identity, group, path, field in bindings:
                inputs._check_cancel(cancelled)
                try:
                    record = (_record(document, path, group, schemas, cancelled) if path is not None
                              else ball_weapon(document, schemas, cancelled))
                    reference = _fields(record.fields)[field]
                    bound = _bind_model(document, reference, schemas, external, cancelled, shared)
                    if kind == WEAPON:
                        # Presentation camera looks down the model's forward axis from behind and above.
                        views = ((0, 64, 40, math.radians(66), math.radians(-12), 0),)
                    elif kind == PLAYER:
                        views = tuple((angle, 32, 48, angle * math.tau / 8, 0, 0) for angle in range(8))
                    elif kind == VEHICLE:
                        # Three distinct view inclinations of the source bind pose.
                        views = tuple((angle + 8 * group_index, 48, 32, angle * math.tau / 8, pitch, roll)
                                      for group_index, (pitch, roll) in enumerate(((0.15, 0), (0.35, 0), (0.15, 0.24)))
                                      for angle in range(8))
                    else:
                        views = ((0, 40, 32, math.radians(12), math.radians(20), 0),)
                    produced = tuple(_render(bound, kind, identity, *view, cancelled) for view in views)
                except inputs.InputError as error:
                    if kind == VEHICLE or path is None:
                        binding = path or "Oddball"
                        raise inputs.InputError(f"Required model sprite source failed: {alias} {binding}: {error}") from error
                    unavailable.append({"kind": kind, "id": identity, "alias": alias, "path": path, "error": str(error)})
                    continue
                imported = None
                if kind == VEHICLE and identity == sandbox.BANSHEE_ID:
                    if banshee:
                        produced, imported = banshee
                        if bound[3]["model"]["path"] != imported["model"]:
                            raise inputs.InputError("Banshee bake cannot bind to the selected PC vehicle model")
                        views = tuple((sprite.angle, sprite.width, sprite.height, sprite.angle % 8 * math.tau / 8,
                                       (0, -math.pi / 12, math.pi / 12)[sprite.angle // 8], 0)
                                      for sprite in produced)
                    else:
                        elevations = tuple((direction + 8 * group, 48, 32, direction * math.tau / 8, pitch, 0)
                                           for group, pitch in ((1, -math.pi / 12), (2, math.pi / 12))
                                           for direction in range(8))
                        views = views[:8] + elevations
                        produced = produced[:8] + tuple(_render(bound, kind, identity, *view, cancelled)
                                                       for view in elevations)
                turret_pose = None
                if kind == VEHICLE and identity in turret_ids:
                    if turrets and identity in turrets:
                        produced, imported = turrets[identity]
                        if bound[3]["model"]["path"] != imported["model"]:
                            raise inputs.InputError("Turret bake cannot bind to the selected PC vehicle model")
                        pitch = math.radians(imported["pitch_degrees"])
                    else:
                        headings, turret_pose = bake_native(document, reference, schemas, bound, identity, cancelled)
                        produced = produced[:8] + headings
                        pitch = 0.15
                    views = tuple((sprite.angle, sprite.width, sprite.height, sprite.angle % 8 * math.tau / 8, pitch, 0)
                                  for sprite in produced)
                if kind == VEHICLE and identity in (1, sandbox.BANSHEE_ID):
                    produced = tuple(_lift_covenant_purple(sp) for sp in produced)
                if kind != PICKUP or identity not in (OVERSHIELD_ID, BALL_SPRITE_ID):
                    palette_sprites.extend(produced)
                sprites.extend(produced)
                receipts.append({"kind": kind, "id": identity, "alias": alias,
                                 "cache_sha256": expected_hashes[alias], "owner": _source(record), **bound[3],
                                 "views": [{"angle": angle, "width": width, "height": height,
                                            "yaw_radians": yaw, "pitch_radians": pitch, "roll_radians": roll,
                                            "rgba_sha256": hashlib.sha256(sprite.rgba).hexdigest()}
                                           for (angle, width, height, yaw, pitch, roll), sprite in zip(views, produced, strict=True)]})
                if imported:
                    receipts[-1]["verified_sprite_bake"] = imported
                if turret_pose:
                    receipts[-1]["turret_pose"] = turret_pose
            if alias == base:
                flags, flag_binding = _flag_sprites(document, schemas, external, cancelled, shared)
                sprites.extend(flags)
                receipts.extend({'kind': PICKUP, 'id': sprite.identity, 'alias': alias,
                                 'cache_sha256': expected_hashes[alias], **flag_binding}
                                for sprite in flags)
    if not sprites:
        raise inputs.InputError("No verified source model sprites were produced")
    sprites.sort(key=lambda sprite: (sprite.kind, sprite.identity, sprite.angle))
    palette_sprites.sort(key=lambda sprite: (sprite.kind, sprite.identity, sprite.angle))
    packet = _pack(sprites, row_spans=row_spans, packed_spans=packed_spans, palette_sprites=palette_sprites)
    dimensions = _pack_dimensions(sprites)
    return SpriteBake(packet, dimensions, tuple(sprites), {
        "format": packet[3] - ord("0"), "sha256": hashlib.sha256(packet).hexdigest(), "bytes": len(packet),
        "dimensions_sha256": hashlib.sha256(dimensions).hexdigest(),
        "dimensions_scope": "canvas size and projected pivot offsets in Q16 source model units, including transparent padding",
        "sprites": len(sprites), "bindings": receipts, "unavailable": unavailable,
        "bitmap_resource_sha256": expected_hashes["pc/bitmaps.map"],
        "scope": "source textured bind-pose sprites with orthographic presentation cameras and shared RGB555 palette. "
                 "First-person arms, source animation sampling, reticles, shader multipass/reflections, tint masks, "
                 "additional turret poses, rider composition and driven/damaged animation are pending.",
    })


def _lift_covenant_purple(sprite):
    """Apply Halo CE metallic Covenant purple sheen to raw dark diffuse Ghost/Banshee hulls."""
    raw = bytearray(sprite.rgba)
    for i in range(0, len(raw), 4):
        if raw[i + 3] < 128:
            continue
        r, g, b = raw[i], raw[i + 1], raw[i + 2]
        # Target Covenant purple-violet hull texels (preserve pure black trim & warm metal/orange lights).
        if b >= g and (b > g + 2 or (r >= g and max(r, b) >= 22)) and max(r, g, b) >= 18:
            lum = min(1.0, (r + g + 2.0 * b) / 480.0)
            raw[i] = min(230, int(round(52 + lum * 158)))
            raw[i + 1] = min(172, int(round(22 + lum * lum * 136)))
            raw[i + 2] = min(248, int(round(88 + lum * 156)))
    return Sprite(sprite.kind, sprite.identity, sprite.angle, sprite.width, sprite.height,
                  bytes(raw), sprite.dimensions, sprite.armor, sprite.emissive)


def write_sprites(bake, output):
    """Write within the installer's own transactional staging directory."""
    output = Path(output)
    (output / "gameplay-sprites.gsp").write_bytes(bake.packet)
    (output / "gameplay-sprite-dimensions.gsd").write_bytes(bake.dimensions)
    (output / "gameplay-sprite-receipt.json").write_text(json.dumps(bake.receipt, indent=2) + "\n", encoding="utf-8")
