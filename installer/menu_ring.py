"""Sample the original Xbox UI scenario's moving Halo backdrop for 32X."""

from collections import Counter
import hashlib
import math
import struct

from . import bitmaps, game_sky, inputs, materials, models, tagrecords, texturebake
from .gameplay import _fields, _one, _source


WIDTH, HEIGHT, STEP = 80, 56, 10
NODE = struct.Struct('<4H3I')
NIL = 0xFFFFFFFF


def _raw(record, name):
    return bytes.fromhex(next(field['source_bytes_hex'] for field in record if field['name'] == name))


def _name(record):
    return _raw(record, 'name').split(b'\0', 1)[0].decode('ascii')


def _blob(document, fields, name, limit):
    size, _, _, pointer, _ = struct.unpack('<5I', _raw(fields, name))
    if not 0 < size <= limit:
        raise inputs.InputError('Xbox menu script data exceeds its bounded extent')
    return document.read_tag(pointer, size)


def _track(document, scenario):
    fields = _fields(scenario.fields)
    script = next((row for row in fields['scripts'] if _name(row) == 'ring_loop'), None)
    if script is None:
        raise inputs.InputError('Xbox UI has no original ring_loop script')
    nodes = _blob(document, scenario.fields, 'script syntax data', 1 << 20)
    strings = _blob(document, scenario.fields, 'script string data', 1 << 16)
    header = 56
    if len(nodes) < header or (len(nodes) - header) % NODE.size or not nodes.startswith(b'script node\0'):
        raise inputs.InputError('Xbox menu script node table has an unexpected layout')

    def node(reference):
        index = reference & 0xFFFF
        if reference == NIL or header + (index + 1) * NODE.size > len(nodes):
            raise inputs.InputError('Xbox menu script node reference is out of range')
        row = NODE.unpack_from(nodes, header + index * NODE.size)
        if row[0] != reference >> 16:
            raise inputs.InputError('Xbox menu script node identity differs')
        return row

    def symbol(row):
        start = row[5]
        end = strings.find(b'\0', start, start + 48)
        if end < start or not strings[start:end].isascii():
            raise inputs.InputError('Xbox menu script symbol is out of range')
        return strings[start:end].decode('ascii')

    begin = node(node(_one(_fields(script), 'root expression index'))[6])
    if symbol(begin) != 'begin':
        raise inputs.InputError('Xbox menu script must begin with a command list')
    cameras = fields['cutscene camera points']
    current = begin[4]
    commands = []
    while current != NIL:
        if len(commands) >= 32:
            raise inputs.InputError('Xbox menu camera script exceeds the track bound')
        move = node(current)
        function = node(move[6])
        camera = node(function[4])
        duration = node(camera[4])
        pause = node(move[4])
        sleep = node(pause[6])
        dwell = node(sleep[4])
        index, ticks, wait = camera[6], duration[6] & 0xFFFF, dwell[6] & 0xFFFF
        if (symbol(function) != 'camera_set' or symbol(sleep) != 'sleep' or
                duration[4] != NIL or dwell[4] != NIL or index >= len(cameras) or
                not 0 < wait <= ticks <= 1800 or symbol(camera) != _name(cameras[index])):
            raise inputs.InputError('Xbox menu ring script has an unsupported command or camera')
        f = _fields(cameras[index])
        commands.append((_name(cameras[index]), (*f['position'], *f['orientation'], _one(f, 'field of view')),
                         ticks, wait))
        current = pause[4]
    if not commands or sum(wait for _, _, _, wait in commands) > 4096:
        raise inputs.InputError('Xbox menu ring loop duration exceeds its target budget')
    return commands, hashlib.sha256(nodes).hexdigest(), hashlib.sha256(strings).hexdigest()


def _interpolate(a, b, fraction):
    delta = [right - left for left, right in zip(a, b, strict=True)]
    for i in range(3, 6):
        delta[i] = (delta[i] + math.pi) % math.tau - math.pi
    return tuple(a[i] + delta[i] * fraction for i in range(7))


def _basis(yaw, pitch, roll):
    # Scenario angles rotate the world axes into the object's local frame.
    # Reorder the forward/left/up transform as screen right/up/forward.
    cy, sy = math.cos(yaw), math.sin(yaw)
    cp, sp = math.cos(pitch), math.sin(pitch)
    cr, sr = math.cos(roll), math.sin(roll)
    right = (sy * cp, -sy * sp * sr - cy * cr, sy * sp * cr - cy * sr)
    up = (-sp, -cp * sr, cp * cr)
    forward = (cy * cp, sy * cr - cy * sp * sr, cy * sp * cr + sy * sr)
    return right, up, forward


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _space_pixel(cube, ray):
    x, y, z = ray
    ax, ay, az = abs(x), abs(y), abs(z)
    if ax >= ay and ax >= az:
        face = int(x < 0)
    elif ay >= az:
        face = 2 + int(y < 0)
    else:
        face = 4 + int(z < 0)
    u, v, depth = (game_sky._axis(ray, axis) for axis in game_sky.CUBE[face])
    size = game_sky.SIZE
    ix = min(size - 1, int((u / depth + 1) * size / 2))
    iy = min(size - 1, int((v / depth + 1) * size / 2))
    return cube[(face * size + iy) * size + ix] or 0


def _model(document, datum, schemas, external, planes, cancelled):
    model = models.decode_model(document, datum, schemas, cancelled)
    fields = _fields(model.metadata.fields)
    selected = {_one(_fields(_fields(row)['permutations'][0]), 'super high') for row in fields['regions']
                if _fields(row)['permutations']}
    parts = tuple(part for part in model.parts if part.geometry in selected)
    bound, receipts = [], []
    for row in fields['shaders']:
        ref = _fields(row)['shader']
        shader = materials.read_shader(document, ref['datum'], schemas, cancelled)
        sf = _fields(shader.fields)
        if shader.group != 'soso':
            layer, receipt = game_sky._static_shader(document, ref['datum'], schemas, external, planes,
                                                     cancelled, blends=(0, 1, 3))
        else:
            bitmap = sf['base map']
            image = bitmaps.decode_plane(document, bitmaps.records(document, bitmap['datum'], schemas, cancelled)[0],
                                         external=external, cancelled=cancelled)
            stage = game_sky.Stage(image['width'], image['height'], image['rgba'], (1, 1, 0, 0), 0, 0,
                                   False, False, False)
            layer = game_sky.Material((stage,), 0)
            receipt = {'shader': _source(shader), 'bitmap': bitmap, 'source_sha256': image['source_sha256'],
                       'scope': 'Source model base texture. Reflection and detail passes are outside this bake.'}
        bound.append(layer)
        receipts.append(receipt)
    return parts, bound, (_one(fields, 'base map u scale'), _one(fields, 'base map v scale')), {
        'model': _source(model.metadata), 'shaders': receipts,
        'parts': [part.summary() for part in parts],
    }


def _scene(document, scenario, schemas, external, cancelled):
    fields = _fields(scenario.fields)
    rows, palette = fields['scenery'], fields['scenery palette']
    if len(rows) != 1 or len(palette) != 1:
        raise inputs.InputError('Xbox UI scenery does not match its single ring placement')
    row = _fields(rows[0])
    ref = _fields(palette[_one(row, 'type')])['name']
    scenery = tagrecords.read_tag(document, ref['datum'], schemas, cancelled)
    if scenery.path != r'scenery\halo\halo':
        raise inputs.InputError('Xbox UI scenery does not bind the original Halo ring')
    planes = {}
    ring = _model(document, _fields(scenery.fields)['model']['datum'], schemas, external, planes, cancelled)
    right, up, forward = _basis(*row['rotation'])
    transformed = []
    for part in ring[0]:
        points = tuple(tuple(row['position'][i] + p[0] * forward[i] - p[1] * right[i] + p[2] * up[i]
                             for i in range(3)) for p in part.positions)
        transformed.append((part.shader, points, part.texture_uv, part.triangles()))
    sky, = tuple(game_sky._sky_tags(document, schemas))
    sky_tag = tagrecords.read_tag(document, sky.datum, schemas, cancelled)
    model = _model(document, _fields(sky_tag.fields)['model']['datum'], schemas, external, planes, cancelled)
    cube, _ = game_sky._render_cube(*model[:3], cancelled)
    return transformed, ring[1], ring[2], cube, {
        'scenery': _source(scenery), 'position': row['position'], 'rotation': row['rotation'],
        'ring': ring[3], 'sky': _source(sky_tag), 'space': model[3],
    }


def _render(scene, pose):
    parts, shaders, uv_scale, cube, _ = scene
    right, up, forward = _basis(*pose[3:6])
    tan_x = 0.85 * math.tan(pose[6] / 2)
    tan_y = 0.75 * tan_x
    tan_x *= WIDTH / (HEIGHT * 4 / 3)
    layers = {}
    planes = (lambda v: v[2] - 0.01, lambda v: v[2] - v[0], lambda v: v[2] + v[0],
              lambda v: v[2] - v[1], lambda v: v[2] + v[1])
    for shader, points, uvs, triangles in parts:
        if shader < 0 or not shaders[shader]:
            continue
        layer = layers.setdefault(shader, [None] * (WIDTH * HEIGHT))
        vertices = []
        for p, uv in zip(points, uvs, strict=True):
            delta = tuple(p[i] - pose[i] for i in range(3))
            vertices.append((_dot(delta, right) / tan_x, -_dot(delta, up) / tan_y, _dot(delta, forward),
                             uv[0] * uv_scale[0], uv[1] * uv_scale[1]))
        for a, b, c in triangles:
            if a == b or a == c or b == c:
                continue
            polygon = [vertices[a], vertices[b], vertices[c]]
            for plane in planes:
                polygon = game_sky._clip(polygon, plane)
                if len(polygon) < 3:
                    break
            for i in range(1, len(polygon) - 1):
                game_sky._draw_triangle(layer, (polygon[0], polygon[i], polygon[i + 1]), shaders[shader], WIDTH, HEIGHT)
    pixels = []
    for y in range(HEIGHT):
        dy = tan_y * (1 - (2 * y + 1) / HEIGHT)
        for x in range(WIDTH):
            dx = tan_x * ((2 * x + 1) / WIDTH - 1)
            index = y * WIDTH + x
            samples = sorted((layer[index][0], shader, layer[index][1]) for shader, layer in layers.items()
                             if layer[index])
            ray = tuple(forward[i] + dx * right[i] + dy * up[i] for i in range(3))
            color = tuple(value * 255 // 31 for value in texturebake._channels(_space_pixel(cube, ray)))
            for _, shader, rgba in samples:
                if shaders[shader].blend == 1:
                    color = tuple((rgba[i] * color[i] + 127) // 255 for i in range(3))
                else:
                    alpha = rgba[3]
                    color = tuple((rgba[i] * alpha + color[i] * (255 - alpha) + 127) // 255 for i in range(3))
            pixels.append(texturebake._word(*color))
    return pixels


def _encode(pixels, remap):
    indexed = bytes((remap[a] << 4) | remap[b] for a, b in zip(pixels[::2], pixels[1::2], strict=True))
    output = bytearray()
    start = 0
    while start < len(indexed):
        end = start + 1
        while end < min(len(indexed), start + 128) and indexed[end] == indexed[start]:
            end += 1
        if end - start >= 3:
            output.extend((128 | (end - start - 1), indexed[start]))
        else:
            while end < min(len(indexed), start + 128) and not (
                    end + 2 < len(indexed) and indexed[end] == indexed[end + 1] == indexed[end + 2]):
                end += 1
            output.append(end - start - 1)
            output.extend(indexed[start:end])
        start = end
    return output


def bake(document, schemas, external, cancelled, *, preview_frames=0):
    scenario = tagrecords.read_tag(document, document.scenario_datum, schemas, cancelled)
    commands, node_hash, string_hash = _track(document, scenario)
    scene = _scene(document, scenario, schemas, external, cancelled)
    entry_name, entry, _, _ = commands[0]
    if entry_name != 'uicam':
        raise inputs.InputError('Xbox menu ring has no expected entry camera')
    start = entry
    frames, time = [], 0
    # Append an entry-camera segment so the baked repeat has no jump cut.
    close_ticks = commands[0][3]
    for _, target, ticks, wait in (*commands, (entry_name, entry, close_ticks, close_ticks)):
        for offset in range((-time) % STEP, wait, STEP):
            inputs._check_cancel(cancelled)
            frames.append(_render(scene, _interpolate(start, target, offset / ticks)))
            if preview_frames and len(frames) == preview_frames:
                return frames
        start = _interpolate(start, target, wait / ticks)
        time += wait
    histogram = Counter(pixel for frame in frames for pixel in frame)
    palette = texturebake._palette(histogram, (), 16)
    colors = tuple(map(texturebake._channels, palette))
    remap = {word: min(range(len(colors)), key=lambda i: sum((a - b) ** 2
                   for a, b in zip(colors[i], texturebake._channels(word)))) for word in histogram}
    directory, body = [], bytearray()
    header_bytes = 52 + 4 * (len(frames) + 1)
    for frame in frames:
        directory.append(header_bytes + len(body))
        body.extend(_encode(frame, remap))
    directory.append(header_bytes + len(body))
    size = directory[-1]
    if size > 0x80000:
        raise inputs.InputError('Xbox menu ring clip exceeds one 512 KiB page')
    palette = (*palette, *(0 for _ in range(16 - len(palette))))
    packet = (struct.pack('>4s4I16H', b'MRG1', size, len(frames), STEP, time, *palette) +
              struct.pack(f'>{len(directory)}I', *directory) + body)
    return bytes(packet), {'sha256': hashlib.sha256(packet).hexdigest(), 'source': _source(scenario),
                           'script_sha256': node_hash, 'strings_sha256': string_hash, 'camera_commands': commands,
                           'entry_camera': entry_name, 'entry_pose': entry, 'repeat_return_ticks': close_ticks,
                           'projection': 'Original 4:3 camera with adjusted field of view, cropped to the 32X viewport',
                           'scene': scene[4], 'frames': len(frames), 'source_ticks': time, 'step': STEP,
                           'scope': 'Source ring and space start at uicam and follow the ring_loop camera commands. '
                                    'The final segment returns to uicam for a continuous repeat. Camera easing, '
                                    '32X color reduction and model shading are adaptations.'}
