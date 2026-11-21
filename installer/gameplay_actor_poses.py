"""Bake source Spartan idle and directional movement frames."""

from contextlib import nullcontext
from dataclasses import dataclass, replace
import hashlib
import json
import math
from pathlib import Path
import struct

from . import bitmaps, cache, inputs, layouts, world
from .gameplay import _fields, _global_records, _source
from .gameplay_poses import _block, _channel_reader, _compose, _global_pose, _gun_markers, _inverse_nodes, _name, _posed_vertices
from .gameplay_sprites import PLAYER, _bind_model, _pack, _pack_dimensions, _render

CLIPS = ("stand rifle idle", "stand pistol idle", "stand rifle move-front", "stand rifle move-back",
         "stand rifle move-left", "stand rifle move-right")
PISTOL_MOVEMENT = ("stand pistol move-front", "stand pistol move-back",
                   "stand pistol move-left", "stand pistol move-right")
COMBAT = ("stand pistol hp fire-1", "stand rifle ar fire-1", "stand pistol hp reload-1", "stand rifle ar reload-1",
          "stand pistol hp melee", "stand rifle ar melee", "stand rifle throw-grenade", "h-kill front gut")


@dataclass(frozen=True)
class ActorPoseBake:
    packet: bytes
    dimensions: bytes
    schedule: bytes
    images: tuple
    receipt: dict


def bake_actor_poses(observations, expected_hashes, schemas=None, cancelled=lambda: False, *, row_spans=True, armor_ramps=None, packed_spans=False, pistol_movement=False, combat=False, edition="xbox"):
    if combat and not pistol_movement:
        raise inputs.InputError("Combat pose IDs require all source movement clips")
    schemas = schemas or layouts.LayoutCatalog()
    aliases = {"xbox": "xbox/beavercreek.map", "pc": "pc/timberland.map"}
    if edition not in aliases:
        raise inputs.InputError("Unknown multiplayer biped source edition")
    alias = aliases[edition]
    selected = {item.file.alias: item for item in observations}
    observation = selected.get(alias)
    if observation is None:
        raise inputs.InputError("Verified multiplayer biped cache required")
    document = cache.read_cache(observation, expected_hashes[alias], cancelled)
    _, _, biped, biped_fields, _ = _global_records(document, schemas, cancelled)
    graph = world._dependency(document, biped_fields["animation graph"]["datum"], "antr")
    if graph is None:
        raise inputs.InputError("Multiplayer biped has no verified animation graph")
    graph_layout = schemas.layout("ModelAnimations")
    node_layout, node_rows = _block(document, graph.address, graph_layout, "nodes", schemas, 64)
    names = [_name(row[:32]) for row in node_rows]
    if not names or len(set(names)) != len(names):
        raise inputs.InputError("Multiplayer biped animation node identities are empty or ambiguous")
    parent_offset = node_layout.field("parent node index").offset
    parents = [struct.unpack_from("<h", row, parent_offset)[0] for row in node_rows]
    raw_root = parents[0]
    if raw_root == 0 and names[0] == "bip01 pelvis":
        parents[0] = -1
    animation_layout, animations = _block(document, graph.address, graph_layout, "animations", schemas, 2048)
    model_ref = biped_fields["model"]
    external = nullcontext() if edition == "xbox" else bitmaps.ResourceSession(
        selected["pc/bitmaps.map"], expected_hashes["pc/bitmaps.map"], cancelled)
    with external as resource:
        parts, textures, uv_scale, binding = _bind_model(document, model_ref, schemas, resource, cancelled, {},
                                                         armor_mask=armor_ramps is not None)
    inverse, error = _inverse_nodes(document, model_ref, schemas, names, cancelled)
    right_hands = [(node, transform) for marker, node, transform in
                   _gun_markers(document, model_ref, schemas, inverse, cancelled) if marker['name'] == 'right hand']
    if len(right_hands) != 1:
        raise inputs.InputError('Expected one source Spartan right-hand socket')
    hand_node, hand_matrix = right_hands[0]
    sprites, clips, rows = [], [], []
    clip_names = CLIPS + (PISTOL_MOVEMENT if pistol_movement else ()) + (COMBAT if combat else ())
    source = {_name(row[:32]): row for row in animations}
    if len(source) != len(animations):
        raise inputs.InputError("Source actor clip names are ambiguous")
    idle_poses = {}
    if combat:
        from .gameplay_held_poses import _overlay_pose

        for idle in CLIPS[:2]:
            _, idle_decode, _ = _channel_reader(document, source[idle], animation_layout, len(names))
            idle_poses[idle] = idle_decode(0)
    for stance, name in enumerate(clip_names):
        inputs._check_cancel(cancelled)
        if name not in source:
            raise inputs.InputError("Expected authored body animation: " + name)
        row = source[name]
        action = stance >= len(CLIPS) + len(PISTOL_MOVEMENT)
        animation_type = struct.unpack_from("<H", row, animation_layout.field("type").offset)[0]
        if animation_type not in ((0, 1, 2) if action else (0,)):
            raise inputs.InputError("Unsupported source body animation type: " + name)
        count, decode, clip = _channel_reader(document, row, animation_layout, len(names), animation_type=animation_type)
        samples = tuple(sorted({0, count // 2, count - 1} if action else {0, count // 3, count * 2 // 3}))
        masks = tuple(struct.unpack_from("<Q", row, animation_layout.field(field).offset)[0] for field in
                      ("node rotation flag data", "node transform flag data", "node scale flag data"))
        idle = "stand pistol idle" if name.startswith("stand pistol") else "stand rifle idle"
        clips.append({"name": name, "stance": stance, "frames": count, "sample_indices": samples,
                      "animation_type": animation_type, "overlay_base": idle if animation_type == 1 else None, **clip})
        sockets = []
        rows.append(struct.pack(">BB4H2x", stance, len(samples), count, *(samples + (0,) * (3 - len(samples)))))
        for ordinal, frame in enumerate(samples):
            locals_ = decode(frame)
            if animation_type == 1:
                locals_ = _overlay_pose(idle_poses[idle], locals_, masks)
            animated = _global_pose(parents, locals_)
            sockets.append(tuple(round(row[3] * 65536) for row in _compose(animated[hand_node], hand_matrix)))
            transforms = [_compose(animated[node], bind) for node, bind in inverse]
            posed_parts = tuple(replace(part, positions=_posed_vertices(part, transforms)) for part in parts)
            for direction in range(8):
                key = ordinal * 8 + direction
                sprites.append(_render((posed_parts, textures, uv_scale, binding), PLAYER, stance, key,
                                       32, 48, direction * math.tau / 8, 0, 0, cancelled))
        clips[-1]['right_hand_q16'] = sockets
    if armor_ramps is not None and not any(sprite.armor and any(sprite.armor) for sprite in sprites):
        raise inputs.InputError("Source Spartan poses have no masked armor pixels")
    palette_sprites = [sprite for sprite in sprites if sprite.identity < len(CLIPS)] if pistol_movement else None
    packet = _pack(sprites, row_spans=row_spans, armor=armor_ramps is not None,
                   packed_spans=packed_spans, palette_sprites=palette_sprites)
    dimensions = _pack_dimensions(sprites)
    ramps = b"" if armor_ramps is None else struct.pack(">54H", *(value for ramp in armor_ramps for value in ramp))
    schedule = struct.pack(">4s3I", b"GAA2" if ramps else b"GAA1", 2 if ramps else 1,
                           16 + 12 * len(rows) + len(ramps), len(rows)) + b"".join(rows) + ramps
    digest = lambda raw: hashlib.sha256(raw).hexdigest()
    return ActorPoseBake(packet, dimensions, schedule, tuple(sprites), {
        "sprite_sha256": digest(packet), "dimensions_sha256": digest(dimensions), "schedule_sha256": digest(schedule),
        "bytes": len(packet), "frames": len(sprites), "source_alias": alias, "armor_ramps": armor_ramps,
        "cache_sha256": expected_hashes[alias], "biped": _source(biped), "model": binding,
        "graph": {"datum": graph.datum, "path": graph.path, "node_records_sha256": digest(b"".join(node_rows)),
                  "source_root_parent": raw_root}, "maximum_bind_error": error, "clips": clips,
        "scope": "Source body clips with sampled bone poses and eight viewing directions per sample. "
                 "Source keyed overlays are combined with the corresponding standing idle. "
                 "Sampled pose sockets support a separate held-weapon layer.",
    })


def write_actor_poses(bake, output):
    output = Path(output)
    (output / "gameplay-actor-poses.gsp").write_bytes(bake.packet)
    (output / "gameplay-actor-poses.gsd").write_bytes(bake.dimensions)
    (output / "gameplay-actor-poses.gaa").write_bytes(bake.schedule)
    (output / "gameplay-actor-pose-receipt.json").write_text(json.dumps(bake.receipt, indent=2) + "\n", encoding="utf-8")
