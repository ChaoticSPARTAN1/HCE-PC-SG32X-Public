"""Cook the supported world-space layers from original mounted trigger effects."""

from collections import Counter
import hashlib
import struct

from . import bitmaps, cache, gameplay_vehicles, inputs, layouts, sandbox, texturebake, world_fx
from .game_fx_packet import SIZE
from .gameplay import _dependency, _fields, _one, _record, _source
from .gameplay_fx import SpriteCook, _emission_settings, _visit


def _mean(pair):
    return sum(pair) / len(pair)


def _muzzle(document, weapon, effect, model_markers, cook, nodes, marker_name):
    settings = _emission_settings(effect, ignore_bad_locations=True)
    for event in settings["events"]:
        if max(event["delay bounds"]):
            break
        matches = []
        for row in event["particles"]:
            ref = row["particle type"]
            location = _one(row, "location")
            if (location < 0 or _one(row, "create in") not in (0, 1) or _one(row, "create") not in (0, 2) or
                    not max(row["count"]) or ref["group"] != "part"):
                continue
            name = settings["locations"][location]
            if name != marker_name or name not in model_markers:
                continue
            leaf = ref["path"].split("\\")[-1]
            if "flash" not in leaf and "charge" not in leaf:
                continue
            size = 2 * _mean(row["radius"])
            matches.append((size, row, ref, name))
        if matches:
            # Prefer the largest visible immediate flash (e.g. Scorpion cannon flash large).
            size, row, ref, name = max(matches, key=lambda item: item[0])
            _visit(document, [ref], cook, nodes)
            node = nodes[document.observation.file.alias, ref["datum"]]
            return node, {"effect": _source(effect), "weapon": _source(weapon), "marker": name,
                          "tint": tuple(_mean(v) for v in zip(row["tint lower bound"], row["tint upper bound"])),
                          "size": size, "mode": _one(row, "create")}
        if max(event["duration bounds"]):
            break
    return None


def _impact(document, projectile, effect, cook, nodes):
    for event in _emission_settings(effect)["events"]:
        if max(event["delay bounds"]):
            break
        for row in event["parts"]:
            ref = row["type"]
            if ref["group"] != "pctl" or _one(row, "create in") not in (0, 1):
                continue
            _visit(document, [ref], cook, nodes)
            node = nodes[document.observation.file.alias, ref["datum"]]
            return node, {"effect": _source(effect), "projectile": _source(projectile), "mode": 0}
        if max(event["duration bounds"]):
            break
    return None


def _layer(candidate, cook, colors):
    from PIL import Image

    if candidate is None:
        return None, {"status": "No supported immediate source layer"}
    node, receipt = candidate
    for binding in node["sprite_bindings"]:
        sequences = binding.get("sequences", ())
        if not sequences:
            continue
        sequence = cook.sequences[sequences[0]]
        source = [f for f in sequence["frames"] if "rgba_offset" in f]
        if not source:
            continue
        settings = binding["source_settings"]
        duration = settings.get("duration bounds", settings.get("lifespan"))
        if not max(duration):
            duration = settings.get("transition time bounds", (0, 0))
        if not max(duration):
            continue
        ticks = max(1, round(30 * _mean(duration)))
        additive = _one(settings, "framebuffer blend function") == 3
        tint = receipt.get("tint", settings.get("color 1", (1, 1, 1, 1)))
        size = receipt.get("size")
        if size is None:
            left, top, right, bottom = source[0]["source_rectangle"]
            size = max(right - left, bottom - top) * _mean(settings["scale"])
        if not 1 <= ticks <= 255 or not 0 < size <= 16:
            continue
        frames = []
        for f in source:
            offset, length = f["rgba_offset"], f["rgba_bytes"]
            image = Image.frombytes("RGBA", (f["width"], f["height"]), bytes(cook.atlas[offset:offset+length]))
            canvas = world_fx.fit_image(image, SIZE, upscale=True, additive=additive)
            pixels = world_fx.pixels(canvas, tint, additive)
            for color, level in pixels:
                if level:
                    colors[color] += level
            frames.append(pixels)
        if not any(level for frame in frames for _, level in frame):
            continue
        size_q16 = round(size * 65536)
        return (frames, ticks, receipt["mode"] | (world_fx.ADDITIVE if additive else 0), size_q16), {
            **receipt, "particle": node["record"], "sequence": sequence["source"], "ticks": ticks,
            "size_q16": size_q16, "frames": [f["source_frame"] for f in source], "status": "Bound",
            "additive": additive, "framebuffer_blend_function": _one(settings, "framebuffer blend function"),
        }
    return None, {**receipt, "status": "No supported visible source frames"}


def _pack_layers(magic, layers, colors):
    if not colors:
        raise inputs.InputError("No original mounted effect pixels were cooked")
    palette = texturebake._palette(colors, (), 16)
    rgb = list(map(texturebake._channels, palette))
    remap = {word: min(range(len(palette)), key=lambda i: sum((a - b) ** 2 for a, b in
             zip(rgb[i], texturebake._channels(word)))) for word in colors}
    directory, payload = bytearray(), bytearray()
    start = 48 + 12 * len(layers)
    for layer in layers:
        if layer is None:
            directory.extend(bytes(12))
            continue
        frames, ticks, mode, size = layer
        directory.extend(struct.pack(">4BII", len(frames), ticks, mode, 0, size, start + len(payload)))
        for frame in frames:
            payload.extend((remap[color] << 4 | alpha) if alpha else 0 for color, alpha in frame)
    packet = (struct.pack(">4s3I16H", magic, start + len(payload), len(layers), SIZE,
                         *palette, *([0] * (16 - len(palette)))) + directory + payload)
    return world_fx.append_blend(packet)


def _tracer_origin(document, weapon, schemas, cancelled):
    from . import gameplay_poses, world

    fields = _fields(weapon.fields)
    model = fields["first person model"]
    graph = world._dependency(document, fields["first person animations"]["datum"], "antr")
    layout = schemas.layout("ModelAnimations")
    node_layout, nodes = gameplay_poses._block(document, graph.address, layout, "nodes", schemas, 64)
    names = [gameplay_poses._name(row[:32]) for row in nodes]
    parents = [struct.unpack_from("<h", row, node_layout.field("parent node index").offset)[0] for row in nodes]
    if parents[0] == 0 and names[0] == "frame bone24":
        parents[0] = -1
    anim_layout, rows = gameplay_poses._block(document, graph.address, layout, "animations", schemas, 512)
    animations = [row for row in rows if gameplay_poses._name(row[:32]) == "first-person idle"]
    if len(animations) != 1:
        raise inputs.InputError("Tracer requires the original first-person idle clip: " + weapon.path)
    animation = animations[0]
    _, decode, proof = gameplay_poses._channel_reader(document, animation, anim_layout, len(nodes))
    inverse, _ = gameplay_poses._inverse_nodes(document, model, schemas, names, cancelled)
    markers = gameplay_poses._gun_markers(document, model, schemas, inverse, cancelled)
    pose = gameplay_poses._global_pose(parents, decode(0))
    origins = [row for row in gameplay_poses._project_markers(markers, pose) if row["name"] == "primary trigger"]
    if len(origins) != 1:
        raise inputs.InputError("Tracer requires one original first-person muzzle marker: " + weapon.path)
    marker = origins[0]
    return marker["position"], {"model": model, "marker": marker, "idle_animation": proof}


def _tracer(document, weapon, projectile, cook, mounted):
    from PIL import Image

    attachments = [row for row in _emission_settings(projectile)["attachments"] if row["type"]["group"] == "cont"]
    if len(attachments) != 1:
        raise inputs.InputError("Tracer requires one original contrail attachment: " + projectile.path)
    attachment = attachments[0]
    source = _dependency(document, attachment["type"], cook.schemas, cook.cancelled)
    trail = _fields(source.fields)
    emission = _emission_settings(source)
    if emission["render_type"] != 4 or not emission["point_states"] or _one(trail, "sequence count") not in (0, 1):
        raise inputs.InputError("Original contrail differs from the supported facing strip: " + source.path)
    bitmap = trail["bitmap"]
    if _one(trail, "sequence count"):
        index = cook.sequence(document, bitmap, _one(trail, "first sequence index"))
        frames = [frame for frame in cook.sequences[index]["frames"] if "rgba_offset" in frame]
        if len(frames) != 1:
            raise inputs.InputError("Original contrail does not have a single static texture: " + source.path)
        frame = frames[0]
    else:
        records = bitmaps.records(document, bitmap["datum"], cook.schemas, cook.cancelled)
        if len(records) != 1:
            raise inputs.InputError("Unsequenced contrail does not have a single bitmap: " + source.path)
        frame = cook.frame(document, records[0], None)
    offset = frame["rgba_offset"]
    image = Image.frombytes("RGBA", (frame["width"], frame["height"]), bytes(cook.atlas[offset:offset+frame["rgba_bytes"]]))
    center = image.crop((0, image.height // 2 - 1, image.width, image.height // 2 + 1))
    texture = center.resize((8, 1), Image.Resampling.BOX)
    state = emission["point_states"][0]
    tint = tuple(_mean(pair) for pair in zip(state["color lower bound"], state["color upper bound"], strict=True))
    additive = _one(trail, "framebuffer blend function") == 3
    color_alpha = []
    for r, g, b, a in texture.get_flattened_data():
        opacity = a / 255 * tint[0] * (max(r, g, b) / 255 if additive else 1)
        color_alpha.append((texturebake._word(*(round(c * f) for c, f in zip((r, g, b), tint[1:], strict=True))),
                            max(0, min(15, round(opacity * 15)))))
    if not any(alpha for _, alpha in color_alpha):
        raise inputs.InputError("Original contrail center strip has no visible samples: " + source.path)
    seconds = _mean(state["duration"]) + _mean(state["transition duration"])
    ticks = max(1, round(seconds * 30))
    width = round(_one(state, "width") * 65536)
    length = round(_one(_fields(projectile.fields), "initial velocity") * max(1, seconds * 30) * 65536)
    origin, marker = ((0, 0, 0), None) if mounted else _tracer_origin(document, weapon, cook.schemas, cook.cancelled)
    payload = (tuple(round(value * 65536) for value in origin), length, width, ticks, color_alpha)
    return payload, {"projectile": _source(projectile), "contrail": _source(source), "attachment": attachment,
                     "bitmap": bitmap, "source_rgba_sha256": frame["source_rgba_sha256"], "origin": marker,
                     "width_q16": width, "length_q16": length, "initial_ticks": ticks,
                     "source_seconds": seconds, "source_repeats": emission["texture_repeats"],
                     "runtime_policy": "One bounded depth-tested center ribbon using the initial source state"}


def _pack_tracers(rows):
    colors = Counter(color for row in rows for color, alpha in row[-1] if alpha)
    palette = texturebake._palette(colors, (), 16)
    rgb = list(map(texturebake._channels, palette))
    remap = {word: min(range(len(palette)), key=lambda i: sum((a-b)**2 for a, b in
             zip(rgb[i], texturebake._channels(word)))) for word in colors}
    packet = bytearray(struct.pack(">4s3I16H", b"GFX5", 48 + 28 * len(rows), len(rows), 8,
                                   *palette, *([0] * (16 - len(palette)))))
    for origin, length, width, ticks, pixels in rows:
        strip = bytes((remap[color] << 4 | alpha) if alpha else 0 for color, alpha in pixels)
        packet.extend(struct.pack(">3iIHBB8s", *origin, length, width, ticks, 0, strip))
    return bytes(packet)


def bake_mounted_fx(observations, expected, cancelled):
    selected = {row.file.alias: row for row in observations}
    schemas = layouts.LayoutCatalog()
    bitmap = selected["pc/bitmaps.map"]
    documents, nodes = {}, {}
    primary_colors, secondary_colors = Counter(), Counter()
    muzzle_layers, impact_layers, secondary_muzzles, secondary_impacts, receipts = [], [], [], [], []
    with bitmaps.ResourceSession(bitmap, expected[bitmap.file.alias], cancelled) as external:
        cook = SpriteCook(schemas, external, cancelled)
        primary = [(identity, 0) for identity in range(len(sandbox.VEHICLES))]
        secondary = [(identity, 1) for identity in gameplay_vehicles.SECONDARY_VEHICLES]
        for identity, trigger_index in (*primary, *secondary):
            inputs._check_cancel(cancelled)
            alias, path = sandbox.VEHICLES[identity]
            if alias not in documents:
                documents[alias] = cache.read_cache(selected[alias], expected[alias], cancelled)
            document = documents[alias]
            vehicle = _record(document, path, "vehi", schemas, cancelled)
            fields = _fields(vehicle.fields)
            _, binding = gameplay_vehicles._gun(document, fields, schemas, cancelled, trigger_index=trigger_index)
            weapon = _record(document, binding["weapon"]["path"], "weap", schemas, cancelled)
            trigger = _fields(_fields(weapon.fields)["triggers"][trigger_index])
            projectile = _dependency(document, trigger["projectile"], schemas, cancelled)
            impact_ref = _fields(projectile.fields)["effect"]
            firing = _fields(trigger["firing effects"][0])["firing effect"] if trigger["firing effects"] else None
            model = _dependency(document, fields["model"], schemas, cancelled)
            model_fields, transforms = gameplay_vehicles._model_pose(model)
            markers = gameplay_vehicles._markers(model_fields, transforms)
            # The Scorpion primary 90mm cannon emits its flash on the "cannon flash" marker,
            # while its coaxial MG uses "secondary trigger". The Banshee fuel-rod effect still
            # names the primary flash marker.
            marker = ("secondary trigger" if trigger_index and identity == 2 else
                      "cannon flash" if not trigger_index and identity == 2 else "primary trigger")
            muzzle = _muzzle(document, weapon, _dependency(document, firing, schemas, cancelled), markers,
                             cook, nodes, marker) if firing and firing["group"] == "effe" else None
            impact = _impact(document, projectile, _dependency(document, impact_ref, schemas, cancelled),
                             cook, nodes) if impact_ref["group"] == "effe" else None
            colors = secondary_colors if trigger_index else primary_colors
            fire_layer, fire_receipt = _layer(muzzle, cook, colors)
            impact_layer, impact_receipt = _layer(impact, cook, colors)
            if trigger_index:
                secondary_muzzles.append(fire_layer)
                if impact_ref["group"] == "effe":
                    secondary_impacts.append(impact_layer)
            else:
                muzzle_layers.append(fire_layer)
                impact_layers.append(impact_layer)
            receipts.append({"id": identity, "source_trigger": trigger_index,
                             "cache_sha256": expected[alias], "vehicle": _source(vehicle),
                             "firing_effect": firing, "projectile": _source(projectile), "impact_effect": impact_ref,
                             "muzzle": fire_receipt, "impact": impact_receipt})
        handheld_layers, handheld_colors, handheld_receipts = [], Counter(), []
        for weapon_id, trigger_index in ((3, 0), (7, 1), (8, 0)):
            alias, path = sandbox.WEAPONS[weapon_id]
            if alias not in documents:
                documents[alias] = cache.read_cache(selected[alias], expected[alias], cancelled)
            document = documents[alias]
            weapon = _record(document, path, "weap", schemas, cancelled)
            trigger = _fields(_fields(weapon.fields)["triggers"][trigger_index])
            projectile = _dependency(document, trigger["projectile"], schemas, cancelled)
            effect = _dependency(document, _fields(projectile.fields)["effect"], schemas, cancelled)
            candidate = _impact(document, projectile, effect, cook, nodes)
            layer, binding = _layer(candidate, cook, handheld_colors)
            if layer is None:
                raise inputs.InputError("Original handheld detonation has no supported layer: " + effect.path)
            handheld_layers.append(layer)
            handheld_receipts.append({"weapon": _source(weapon), "weapon_id": weapon_id,
                                      "trigger": trigger_index, "cache_sha256": expected[alias], **binding})
        tracers, tracer_receipts = [], []
        for identity, trigger_index, is_mounted in ((1, 0, False), (2, 0, False), (2, 1, True)):
            alias, path = (sandbox.VEHICLES if is_mounted else sandbox.WEAPONS)[identity]
            document = documents[alias]
            if is_mounted:
                vehicle = _record(document, path, "vehi", schemas, cancelled)
                _, binding = gameplay_vehicles._gun(document, _fields(vehicle.fields), schemas, cancelled,
                                                     trigger_index=trigger_index)
                path = binding["weapon"]["path"]
            weapon = _record(document, path, "weap", schemas, cancelled)
            trigger = _fields(_fields(weapon.fields)["triggers"][trigger_index])
            projectile = _dependency(document, trigger["projectile"], schemas, cancelled)
            tracer, binding = _tracer(document, weapon, projectile, cook, is_mounted)
            tracers.append(tracer)
            tracer_receipts.append({"identity": identity, "mounted": is_mounted, "source_trigger": trigger_index,
                                    "cache_sha256": expected[alias], **binding})
    secondary_layers = secondary_muzzles + secondary_impacts
    if len(secondary_layers) != 3:
        raise inputs.InputError("Source mounted FX bindings differ from the runtime registry")
    packet = (_pack_layers(b"GFX2", muzzle_layers + impact_layers, primary_colors) +
              _pack_layers(b"GFX3", secondary_layers, secondary_colors) +
              _pack_layers(b"GFX4", handheld_layers, handheld_colors) + _pack_tracers(tracers))
    return bytes(packet), {"sha256": hashlib.sha256(packet).hexdigest(), "bytes": len(packet),
                           "bindings": receipts, "handheld_detonations": handheld_receipts, "tracers": tracer_receipts, "scope": "One source billboard per bound mounted muzzle or explosion. "
                           "Missing effect marker indices are omitted. Billboard playback uses the corresponding projectile origin."}
