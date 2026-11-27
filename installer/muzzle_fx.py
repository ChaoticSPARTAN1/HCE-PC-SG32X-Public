"""Cook small first-person flash overlays from the original effects and weapon markers."""

from collections import Counter
import hashlib
import math
import struct

from . import inputs, texturebake
from .gameplay_poses import NEAR


TICKS = 3
WIDTH, HEIGHT = 80, 56
FOCAL = WIDTH / (2 * math.tan(math.radians(35)))
BLEND_BYTES = 12 + 16 * 256


def _mean(values):
    return sum(values) / len(values)


def _flash_layers(effect, nodes, alias, sequences):
    elapsed = 0.0
    for event in effect['events']:
        elapsed += _mean(event['delay bounds'])
        if elapsed >= TICKS / 30:
            break
        for particle in event['particles']:
            source = particle['particle type']
            location = particle['location'][0]
            if (location < 0 or particle['create'][0] == 2 or particle['create in'][0] not in (0, 1) or
                    not max(particle['count']) or 'flash' not in source['path'].split('\\')[-1]):
                continue
            part = nodes[alias, source['datum']]
            binding = part['sprite_bindings'][0]
            settings = binding['source_settings']
            if settings['framebuffer blend function'][0] != 3:
                continue
            for index in binding.get('sequences', ())[:settings['initial sequence count'][0]]:
                sequence = sequences[index]
                frames = sorted((row for row in sequence['frames'] + sequence.get('early_frames', [])
                                 if 'rgba_offset' in row), key=lambda row: row['source_frame'])
                if frames:
                    yield effect['locations'][location], elapsed, particle, part['record'], sequence, frames, settings
                    break
        elapsed += _mean(event['duration bounds'])



def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _unit(vector):
    length = math.sqrt(_dot(vector, vector))
    return tuple(v / length for v in vector) if length > 1e-12 else None


def _project_layer(image, marker, particle, frame, settings, position, *, normalized_age=0.0):
    from PIL import Image

    orientation = settings['orientation'][0]
    horizontal, vertical = (0.0, -1.0, 0.0), (0.0, 0.0, -1.0)
    if orientation:
        direction = tuple(_dot(row, particle['relative direction vector']) for row in marker['basis'])
        direction = _unit(direction)
        if direction is None:
            return None
        if orientation == 1:
            horizontal = direction
            vertical = _unit(_cross(horizontal, position))
            if vertical is None:
                return None
        elif orientation == 2:
            horizontal = _unit(_cross(position, direction))
            if horizontal is None:
                horizontal = _unit(_cross((0.0, 0.0, 1.0), direction))
            if horizontal is None:
                return None
            vertical = _cross(direction, horizontal)
        else:
            raise inputs.InputError('Muzzle particle orientation is unsupported')

    uv = frame['source_uv']
    registration = frame.get('source_registration_point')
    if uv is None or registration is None:
        raise inputs.InputError('Muzzle sprite requires its source rectangle and registration point')
    uv_width, uv_height = uv[2] - uv[0], uv[3] - uv[1]
    left, top, right, bottom = frame['source_rectangle']
    source_width, source_height = right - left, bottom - top
    if min(uv_width, uv_height, source_width, source_height) <= 0 or not all(math.isfinite(v) for v in registration):
        raise inputs.InputError('Muzzle sprite has invalid source registration')
    pivot = registration[0] / uv_width, registration[1] / uv_height
    animation = settings.get('radius animation', (1.0, 1.0))
    age = max(0.0, min(1.0, normalized_age))
    radius_scale = animation[0] + (animation[1] - animation[0]) * age
    extent = max(2 * _mean(particle['radius']) * radius_scale,
                 settings['minimum size'][0] * position[0] / FOCAL)
    width = extent * source_width / max(source_width, source_height)
    height = extent * source_height / max(source_width, source_height)
    if width <= 0 or height <= 0:
        return None
    origin = tuple(p - x * width * pivot[0] - y * height * pivot[1]
                   for p, x, y in zip(position, horizontal, vertical))
    normal = _cross(horizontal, vertical)
    plane = _dot(normal, origin)
    scale = 4
    focal = FOCAL * scale
    center_x, center_y = WIDTH * scale / 2, HEIGHT * scale / 2

    def ray_plane(vector):
        return (-vector[1] / focal, -vector[2] / focal,
                vector[0] + vector[1] * center_x / focal + vector[2] * center_y / focal)

    denominator = ray_plane(normal)
    if abs(denominator[2]) < 1e-12:
        return None
    coefficients = []
    for axis, size, pixels in ((horizontal, width, image.width), (vertical, height, image.height)):
        ray = ray_plane(axis)
        anchor = _dot(origin, axis)
        coefficients.extend((plane * ray[i] - anchor * denominator[i]) * pixels /
                            (size * denominator[2]) for i in range(3))
    coefficients.extend(v / denominator[2] for v in denominator[:2])
    size = (WIDTH * scale, HEIGHT * scale)
    projected = image.convert('RGB').transform(size, Image.Transform.PERSPECTIVE,
                                             coefficients, resample=Image.Resampling.BICUBIC).convert('RGBA')
    projected.putalpha(image.getchannel('A').transform(size, Image.Transform.PERSPECTIVE,
                                                     coefficients, resample=Image.Resampling.BICUBIC))
    # The inverse plane also exists behind the camera. Keep only forward samples.
    values = []
    for y in range(HEIGHT * scale):
        for x in range(WIDTH * scale):
            divisor = denominator[0] * (x + 0.5) + denominator[1] * (y + 0.5) + denominator[2]
            values.append(255 if abs(divisor) > 1e-12 and plane / divisor >= NEAR else 0)
    mask = Image.frombytes('L', projected.size, bytes(values))
    return Image.composite(projected, Image.new('RGBA', projected.size), mask)


def _draw_layer(canvas, marker, layer, age, atlas):
    from PIL import Image, ImageChops

    _, start, particle, _, _, frames, settings = layer
    seconds = age / 30 - start
    if seconds < 0 or seconds >= _mean(settings['lifespan']):
        return
    once_per_tick = bool(settings.get('flags', (0,))[0] & 8)
    target = int(seconds * (30 if once_per_tick else _mean(settings['animation rate'])))
    if (once_per_tick and not settings.get('looping sequence count', (0,))[0] and
            not settings.get('final sequence count', (0,))[0] and
            target >= layer[4].get('source_frame_count', len(frames))):
        return
    frame = min(frames, key=lambda row: abs(row['source_frame'] - target))
    offset, length = frame['rgba_offset'], frame['rgba_bytes']
    local = particle['relative offset']
    depth, side, up = (p + sum(a * b for a, b in zip(row, local))
                       for p, row in zip(marker['position'], marker['basis']))
    image = Image.frombytes('RGBA', (frame['width'], frame['height']), atlas[offset:offset + length])
    tint = tuple(_mean(pair) for pair in zip(particle['tint lower bound'], particle['tint upper bound']))
    pixels = []
    for r, g, b, alpha in image.get_flattened_data():
        color = tuple(max(0, min(255, round(c * t))) for c, t in zip((r, g, b), tint[1:]))
        pixels.append((*color, alpha))
    image.putdata(pixels)
    projected = _project_layer(image, marker, particle, frame, settings, (depth, side, up),
                               normalized_age=seconds / _mean(settings['lifespan']))
    if projected is not None:
        canvas.paste(ImageChops.add(canvas.convert('RGB'), projected.convert('RGB')))


def pack_muzzle_fx(atlas, effects, poses):
    from PIL import Image

    if hashlib.sha256(atlas).hexdigest() != effects['atlas_sha256']:
        raise inputs.InputError('Muzzle FX input differs from the verified source atlas')
    nodes = {(row['alias'], row['record']['datum']): row for row in effects['records']}
    guns = {row['weapon']: row for row in poses['bindings']}
    frames, bindings, colors = [], [], Counter()
    weapon_colors = {}
    for weapon in effects['weapons']:
        identity, alias = weapon['id'], weapon['alias']
        wcolors = weapon_colors.setdefault(identity, Counter())
        gun = guns.get(identity)
        if not gun or effects['source_cache_sha256'][alias] != gun['cache_sha256']:
            raise inputs.InputError('Muzzle FX and weapon poses require the same verified source cache')
        firing = [b for t in weapon['triggers'] for b in t['bindings'] if b['field'] == 'firing effect']
        for variant, effect in enumerate(firing):
            if variant > 1:
                raise inputs.InputError('Muzzle FX firing variants exceed the runtime bound')
            source = nodes[alias, effect['datum']]['source_emission']
            layers = tuple(_flash_layers(source, nodes, alias, effects['sequences']))
            start = len(frames)
            for clip in gun['clips']:
                if clip['action'] not in (0, 1, 5, 6):
                    continue
                for ordinal, markers in enumerate(clip['marker_frames']):
                    pose = clip['action'] * 16 + ordinal
                    for age in range(TICKS):
                        canvas = Image.new('RGB', (WIDTH * 4, HEIGHT * 4))
                        for layer in layers:
                            marker = next((m for m in markers if m['name'] == layer[0]), None)
                            if marker:
                                _draw_layer(canvas, marker, layer, age, atlas)
                        canvas = canvas.resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS)
                        pixels = []
                        for r, g, b in canvas.get_flattened_data():
                            color = texturebake._word(r, g, b)
                            alpha = 15 if color else 0
                            pixels.append((color, alpha))
                        coverage = Image.frombytes('L', canvas.size, bytes(alpha for _, alpha in pixels))
                        bounds = coverage.getbbox()
                        if not bounds:
                            continue
                        x, y, right, bottom = bounds
                        cropped = [pixel for row in range(y, bottom) for pixel in pixels[row * WIDTH + x:row * WIDTH + right]]
                        for color, alpha in cropped:
                            if alpha:
                                wcolors[color] += alpha
                        key = identity << 16 | pose << 8 | variant << 4 | age
                        frames.append((key, x, y, right - x, bottom - y, cropped))
            bindings.append({'weapon': identity, 'variant': variant, 'effect': effect['path'],
                             'overlays': len(frames) - start, 'sources': [
                                 {'marker': marker, 'source': part, 'sequence': sequence['source'],
                                  'index': sequence['sequence']}
                                 for marker, _, _, part, sequence, _, _ in layers]})
    if not frames or len(frames) > 256:
        raise inputs.InputError('Muzzle FX overlay count exceeds its native bounds')
    # Equalize per-weapon histogram weights so bright green plasma weapons do not starve warm amber flashes.
    for wcolors in weapon_colors.values():
        total = sum(wcolors.values())
        if not total:
            continue
        for color, weight in wcolors.items():
            colors[color] += max(1, (weight * 10000 + total // 2) // total)
    palette = texturebake._palette(colors, (), 16)
    channels = list(map(texturebake._channels, palette))
    remap = {word: min(range(len(palette)),
                       key=lambda i: texturebake._chroma_distance(texturebake._channels(word), channels[i]))
             for word in colors}
    directory, payload = bytearray(), bytearray()
    shared = {}
    start = 44 + 12 * len(frames)
    for key, x, y, width, height, pixels in sorted(frames):
        indices = [remap[color] if alpha else 0 for color, alpha in pixels]
        packed = bytearray()
        for row in range(height):
            values = indices[row * width:(row + 1) * width]
            if width & 1:
                values.append(0)
            packed.extend(a << 4 | b for a, b in zip(values[::2], values[1::2]))
        identity = (width, height, bytes(packed))
        if identity not in shared:
            shared[identity] = start + len(payload)
            payload.extend(packed)
        directory.extend(struct.pack('>I4BI', key, x, y, width, height, shared[identity]))
    if not palette or palette[0] != 0:
        raise inputs.InputError('Additive muzzle palette requires black at index zero')
    packet = struct.pack('>4s2I16H', b'MFX3', start + len(payload) + BLEND_BYTES, len(frames), *palette,
                         *((0,) * (16 - len(palette)))) + directory + payload
    packet += struct.pack('>4sHBBI', b'ADD2', 0, WIDTH, HEIGHT, 0) + bytes(16 * 256)
    if len(packet) > 65536:
        raise inputs.InputError(f'Muzzle FX overlays exceed the fixed ROM budget ({len(packet)} bytes)')
    return packet, {'sha256': hashlib.sha256(packet).hexdigest(), 'bytes': len(packet), 'variants': bindings,
                    'resolution': [WIDTH, HEIGHT], 'unique_payloads': len(shared), 'encoding': 'row-packed 4-bit additive indices',
                    'scope': 'First three 30 Hz ticks of air-compatible first-person additive flashes. One sprite per '
                             'source emitter row. Source plane orientation, sprite proportions and registration are '
                             'projected before downsampling. Mean size and timing, first available source sequence '
                             'approximate source playback. Add-mode RGB layers accumulate with saturation; '
                             'the cartridge binds a destination-dependent RGB555 addition lookup to each map palette. '
                             'Original particle shader modulation beyond the recorded tint remains unverified.'}


def palette_hash(words):
    value = 2166136261
    for word in words:
        for byte in (word >> 8, word & 255):
            value = ((value ^ byte) * 16777619) & 0xffffffff
    return value


def bind_palette(packet, textures, sky, *, pink=False, cancelled=lambda: False):
    """Bind additive light to the exact map palette without a runtime lookup allocation."""
    packed = packet.startswith(b'MFX3')
    if not packed and not packet.startswith(b'MFX2'):
        return packet
    if (len(packet) < 44 + BLEND_BYTES or len(packet) > 65536 or
            struct.unpack_from('>I', packet, 4)[0] != len(packet) or
            packet[-BLEND_BYTES:-BLEND_BYTES + 4] != (b'ADD2' if packed else b'ADD1')):
        raise inputs.InputError('Additive muzzle packet has invalid bounds')
    if not textures or len(textures) < 64 or textures[:4] != b'TXP5':
        raise inputs.InputError('Additive muzzle binding requires a direct texture palette')
    count = struct.unpack_from('>I', textures, 20)[0]
    offset = struct.unpack_from('>I', textures, 28)[0]
    if not 2 <= count <= 252 or offset > len(textures) - 2 * count:
        raise inputs.InputError('Additive muzzle texture palette has invalid bounds')
    words = list(struct.unpack_from(f'>{count}H', textures, offset))
    if sky:
        if len(sky) < 20 or sky[:4] != b'SKY1':
            raise inputs.InputError('Additive muzzle sky palette is invalid')
        first, size = struct.unpack_from('>2I', sky, 12)
        if first != count or size > 253 - count or 20 + 2 * size > len(sky):
            raise inputs.InputError('Additive muzzle sky palette has invalid bounds')
        words.extend(struct.unpack_from(f'>{size}H', sky, 20))
    if any(word & 0x8000 for word in words):
        raise inputs.InputError('Additive muzzle palette is not RGB555')
    if pink:
        words[0] = 0x723f
    rgb = tuple(texturebake._channels(word) for word in words)
    rows = {}
    lookup = bytearray()
    for word in struct.unpack_from('>16H', packet, 12):
        inputs._check_cancel(cancelled)
        if word & 0x8000:
            raise inputs.InputError('Additive muzzle emission is not RGB555')
        if word not in rows:
            row = bytearray(range(256))
            if word:
                light = texturebake._channels(word)
                for index, background in enumerate(rgb):
                    target = tuple(min(31, a + b) for a, b in zip(light, background))
                    row[index] = min(range(len(rgb)), key=lambda j: (
                        texturebake._chroma_distance(target, rgb[j]), j != index, j))
            rows[word] = row
        lookup.extend(rows[word])
    if packed:
        width, height = packet[-BLEND_BYTES + 6:-BLEND_BYTES + 8]
        if not 1 <= width <= 80 or not 1 <= height <= 56:
            raise inputs.InputError('Packed muzzle resolution is outside native bounds')
        binding = struct.pack('>4sHBBI', b'ADD2', len(words), width, height, palette_hash(words))
    else:
        binding = struct.pack('>4s2I', b'ADD1', len(words), palette_hash(words))
    return packet[:-BLEND_BYTES] + binding + lookup
