"""Cook small first-person flash overlays from the original effects and weapon markers."""

from collections import Counter
import hashlib
import math
import struct

from . import inputs, texturebake
from .gameplay_poses import NEAR


TICKS = 3
WIDTH, HEIGHT = 30, 21
FOCAL = WIDTH / (2 * math.tan(math.radians(35)))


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
                frames = [row for row in sequence['frames'] if 'rgba_offset' in row]
                if frames:
                    yield effect['locations'][location], elapsed, particle, part['record'], sequence, frames, settings
                    break
        elapsed += _mean(event['duration bounds'])


def _draw_layer(canvas, marker, layer, age, atlas):
    from PIL import Image

    _, start, particle, _, _, frames, settings = layer
    seconds = age / 30 - start
    if seconds < 0 or seconds >= _mean(settings['lifespan']):
        return
    target = int(seconds * _mean(settings['animation rate']))
    frame = min(frames, key=lambda row: abs(row['source_frame'] - target))
    offset, length = frame['rgba_offset'], frame['rgba_bytes']
    local = particle['relative offset']
    depth, side, up = (p + sum(a * b for a, b in zip(row, local))
                       for p, row in zip(marker['position'], marker['basis']))
    if depth < NEAR:
        return
    diameter = max(settings['minimum size'][0], 2 * _mean(particle['radius']) * FOCAL / depth)
    diameter = min(512, max(1, round(diameter)))
    image = Image.frombytes('RGBA', (frame['width'], frame['height']), atlas[offset:offset + length])
    ratio = diameter / max(image.size)
    image = image.resize(tuple(max(1, round(d * ratio)) for d in image.size), Image.Resampling.LANCZOS)
    tint = tuple(_mean(pair) for pair in zip(particle['tint lower bound'], particle['tint upper bound']))
    pixels = []
    for r, g, b, alpha in image.get_flattened_data():
        color = tuple(max(0, min(255, round(c * t))) for c, t in zip((r, g, b), tint[1:]))
        opacity = max(0, min(255, round(alpha * tint[0] * max(color) / 255)))
        pixels.append((*color, opacity))
    image.putdata(pixels)
    x = round((WIDTH - image.width) / 2 - side * FOCAL / depth)
    y = round((HEIGHT - image.height) / 2 - up * FOCAL / depth)
    canvas.alpha_composite(image, (x, y))


def pack_muzzle_fx(atlas, effects, poses):
    from PIL import Image

    if hashlib.sha256(atlas).hexdigest() != effects['atlas_sha256']:
        raise inputs.InputError('Muzzle FX input differs from the verified source atlas')
    nodes = {(row['alias'], row['record']['datum']): row for row in effects['records']}
    guns = {row['weapon']: row for row in poses['bindings']}
    frames, bindings, colors = [], [], Counter()
    for weapon in effects['weapons']:
        identity, alias = weapon['id'], weapon['alias']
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
                        canvas = Image.new('RGBA', (WIDTH, HEIGHT))
                        for layer in layers:
                            marker = next((m for m in markers if m['name'] == layer[0]), None)
                            if marker:
                                _draw_layer(canvas, marker, layer, age, atlas)
                        pixels = []
                        for r, g, b, opacity in canvas.get_flattened_data():
                            alpha = round(opacity * 15 / 255)
                            color = texturebake._word(r, g, b)
                            pixels.append((color, alpha))
                        coverage = Image.frombytes('L', canvas.size, bytes(alpha for _, alpha in pixels))
                        bounds = coverage.getbbox()
                        if not bounds:
                            continue
                        x, y, right, bottom = bounds
                        cropped = [pixel for row in range(y, bottom) for pixel in pixels[row * WIDTH + x:row * WIDTH + right]]
                        for color, alpha in cropped:
                            if alpha:
                                colors[color] += alpha
                        key = identity << 16 | pose << 8 | variant << 4 | age
                        frames.append((key, x, y, right - x, bottom - y, cropped))
            bindings.append({'weapon': identity, 'variant': variant, 'effect': effect['path'],
                             'overlays': len(frames) - start, 'sources': [
                                 {'marker': marker, 'source': part, 'sequence': sequence['source'],
                                  'index': sequence['sequence']}
                                 for marker, _, _, part, sequence, _, _ in layers]})
    if not frames or len(frames) > 256:
        raise inputs.InputError('Muzzle FX overlay count exceeds its native bounds')
    palette = texturebake._palette(colors, (), 16)
    channels = list(map(texturebake._channels, palette))
    remap = {word: min(range(len(palette)), key=lambda i: math.dist(channels[i], texturebake._channels(word)))
             for word in colors}
    directory, payload = bytearray(), bytearray()
    start = 44 + 12 * len(frames)
    for key, x, y, width, height, pixels in sorted(frames):
        directory.extend(struct.pack('>I4BI', key, x, y, width, height, start + len(payload)))
        payload.extend((remap[color] << 4 | alpha) if alpha else 0 for color, alpha in pixels)
    packet = struct.pack('>4s2I16H', b'MFX1', start + len(payload), len(frames), *palette,
                         *((0,) * (16 - len(palette)))) + directory + payload
    if len(packet) > 65536:
        raise inputs.InputError(f'Muzzle FX overlays exceed the fixed ROM budget ({len(packet)} bytes)')
    return packet, {'sha256': hashlib.sha256(packet).hexdigest(), 'bytes': len(packet), 'variants': bindings,
                    'scope': 'First three 30 Hz ticks of air-compatible first-person additive flashes. One sprite per '
                             'source emitter row. Mean size and timing, first available source sequence, billboard '
                             'orientation and ordered opacity approximate source playback.'}
