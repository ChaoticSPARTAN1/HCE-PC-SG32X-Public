"""Render source weapon models attached to the Spartan's authored hand sockets."""

from contextlib import ExitStack
from dataclasses import dataclass, replace
import hashlib
import json
import math
from pathlib import Path
import struct

from . import bitmaps, cache, inputs, layouts, sandbox, world
from .gameplay import _fields, _global_records, _record, _source
from .gameplay_fx import _actor_bindings, _text
from .gameplay_poses import (_block, _channel_reader, _compose, _global_pose, _gun_markers,
                            _inverse_nodes, _name, _posed_vertices)
from .gameplay_sprites import PLAYER, WEAPON, _bind_model, _pack, _pack_dimensions, _render


LOCOMOTION_SLOTS = (('idle', 0), ('move-front', 8), ('move-back', 9), ('move-left', 10), ('move-right', 11))
ACTION_SLOTS = (('fire', 4), ('reload', 0), ('melee', 8))


@dataclass(frozen=True)
class HeldPoseBake:
    banks: dict
    images: tuple
    receipt: dict


def _standing_weapon(actor, label):
    stand = next((unit for unit in actor['units'] if unit['label'] == 'stand'), None)
    if not stand:
        raise inputs.InputError('Source multiplayer Spartan has no standing unit')
    choices = [(weapon_class, kind) for weapon_class in stand['weapon_classes']
               for kind in weapon_class['types'] if kind['label'] == label]
    if len(choices) > 1:
        # The original graph lists a second Needler slot in the rifle class,
        # but only its pistol-class entry has any authored weapon actions.
        choices = [row for row in choices if any(index >= 0 for index in row[1]['animations'])]
    if len(choices) != 1:
        raise inputs.InputError('Source Spartan weapon class is missing or ambiguous: ' + label)
    return choices[0]


def _socket_position(point, matrix):
    return tuple(row[3] + sum(row[j] * point[j] for j in range(3)) for row in matrix)


def _layer_parts(parts, uv_scale, shader_base, transform):
    return tuple(replace(part, shader=part.shader + shader_base if part.shader >= 0 else -1,
                         positions=transform(part),
                         texture_uv=tuple((u * uv_scale[0], v * uv_scale[1]) for u, v in part.texture_uv))
                 for part in parts)


def _overlay_pose(base, overlay, masks):
    result = []
    for node, (original, delta) in enumerate(zip(base, overlay, strict=True)):
        rotation, translation, scale = ((mask >> node) & 1 for mask in masks)
        # Unkeyed overlay channels contain compiled defaults. They are not deltas.
        factor = math.sqrt(sum(value * value for value in delta[0][:3]))
        if rotation and not scale:
            if not factor:
                raise inputs.InputError('Animated overlay rotation has a zero scale default')
            rotation_only = tuple(tuple(value / factor for value in row[:3]) + (0,) for row in delta)
            rotated = _compose(original, rotation_only)
        elif rotation:
            rotated = _compose(original, delta)
        elif scale:
            rotated = tuple(tuple(value * factor for value in row[:3]) + (0,) for row in original)
        else:
            rotated = original
        result.append(tuple(row[:3] + (a[3] + (b[3] if translation else 0),)
                            for row, a, b in zip(rotated, original, delta, strict=True)))
    return result


def _actor_source(document, schemas, external, cancelled, shared):
    _, _, _, fields, _ = _global_records(document, schemas, cancelled)
    ref = fields['model']
    graph = world._dependency(document, fields['animation graph']['datum'], 'antr')
    if graph is None:
        raise inputs.InputError('Source multiplayer Spartan animation graph is missing')
    layout = schemas.layout('ModelAnimations')
    node_layout, nodes = _block(document, graph.address, layout, 'nodes', schemas, 64)
    names = [_name(row[:32]) for row in nodes]
    offset = node_layout.field('parent node index').offset
    parents = [struct.unpack_from('<h', row, offset)[0] for row in nodes]
    if parents and parents[0] == 0 and names[0] == 'bip01 pelvis':
        parents[0] = -1
    anim_layout, animations = _block(document, graph.address, layout, 'animations', schemas, 2048)
    body = _bind_model(document, ref, schemas, external, cancelled, shared)
    inverse, _ = _inverse_nodes(document, ref, schemas, names, cancelled)
    markers = _gun_markers(document, ref, schemas, inverse, cancelled)
    return _actor_bindings(document, schemas, cancelled), parents, anim_layout, animations, body, inverse, markers


def _held_binding(document, path, actor, markers, schemas, external, cancelled, shared):
    weapon = _record(document, path, 'weap', schemas, cancelled)
    label = _text(weapon.fields, 'label')
    weapon_class, weapon_kind = _standing_weapon(actor, label)
    if weapon_class['grip_marker']:
        raise inputs.InputError('Explicit source grip marker needs a verified held-model adapter')
    sockets = [(node, matrix) for marker, node, matrix in markers if marker['name'] == weapon_class['hand_marker']]
    if len(sockets) != 1:
        raise inputs.InputError('Source Spartan right hand marker is missing or ambiguous')
    held = _bind_model(document, _fields(weapon.fields)['model'], schemas, external, cancelled, shared)
    return weapon, label, weapon_class, weapon_kind, sockets[0], held


def bake_held_poses(observations, expected, schemas=None, cancelled=lambda: False, *, idle_only=False):
    """Bake all selected source poses with weapon and body in one depth-tested sprite."""
    schemas = schemas or layouts.LayoutCatalog()
    aliases = tuple(dict.fromkeys(alias for alias, _ in sandbox.WEAPONS))
    observations = {row.file.alias: row for row in observations}
    sprites, receipts, banks = [], [], {}
    with ExitStack() as stack:
        external = stack.enter_context(bitmaps.ResourceSession(observations['pc/bitmaps.map'], expected['pc/bitmaps.map'], cancelled))
        sources = {}
        for alias in aliases:
            document = cache.read_cache(observations[alias], expected[alias], cancelled)
            shared = {}
            sources[alias] = document, shared, _actor_source(document, schemas, external, cancelled, shared)
        for identity, (alias, path) in enumerate(sandbox.WEAPONS):
            document, shared, source = sources[alias]
            actor, parents, layout, animations, body, inverse, markers = source
            weapon, label, weapon_class, weapon_kind, (node, socket), held = _held_binding(
                document, path, actor, markers, schemas, external, cancelled, shared)
            body_parts, body_textures, body_scale, _ = body
            gun_parts, gun_textures, gun_scale, gun_source = held
            textures = body_textures + gun_textures
            actions = [(name, weapon_class['animations'][slot]) for name, slot in LOCOMOTION_SLOTS]
            actions += [(name, weapon_kind['animations'][slot]) for name, slot in ACTION_SLOTS]
            clips, weapon_sprites = [], []
            _, idle_decode, _ = _channel_reader(document, animations[actions[0][1]], layout, len(parents))
            idle = idle_decode(0)
            for action, (name, index) in enumerate(actions):
                if index < 0 or idle_only and action:
                    clips.append({'action': name, 'clip': None, 'source_slot': index,
                                  'status': 'absent in original' if index < 0 else 'omitted from idle preview'})
                    continue
                row = animations[index]
                animation_type = struct.unpack_from('<H', row, layout.field('type').offset)[0]
                clip = {'action': name, 'clip': _name(row[:32]), 'source_slot': index, 'source_type': animation_type}
                try:
                    if animation_type not in (0, 1, 2):
                        raise inputs.InputError('Source clip uses an unsupported animation type')
                    frames, decode, binding = _channel_reader(document, row, layout, len(parents), animation_type=animation_type)
                except inputs.InputError as error:
                    clips.append({**clip, 'unsupported': str(error)})
                    continue
                samples = (0,) if idle_only else tuple(sorted({0, frames // 3, frames * 2 // 3}))
                masks = tuple(struct.unpack_from('<Q', row, layout.field(field).offset)[0] for field in
                              ('node rotation flag data', 'node transform flag data', 'node scale flag data'))
                for ordinal, frame in enumerate(samples):
                    locals_ = decode(frame)
                    if animation_type == 1:
                        locals_ = _overlay_pose(idle, locals_, masks)
                    animated = _global_pose(parents, locals_)
                    transforms = [_compose(animated[joint], bind) for joint, bind in inverse]
                    hand = _compose(animated[node], socket)
                    posed_body = _layer_parts(body_parts, body_scale, 0, lambda part: _posed_vertices(part, transforms))
                    posed_gun = _layer_parts(gun_parts, gun_scale, len(body_textures),
                                            lambda part: tuple(_socket_position(point, hand) for point in part.positions))
                    bound = posed_body + posed_gun, textures, (1, 1), None
                    for direction in range(8):
                        key = action * 24 + ordinal * 8 + direction
                        weapon_sprites.append(_render(bound, PLAYER, identity, key, 32, 48,
                                                      direction * math.tau / 8, 0, 0, cancelled))
                clips.append({**clip, **binding, 'frames': frames, 'samples': samples,
                              'composition': ('base', 'idle plus overlay', 'standalone replacement')[animation_type]})
            if not weapon_sprites or len(weapon_sprites) > 256:
                raise inputs.InputError('Held poses exceed the per-weapon sprite directory')
            packet = _pack(weapon_sprites, row_spans=True)
            dimensions = _pack_dimensions(weapon_sprites)
            banks[identity] = packet, dimensions
            sprites.extend(weapon_sprites)
            receipts.append({'weapon': identity, 'alias': alias, 'cache_sha256': expected[alias], 'weapon_tag': _source(weapon),
                             'label': label, 'weapon_class': weapon_class['name'], 'hand_marker': weapon_class['hand_marker'],
                             'grip_marker': weapon_class['grip_marker'], 'model': gun_source, 'graph': actor['graph'], 'clips': clips,
                             'frames': len(weapon_sprites), 'bytes': len(packet), 'sha256': hashlib.sha256(packet).hexdigest(),
                             'dimensions_sha256': hashlib.sha256(dimensions).hexdigest()})
    if not sprites:
        raise inputs.InputError('No source held-weapon sprites were produced')
    return HeldPoseBake(banks, tuple(sprites), {'frames': len(sprites), 'bytes': sum(row['bytes'] for row in receipts),
                                               'scope': 'Offline source compositing and pose samples. No runtime storage '
                                                        'or movement/action blending is implied.', 'weapons': receipts})


def write_held_poses(bake, output):
    output = Path(output)
    for identity, (sprites, dimensions) in bake.banks.items():
        (output / f'gameplay-held-{identity}.gsp').write_bytes(sprites)
        (output / f'gameplay-held-{identity}.gsd').write_bytes(dimensions)
    receipt = (json.dumps(bake.receipt, indent=2) + '\n').encode('utf-8')
    (output / 'gameplay-held-pose-receipt.json').write_bytes(receipt)
    return hashlib.sha256(receipt).hexdigest()


def bake_held_weapon_layers(observations, expected, actor_poses, cancelled=lambda: False, *, packed_spans=False):
    """Pair compact weapon views with the sockets of the shipped actor animation samples."""
    schemas = layouts.LayoutCatalog()
    by_alias = {row.file.alias: row for row in observations}
    sprites, bindings = [], []
    with bitmaps.ResourceSession(by_alias['pc/bitmaps.map'], expected['pc/bitmaps.map'], cancelled) as external:
        previous = None
        for identity, (alias, path) in enumerate(sandbox.WEAPONS):
            if alias != previous:
                document = cache.read_cache(by_alias[alias], expected[alias], cancelled)
                shared = {}
                actor, parents, layout, animations, _, _, markers = _actor_source(document, schemas, external, cancelled, shared)
                previous = alias
            weapon, label, weapon_class, _, (node, socket), held = _held_binding(
                document, path, actor, markers, schemas, external, cancelled, shared)
            animation = animations[weapon_class['animations'][0]]
            _, decode, clip = _channel_reader(document, animation, layout, len(parents))
            hand = _compose(_global_pose(parents, decode(0))[node], socket)
            local = tuple(row[:3] + (0,) for row in hand)
            parts, textures, scale, model = held
            posed = _layer_parts(parts, scale, 0, lambda part: tuple(_socket_position(point, local) for point in part.positions))
            for direction in range(8):
                sprites.append(_render((posed, textures, (1, 1), None), WEAPON, identity, direction, 24, 18,
                                       direction * math.tau / 8, 0, 0, cancelled))
            bindings.append({'weapon': identity, 'alias': alias, 'label': label, 'class': weapon_class['name'],
                             'source': _source(weapon), 'model': model, 'hand': weapon_class['hand_marker'],
                             'orientation_clip': _name(animation[:32]), 'clip': clip})
    if actor_poses['cache_sha256'] != expected[actor_poses['source_alias']]:
        raise inputs.InputError('Weapon socket table and actor bank have different source caches')
    sockets = bytearray()
    for stance, clip in enumerate(actor_poses['clips']):
        points = clip['right_hand_q16']
        if clip['stance'] != stance or not 1 <= len(points) <= 3 or len(points) != len(clip['sample_indices']):
            raise inputs.InputError('Weapon socket table differs from the actor pose schedule')
        for point in points + [points[-1]] * (3 - len(points)):
            sockets.extend(struct.pack('>3i', *point))
    pixels = _pack(sprites, row_spans=True, packed_spans=packed_spans)
    dimensions = _pack_dimensions(sprites)
    size = 20 + len(sockets) + len(pixels) + len(dimensions)
    packet = struct.pack('>4s4I', b'GHL1', size, len(sockets), len(pixels), len(dimensions)) + sockets + pixels + dimensions
    return packet, {'sha256': hashlib.sha256(packet).hexdigest(), 'bytes': size, 'frames': len(sprites),
                    'actor_schedule_sha256': actor_poses['schedule_sha256'], 'weapons': bindings,
                    'scope': 'Separate source weapon sprites in eight idle orientations. The anchor follows the current '
                             'sampled body clip. World depth is tested at the sprite plane.'}
