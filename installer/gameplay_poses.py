"""Bake authored first-person weapon and hands poses into a separate sprite bank."""

from collections import Counter
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import struct

from . import bitmaps, cache, inputs, layouts, sandbox, texturebake, world
from .gameplay import _fields, _one, _record, _source
from .gameplay_sprites import Sprite, _bind_model, _row_spans
from .objective_modes import BALL_SPRITE_ID, ball_weapon

CLIPS = ("idle", "fire-1", "reload-full", "reload-empty", "melee", "overheated", "fire-2")
PEAK_ACTIONS = frozenset((1, 4, 6))
PALETTE_MAX = 67
ARM_SHADES = 3
WIDTH = 160
HEIGHT = 112
NEAR = 0.005
FOCAL = WIDTH / (2 * math.tan(math.radians(35)))


def _name(raw):
    return raw.split(b"\0", 1)[0].decode("ascii")


def _name_field(record):
    return bytes.fromhex(next(f["text_bytes_hex"] for f in record if f["name"] == "name")).decode("ascii")


def _block(document, address, layout, field_name, schemas, maximum):
    field = layout.field(field_name)
    item = schemas.layout(field.definition["struct"])
    count, pointer = world._reflexive(document.read_tag, address + field.offset, item.bytes, maximum)
    return item, [document.read_tag(pointer + i * item.bytes, item.bytes) for i in range(count)]


def _payload(document, row, layout, field_name):
    field = layout.field(field_name)
    count, _, _, pointer, _ = struct.unpack_from("<5I", row, field.offset)
    if count > field.definition["maximum"]:
        raise inputs.InputError("Source animation payload exceeds schema bound")
    return document.read_tag(pointer, count) if count else b""


def _local_pose(q, position, scale):
    norm = math.sqrt(sum(component * component for component in q))
    if not 0.98 <= norm <= 1.02 or not 0 <= scale <= 64 or any(abs(c) > 1024 for c in position):
        raise inputs.InputError("Source animation pose exceeds verified range")
    # Source quaternions encode passive orientation. Convert to active rotation.
    x, y, z, w = (-q[0] / norm, -q[1] / norm, -q[2] / norm, q[3] / norm)
    xx, yy, zz = x * x, y * y, z * z
    xy, xz, yz = x * y, x * z, y * z
    wx, wy, wz = w * x, w * y, w * z
    matrix = ((1 - 2 * (yy + zz), 2 * (xy - wz), 2 * (xz + wy)),
              (2 * (xy + wz), 1 - 2 * (xx + zz), 2 * (yz - wx)),
              (2 * (xz - wy), 2 * (yz + wx), 1 - 2 * (xx + yy)))
    return tuple(tuple(value * scale for value in row) + (position[i],) for i, row in enumerate(matrix))


def _compose(parent, child):
    return tuple(tuple(sum(a[k] * child[k][j] for k in range(3)) for j in range(3)) +
                 (a[3] + sum(a[k] * child[k][3] for k in range(3)),) for a in parent)


def _global_pose(parents, locals_):
    result = []
    for i, (parent, matrix) in enumerate(zip(parents, locals_)):
        if parent < -1 or parent >= i:
            raise inputs.InputError("Source animation hierarchy is not parent-first")
        result.append(matrix if parent == -1 else _compose(result[parent], matrix))
    return result


def _channel_reader(document, row, layout, expected_nodes, *, animation_type=0):
    number = lambda name: struct.unpack_from("<H", row, layout.field(name).offset)[0]
    frames, stride, nodes = (number(key) for key in ("frame count", "frame size", "node count"))
    if (number("type") != animation_type or number("flags") & 1 or not 1 <= frames <= 4096 or
            not 1 <= nodes <= 64 or nodes != expected_nodes):
        raise inputs.InputError("Source clip needs a compressed/overlay animation adapter")
    default = _payload(document, row, layout, "default data")
    animation = _payload(document, row, layout, "frame data")
    channels = (("node rotation flag data", struct.Struct("<4h")),
                ("node transform flag data", struct.Struct("<3f")),
                ("node scale flag data", struct.Struct("<f")))
    masks = [struct.unpack_from("<Q", row, layout.field(name).offset)[0] for name, _ in channels]
    if any(mask >> nodes for mask in masks):
        raise inputs.InputError("Animation mask refers to missing nodes")
    offsets = [0, 0]
    slots = []
    for i in range(nodes):
        node = []
        for mask, (_, encoding) in zip(masks, channels):
            source = (mask >> i) & 1
            node.append((source, encoding, offsets[source]))
            offsets[source] += encoding.size
        slots.append(node)
    if len(default) != offsets[0] or offsets[1] != stride or len(animation) != frames * stride:
        raise inputs.InputError("Source animation channel byte count differs from its masks")

    def pose(index):
        decoded = []
        if not 0 <= index < frames:
            raise inputs.InputError("Source animation frame outside clip")
        sources = (default, animation[index * stride:(index + 1) * stride])
        for node in slots:
            rotation, translation, scale = (encoding.unpack_from(sources[source], offset)
                                            for source, encoding, offset in node)
            world._finite(translation + scale)
            decoded.append(_local_pose(tuple(value / 32767 for value in rotation), translation, scale[0]))
        return decoded

    return frames, pose, {"clip_record_sha256": hashlib.sha256(row).hexdigest(),
                          "default_sha256": hashlib.sha256(default).hexdigest(),
                          "frames_sha256": hashlib.sha256(animation).hexdigest(),
                          "nodes": nodes, "frame_stride": stride}


def _inverse_nodes(document, dependency, schemas, graph_names, cancelled):
    record = _record(document, dependency["path"], dependency["group"], schemas, cancelled)
    nodes = _fields(record.fields)["nodes"]
    lookup = {name: i for i, name in enumerate(graph_names)}
    inverse, parent, default = [], [], []
    for node in nodes:
        fields = _fields(node)
        name = _name_field(node)
        if name not in lookup:
            raise inputs.InputError("Weapon/hand model node missing from source animation: " + name)
        rotation = fields["rotation"]
        scale = _one(fields, "scale")
        translation = fields["translation"]
        inverse.append((lookup[name], tuple(tuple(rotation[3 * c + r] * scale for c in range(3)) +
                         (translation[r],) for r in range(3))))
        parent.append(_one(fields, "parent node index"))
        default.append(_local_pose(fields["default rotation"], fields["default translation"], 1))
    bind = _global_pose(parent, default)
    error = max(abs(value - int(i == j)) for model, (_, inv) in zip(bind, inverse)
                for i, row in enumerate(_compose(model, inv)) for j, value in enumerate(row))
    if error > 0.001:
        raise inputs.InputError("Compiled model inverse-bind identity differs from source default pose")
    return inverse, error


def _gun_markers(document, dependency, schemas, inverse, cancelled):
    record = _record(document, dependency["path"], dependency["group"], schemas, cancelled)
    markers = []
    for row in _fields(record.fields)["markers"]:
        name = _name_field(row)
        for instance in _fields(row)["instances"]:
            fields = _fields(instance)
            node = _one(fields, "node index")
            if not 0 <= node < len(inverse):
                raise inputs.InputError("Weapon marker refers outside its source model node table")
            markers.append(({"name": name, "node": node, "region": _one(fields, "region index"),
                             "permutation": _one(fields, "permutation index")}, inverse[node][0],
                            _local_pose(fields["rotation"], fields["translation"], 1)))
    return markers


def _project_markers(markers, pose):
    projected = []
    for identity, node, local in markers:
        matrix = _compose(pose[node], local)
        position = tuple(row[3] for row in matrix)
        depth, side, up = position
        screen = (WIDTH / 2 - side * FOCAL / depth, HEIGHT / 2 - up * FOCAL / depth) if depth >= NEAR else None
        projected.append({**identity, "position": position, "screen": screen,
                          "basis": tuple(row[:3] for row in matrix)})
    return projected


def _posed_vertices(part, transforms):
    result = []
    for position, joints, weights in zip(part.positions, part.node_indices, part.node_weights):
        value = [0.0, 0.0, 0.0]
        for joint, weight in zip(joints, weights):
            if weight == 0:
                continue
            if joint is None or weight < 0 or weight > 1.001:
                raise inputs.InputError("Source model has an unsupported skin influence")
            for i, row in enumerate(transforms[joint]):
                value[i] += weight * (row[3] + sum(row[j] * position[j] for j in range(3)))
        result.append(tuple(value))
    return result


def _near_clip(vertices):
    polygon = []
    previous = vertices[-1]
    for vertex in vertices:
        a, b = previous[0], vertex[0]
        if (a >= NEAR) != (b >= NEAR):
            fraction = (NEAR - a) / (b - a)
            polygon.append((NEAR, *(x + (y - x) * fraction for x, y in zip(previous[1:], vertex[1:]))))
        if b >= NEAR:
            polygon.append(vertex)
        previous = vertex
    return polygon


def _projected_triangle(image, depths, vertices, texture, emissive_mask, glow, armor_mask=None, is_hand=False, *, additive=False):
    screen = []
    for depth, side, up, u, v in vertices:
        inverse = 1 / depth
        screen.append((WIDTH / 2 - side * inverse * FOCAL, HEIGHT / 2 - up * inverse * FOCAL,
                       inverse, u * inverse, v * inverse))
    a, b, c = screen
    abx, aby, acx, acy = b[0] - a[0], b[1] - a[1], c[0] - a[0], c[1] - a[1]
    area = abx * acy - aby * acx
    if abs(area) < 1e-9:
        return
    x0 = max(0, math.floor(min(a[0], b[0], c[0])))
    x1 = min(WIDTH, math.ceil(max(a[0], b[0], c[0])))
    y0 = max(0, math.floor(min(a[1], b[1], c[1])))
    y1 = min(HEIGHT, math.ceil(max(a[1], b[1], c[1])))
    tw, th, rgba = texture["width"], texture["height"], texture["rgba"]
    for y in range(y0, y1):
        dy = y + 0.5 - a[1]
        for x in range(x0, x1):
            dx = x + 0.5 - a[0]
            wb = (dx * acy - dy * acx) / area
            wc = (abx * dy - aby * dx) / area
            wa = 1 - wb - wc
            if min(wa, wb, wc) < 0:
                continue
            inverse = wa * a[2] + wb * b[2] + wc * c[2]
            offset = y * WIDTH + x
            if inverse <= depths[offset]:
                continue
            u = math.floor((wa * a[3] + wb * b[3] + wc * c[3]) / inverse * tw) % tw
            v = math.floor((wa * a[4] + wb * b[4] + wc * c[4]) / inverse * th) % th
            pixel = (v * tw + u) * 4
            if rgba[pixel + 3] < 128:
                continue
            red, green, blue = rgba[pixel], rgba[pixel + 1], rgba[pixel + 2]
            if additive:
                if max(red, green, blue) <= 32:
                    continue
                base_off = offset * 4
                image[base_off] = min(255, image[base_off] + red)
                image[base_off + 1] = min(255, image[base_off + 1] + green)
                image[base_off + 2] = min(255, image[base_off + 2] + blue)
                image[base_off + 3] = 255
                continue
            depths[offset] = inverse
            image[offset * 4:offset * 4 + 4] = bytes((red, green, blue, 255))
            if emissive_mask is not None:
                emissive_mask[offset] = 0 if is_hand else int(glow)
            if armor_mask is not None:
                if is_hand:
                    light = (3 * red + 6 * green + blue) // 10
                    armor_mask[offset] = 3 if light >= 73 else 2 if light >= 28 else 1
                else:
                    armor_mask[offset] = 0


def _apply_ar_display_self_illum(document, schemas, external, gun_model, cancelled):
    """Apply owned Halo CE display multipurpose G-channel self-illumination to Assault Rifle display_fp."""
    parts, textures, scale, rec = gun_model
    tex_receipts = rec.get("textures", ())
    textures = list(textures)
    for sh_idx, tex in enumerate(textures):
        if tex is None or sh_idx >= len(tex_receipts):
            continue
        sh_info = tex_receipts[sh_idx].get("shader", {})
        if "assault rifle\\fp\\shaders\\display" not in sh_info.get("path", "").lower():
            continue
        sh_tag = _record(document, sh_info["path"], sh_info.get("group", "soso"), schemas, cancelled)
        sh_fields = _fields(sh_tag.fields)
        multi_ref = sh_fields.get("multipurpose map")
        if not multi_ref or multi_ref.get("group") != "bitm" or multi_ref.get("datum") == 0xFFFFFFFF:
            continue
        mrecs = bitmaps.records(document, multi_ref["datum"], schemas, cancelled)
        if not mrecs:
            continue
        mplane = bitmaps.decode_plane(document, mrecs[0], 0, external, cancelled)
        mw, mh, mrgba = mplane["width"], mplane["height"], mplane["rgba"]
        tw, th, trgba = tex["width"], tex["height"], tex["rgba"]
        anim_upper = sh_fields.get("animation color upper bound", (43 / 255.0, 175 / 255.0, 1.0))
        ur, ug, ub = (anim_upper[0] * 255.0, anim_upper[1] * 255.0, anim_upper[2] * 255.0)
        lit = bytearray(trgba)
        for y in range(th):
            my = (y * mh) // th
            for x in range(tw):
                mx = (x * mw) // tw
                mg = mrgba[(my * mw + mx) * 4 + 1]
                if mg:
                    off = (y * tw + x) * 4
                    lit[off] = min(255, lit[off] + int(round(mg * ur / 255.0)))
                    lit[off + 1] = min(255, lit[off + 1] + int(round(mg * ug / 255.0)))
                    lit[off + 2] = min(255, lit[off + 2] + int(round(mg * ub / 255.0)))
        textures[sh_idx] = {**tex, "rgba": bytes(lit)}
    return (parts, tuple(textures), scale, rec)


def _render_frame(assets, graph_pose, weapon, angle, cancelled, emissive_nodes=(), *, hand_index=1):
    image = bytearray(WIDTH * HEIGHT * 4)
    depths = [0.0] * (WIDTH * HEIGHT)
    emissive = bytearray(WIDTH * HEIGHT) if emissive_nodes else None
    armor = bytearray(WIDTH * HEIGHT)
    for asset_index, (binding, inverse) in enumerate(assets):
        is_hand = asset_index == hand_index
        parts, textures, scale, rec = binding
        tex_receipts = rec.get("textures", ())
        matrices = [_compose(graph_pose[graph], bind) for graph, bind in inverse]
        spike_joints = set() if is_hand else {i for i, (graph, _) in enumerate(inverse) if graph in emissive_nodes}
        # Render opaque parts first, then additive AR display overlays (ar data) so depth buffer is populated.
        ordered_parts = []
        additive_parts = []
        for part in parts:
            if part.shader < 0 or textures[part.shader] is None:
                continue
            if weapon == 1 and not is_hand and part.shader < len(tex_receipts):
                sh_path = tex_receipts[part.shader].get("shader", {}).get("path", "").lower()
                # Skip icons glare shell (98% black additive), compass, and numbers (drawn live at runtime).
                if any(k in sh_path for k in ("\\icons", "\\compass", "\\numbers")):
                    continue
                if "\\ar data" in sh_path:
                    additive_parts.append(part)
                    continue
            ordered_parts.append(part)
        for is_add, bucket in ((False, ordered_parts), (True, additive_parts)):
            for part in bucket:
                inputs._check_cancel(cancelled)
                texture = textures[part.shader]
                positions = _posed_vertices(part, matrices)
                vertices = [position + (uv[0] * scale[0], uv[1] * scale[1])
                            for position, uv in zip(positions, part.texture_uv)]
                spike_vertices = tuple(any(joint in spike_joints and weight >= 0.5
                                           for joint, weight in zip(joints, weights))
                                       for joints, weights in zip(part.node_indices, part.node_weights)) if spike_joints else ()
                for triangle in part.triangles():
                    if len(set(triangle)) != 3:
                        continue
                    polygon = _near_clip(tuple(vertices[index] for index in triangle))
                    glow = bool(spike_vertices and all(spike_vertices[index] for index in triangle))
                    for i in range(1, len(polygon) - 1):
                        _projected_triangle(image, depths, (polygon[0], polygon[i], polygon[i + 1]),
                                            texture, emissive, glow, armor, is_hand, additive=is_add)
    return Sprite(0, weapon, angle, WIDTH, HEIGHT, bytes(image), (),
                  armor=bytes(armor),
                  emissive=bytes(emissive) if emissive is not None else None)


def _match_clip(animations, identity, name):
    """Match the unique owned first-person clip, handling real AR and Flamethrower clip names."""
    candidates_names = ["first-person " + name]
    if name == "fire-1":
        candidates_names.append("first-person firing")
        if identity == 9:
            candidates_names.append("first-person overheating")
    for target in candidates_names:
        matches = [row for row in animations if _name(row[:32]) == target]
        if len(matches) == 1:
            return matches[0], target
        if len(matches) > 1:
            return None, None
    return None, None


def _pose_delta(a, b):
    pos = math.sqrt(sum((b[r][3] - a[r][3]) ** 2 for r in range(3)))
    rot = math.sqrt(sum((b[r][c] - a[r][c]) ** 2 for r in range(3) for c in range(3)))
    return pos + 0.1 * rot


def _select_clip_frames(action, frames, decode, parents, gun_inverse, idle_pose=None):
    """Select schedule ticks (GFA1-compatible) and source frames (peak recoil first for firing/melee)."""
    if action == 0:
        return (0,), (0,)
    schedule_ticks = tuple(sorted({0, frames // 2, frames - 1}))
    if action not in PEAK_ACTIONS or frames < 2:
        return schedule_ticks, schedule_ticks
    root_node = gun_inverse[0][0]
    poses = [_global_pose(parents, decode(f)) for f in range(frames)]
    ref_pose = idle_pose if idle_pose is not None else poses[0]
    scores = [_pose_delta(ref_pose[root_node], poses[f][root_node]) for f in range(frames)]
    if max(scores) < 1e-6:
        gun_nodes = [graph for graph, _ in gun_inverse]
        scores = [max(_pose_delta(ref_pose[node], poses[f][node]) for node in gun_nodes) for f in range(frames)]
    if len(schedule_ticks) == 2:
        return schedule_ticks, ((0, 1) if scores[0] >= scores[1] else (1, 0))
    peak_frame = max(range(frames), key=lambda f: scores[f])
    rest_frame = min(range(frames), key=lambda f: scores[f])
    if rest_frame == peak_frame:
        rest_frame = frames - 1 if peak_frame != frames - 1 else 0
    if peak_frame < rest_frame and peak_frame + 1 < rest_frame:
        target = 0.5 * (scores[peak_frame] + scores[rest_frame])
        mid_frame = min(range(peak_frame + 1, rest_frame), key=lambda f: abs(scores[f] - target))
    else:
        candidates = [f for f in range(frames) if f not in (peak_frame, rest_frame)]
        target = 0.5 * (scores[peak_frame] + scores[rest_frame])
        mid_frame = min(candidates, key=lambda f: abs(scores[f] - target)) if candidates else peak_frame
    return schedule_ticks, (peak_frame, mid_frame, rest_frame)


def _pack_poses(sprites, *, row_spans=False, packed_spans=False, emissive_word=None, palette_sprites=None):
    """Pack 1P sprites with dedicated arm-only palette slots (never shared with gun pixels)."""
    source_sprites = sprites if palette_sprites is None else palette_sprites
    has_armor = any(sprite.armor and any(sprite.armor) for sprite in sprites)
    reserved = (ARM_SHADES if has_armor else 0) + (1 if emissive_word is not None else 0)
    base_limit = PALETTE_MAX - reserved
    histogram = Counter()
    arm_buckets = [[0, 0, 0, 0] for _ in range(ARM_SHADES)]
    for sprite in source_sprites:
        for i in range(0, len(sprite.rgba), 4):
            if not sprite.rgba[i + 3]:
                continue
            px = i // 4
            if emissive_word is not None and sprite.emissive and sprite.emissive[px]:
                continue
            shade = sprite.armor[px] if has_armor and sprite.armor else 0
            if shade:
                bucket = arm_buckets[shade - 1]
                bucket[0] += sprite.rgba[i]
                bucket[1] += sprite.rgba[i + 1]
                bucket[2] += sprite.rgba[i + 2]
                bucket[3] += 1
            else:
                histogram[texturebake._word(*sprite.rgba[i:i + 3])] += 1
    palette = texturebake._palette(histogram, (), base_limit)
    channels = [texturebake._channels(word) for word in palette]
    armor_start = len(palette)
    remap = {}

    def palette_index(word):
        if word not in remap:
            rgb = texturebake._channels(word)
            remap[word] = min(range(1, armor_start),
                              key=lambda i: sum((a - b) ** 2 for a, b in zip(rgb, channels[i])))
        return remap[word]

    arm_words = ()
    if has_armor:
        fallback = (texturebake._word(24, 30, 22), texturebake._word(48, 58, 44), texturebake._word(96, 112, 88))
        arm_words = tuple(
            texturebake._word(b[0] // b[3], b[1] // b[3], b[2] // b[3]) if b[3] else fallback[idx]
            for idx, b in enumerate(arm_buckets)
        )
        palette = (*palette, *arm_words)
    if emissive_word is not None:
        palette = (*palette, emissive_word)
    if len(palette) > PALETTE_MAX:
        raise inputs.InputError("First-person sprite palette exceeds runtime bound")
    bits = 6 if len(palette) <= 64 else 7
    directory_offset = 24 + 2 * len(palette)
    first_pixel = directory_offset + 12 * len(sprites)
    directory = bytearray()
    pixel_data = bytearray()
    for sprite in sprites:
        indexed = bytearray()
        for i in range(0, len(sprite.rgba), 4):
            px = i // 4
            if emissive_word is not None and sprite.emissive and sprite.emissive[px]:
                indexed.append(len(palette) - 1)
            elif sprite.rgba[i + 3]:
                shade = sprite.armor[px] if has_armor and sprite.armor else 0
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
    data = header + struct.pack(">" + str(len(palette)) + "H", *palette) + directory + pixel_data
    meta = {"armor_start": armor_start if has_armor else None,
            "armor_count": ARM_SHADES if has_armor else 0,
            "armor_rgb555": list(arm_words)}
    return data, meta


@dataclass(frozen=True)
class PoseBake:
    sprites: bytes
    schedule: bytes
    images: tuple
    receipt: dict
    needler_ammo: bytes = b""


def bake_poses(observations, expected_hashes, schemas=None, cancelled=lambda: False, *, row_spans=False, packed_spans=False, pink_needler=False):
    """Retain exact named source clip bindings and explicit sampled keyframes."""
    schemas = schemas or layouts.LayoutCatalog()
    sources = {observation.file.alias: observation for observation in observations}
    from . import needler_ammo

    sprites, rows, receipts, unsupported = [], [], [], []
    ammo_poses = {}
    ammo_source = None
    previous_alias = None
    with bitmaps.ResourceSession(sources["pc/bitmaps.map"], expected_hashes["pc/bitmaps.map"], cancelled) as external:
        weapons = [(identity, alias, path) for identity, (alias, path) in enumerate(sandbox.WEAPONS)]
        weapons.append((BALL_SPRITE_ID, "xbox/beavercreek.map", None))
        for identity, alias, path in weapons:
            if previous_alias != alias:
                document = cache.read_cache(sources[alias], expected_hashes[alias], cancelled)
                previous_alias = alias
                shared = {}
                globals_ = _fields(_record(document, "globals\\globals", "matg", schemas, cancelled).fields)
                hands = _fields(globals_["first person interface"][0])["first person hands"]
                hand_model = _bind_model(document, hands, schemas, external, cancelled, shared)
            record = (_record(document, path, "weap", schemas, cancelled) if path is not None
                      else ball_weapon(document, schemas, cancelled))
            weapon = _fields(record.fields)
            graph = world._dependency(document, weapon["first person animations"]["datum"], "antr")
            graph_layout = schemas.layout("ModelAnimations")
            if graph is None:
                if identity == BALL_SPRITE_ID:
                    raise inputs.InputError("Original Oddball first-person animation graph is missing")
                unsupported.append({"weapon": identity, "reason": "no source first-person graph"})
                continue
            node_layout, node_rows = _block(document, graph.address, graph_layout, "nodes", schemas, 64)
            names = [_name(row[:32]) for row in node_rows]
            if len(set(names)) != len(names):
                raise inputs.InputError("Ambiguous source animation graph node names")
            parents = [struct.unpack_from("<h", row, node_layout.field("parent node index").offset)[0] for row in node_rows]
            # Compiled first-person graphs mark their first root with a zero parent.
            raw_root_parent = parents[0]
            if raw_root_parent == 0 and names[0] == "frame bone24":
                parents[0] = -1
            anim_layout, animations = _block(document, graph.address, graph_layout, "animations", schemas, 512)
            first_person = weapon["first person model"]
            gun_model = _bind_model(document, first_person, schemas, external, cancelled, shared)
            if identity == 1:
                gun_model = _apply_ar_display_self_illum(document, schemas, external, gun_model, cancelled)
            gun_inverse, gun_error = _inverse_nodes(document, first_person, schemas, names, cancelled)
            hand_inverse, hand_error = _inverse_nodes(document, hands, schemas, names, cancelled)
            assets = ((gun_model, gun_inverse), (hand_model, hand_inverse))
            markers = _gun_markers(document, first_person, schemas, gun_inverse, cancelled)
            ammo = None
            emissive_nodes = ()
            if identity == needler_ammo.WEAPON_ID:
                ammo_clips = [row for row in animations if _name(row[:32]) == "first-person ammunition"]
                if len(ammo_clips) != 1:
                    raise inputs.InputError("Needler requires one original first-person ammunition animation")
                count, ammo_decode, ammo_source = _channel_reader(document, ammo_clips[0], anim_layout, len(names),
                                                                animation_type=1)
                if count != needler_ammo.ROUNDS + 1:
                    raise inputs.InputError("Needler ammunition animation differs from the 20-round source magazine")
                ammo = tuple(ammo_decode(i) for i in range(count))
                needles = [i for i, name in enumerate(names) if name.startswith(("frame needle", "frame eneedle"))]
                if len(needles) != 16:
                    raise inputs.InputError("Needler source graph lacks its 16 spike nodes")
                if pink_needler:
                    emissive_nodes = tuple(needles)
            clips = []
            idle_pose = None
            pose_clips = CLIPS + (("overcharged",) if identity == 7 else ())
            selected_clips = ((0, "idle"), (4, "melee")) if identity == BALL_SPRITE_ID else enumerate(pose_clips)
            for action, name in selected_clips:
                matched_row, matched_name = _match_clip(animations, identity, name)
                if matched_row is None:
                    unsupported.append({"weapon": identity, "clip": name, "reason": "no unique exact named clip"})
                    continue
                try:
                    frames, decode, receipt = _channel_reader(document, matched_row, anim_layout, len(names))
                except inputs.InputError as error:
                    unsupported.append({"weapon": identity, "clip": name, "reason": str(error)})
                    continue
                if action == 0:
                    idle_pose = _global_pose(parents, decode(0))
                schedule_ticks, source_frames = _select_clip_frames(
                    action, frames, decode, parents, gun_inverse, idle_pose=idle_pose)
                outputs, marker_frames = [], []
                for ordinal, frame in enumerate(source_frames):
                    inputs._check_cancel(cancelled)
                    locals_ = decode(frame)
                    pose = _global_pose(parents, locals_)
                    sprite = _render_frame(assets, pose, identity, action * 16 + ordinal, cancelled,
                                           emissive_nodes)
                    marker_frames.append(_project_markers(markers, pose))
                    if ammo is not None:
                        variants = []
                        for delta in ammo:
                            posed = list(locals_)
                            for node in needles:
                                base, overlay = locals_[node], delta[node]
                                rotated = _compose(base, overlay)
                                posed[node] = tuple(r[:3] + (a[3] + b[3],) for r, a, b in zip(rotated, base, overlay))
                            variants.append(_render_frame(assets, _global_pose(parents, posed), identity,
                                                          sprite.angle, cancelled, emissive_nodes))
                        ammo_poses[sprite.angle] = variants
                        # Store the 0-round empty crystal bed as the base Needler sprite so the runtime
                        # overlays only the compact active-crystal patch without unpacking a full 160x112 frame.
                        sprite = variants[0]
                    outputs.append(sprite)
                if not any(any(sprite.rgba[3::4]) for sprite in outputs):
                    if ammo is not None:
                        for sprite in outputs:
                            del ammo_poses[sprite.angle]
                    unsupported.append({"weapon": identity, "clip": name, "reason": "selected poses are outside target viewport"})
                    continue
                sprites.extend(outputs)
                rows.append(struct.pack(">4B4H", identity, action, len(schedule_ticks), 0, frames,
                                        *(schedule_ticks + (0,) * (3 - len(schedule_ticks)))))
                clips.append({"action": action, "name": name, "source_clip": matched_name,
                              "frame_count": frames, "samples": schedule_ticks,
                              "source_frames": source_frames, "marker_frames": marker_frames,
                              "images": [hashlib.sha256(sprite.rgba).hexdigest() for sprite in outputs], **receipt})
            if identity == BALL_SPRITE_ID and len(clips) != 2:
                raise inputs.InputError("Original Oddball idle and melee poses are required")
            receipts.append({"weapon": identity, "cache_alias": alias, "cache_sha256": expected_hashes[alias],
                             "graph_datum": graph.datum, "graph_path": graph.path,
                             "graph_nodes_sha256": hashlib.sha256(b"".join(node_rows)).hexdigest(),
                             "source_root_parent": raw_root_parent,
                             "gun": gun_model[3], "hands": hand_model[3], "clips": clips,
                             "maximum_bind_error": max(gun_error, hand_error)})
    if not sprites:
        raise inputs.InputError("No verified first-person animation poses were produced")
    emissive_word = needler_ammo.PINK_RGB555 if pink_needler else None
    if pink_needler and not (any(sprite.emissive and any(sprite.emissive) for sprite in sprites) or
                             any(v.emissive and any(v.emissive) for vs in ammo_poses.values() for v in vs)):
        raise inputs.InputError("Source Needler spike joints produced no emissive pixels")
    base_palette = [sprite for sprite in sprites if sprite.identity != BALL_SPRITE_ID and
                    sprite.angle < len(CLIPS) * 16]
    data, arm_meta = _pack_poses(sprites, row_spans=row_spans, packed_spans=packed_spans,
                                 emissive_word=emissive_word, palette_sprites=base_palette)
    ammo, ammo_receipt = needler_ammo.pack(data, {s.angle: s for s in sprites if s.identity == needler_ammo.WEAPON_ID},
                                         ammo_poses, emissive=pink_needler,
                                         armor_count=arm_meta["armor_count"])
    schedule = struct.pack(">4s3I", b"GFA1", 1, 16 + 12 * len(rows), len(rows)) + b"".join(rows)
    return PoseBake(data, schedule, tuple(sprites), {
        "sha256": hashlib.sha256(data).hexdigest(), "schedule_sha256": hashlib.sha256(schedule).hexdigest(),
        "format": data[3] - ord("0"), "bytes": len(data), "sprites": len(sprites),
        "arm_mask": arm_meta,
        "needler_ammo": {**ammo_receipt, "source": ammo_source, "combined_sha256": hashlib.sha256(data + ammo).hexdigest()},
        "bindings": receipts, "unavailable": unsupported,
        "projection": {"width": WIDTH, "height": HEIGHT, "horizontal_fov_degrees": 70, "near": NEAR},
        "scope": "Exact uncompressed source bone frames and hand model, offline skinning. Peak-recoil firing/melee "
                 "sampling mapped to tick 0 with dedicated hand-only armor palette slots and RGB555 quantization. "
                 "Missing named variants, interpolation, animation overlays and muzzle/impact effects remain separate.",
    }, ammo)


def write_poses(bake, output):
    output = Path(output)
    (output / "gameplay-fp-poses.gsp").write_bytes(bake.sprites)
    (output / "gameplay-fp-poses.gfa").write_bytes(bake.schedule)
    if bake.needler_ammo:
        (output / "gameplay-fp-poses-ammo.gsp").write_bytes(bake.sprites + bake.needler_ammo)
    (output / "gameplay-fp-pose-receipt.json").write_text(json.dumps(bake.receipt, indent=2) + "\n", encoding="utf-8")
