"""Cook bounded native grenade effect frames from the original FX atlas."""

from collections import Counter
import hashlib
import struct

from . import inputs, texturebake, world_fx


SIZE = 16
LAYERS = (
    ('weapons\\frag grenade\\effects\\explosion med', 0, 'frag flash'),
    ('weapons\\frag grenade\\effects\\explosion med', 1, 'frag smoke'),
    ('weapons\\plasma grenade\\effects\\explosion', 0, 'plasma explosion'),
    ('effects\\particles\\energy\\plasma electric bolts', 0, 'plasma arming'),
)


def pack_grenade_fx(atlas, receipt):
    from PIL import Image

    if hashlib.sha256(atlas).hexdigest() != receipt['atlas_sha256']:
        raise inputs.InputError('Grenade FX input differs from the verified source atlas')
    cooked, colors, bindings = [], Counter(), []
    for path, state, name in LAYERS:
        record = next(row for row in receipt['records'] if row['record']['path'] == path and row['sprite_bindings'])
        binding = record['sprite_bindings'][state]
        sequence = receipt['sequences'][binding['sequences'][0]]
        settings = binding['source_settings']
        duration = settings.get('duration bounds', settings.get('lifespan', (1, 1)))
        if not max(duration):
            duration = settings['transition time bounds']
        ticks = max(1, round(30 * sum(duration) / len(duration)))
        tint = settings.get('color 1', (1, 1, 1, 1))
        additive = settings['framebuffer blend function'][0] == 3
        source = [frame for frame in sequence['frames'] if 'rgba_offset' in frame]
        if not source:
            raise inputs.InputError('Required grenade FX sequence has no decoded frames')
        scale = settings.get('scale')
        # Arming bolts use a capsule-sized display footprint. Particle-system
        # states use the mean of their original world-units-per-pixel bounds.
        rectangle = source[0]['source_rectangle']
        extent = max(rectangle[2] - rectangle[0], rectangle[3] - rectangle[1])
        world_size = round(65536 * (extent * sum(scale) / len(scale) if scale else 0.4))
        frames = []
        for frame in source:
            offset, length = frame['rgba_offset'], frame['rgba_bytes']
            image = Image.frombytes('RGBA', (frame['width'], frame['height']), atlas[offset:offset + length])
            canvas = world_fx.fit_image(image, SIZE, additive=additive)
            pixels = world_fx.pixels(canvas, tint, additive)
            for color, level in pixels:
                if level:
                    colors[color] += level
            frames.append(pixels)
        cooked.append((frames, ticks, world_size, additive))
        bindings.append({'effect': name, 'source': record['record'], 'sequence': sequence['source'],
                         'frame_samples': [frame['source_frame'] for frame in source], 'ticks': ticks,
                         'size_q16': world_size, 'additive': additive,
                         'framebuffer_blend_function': settings['framebuffer blend function'][0]})
    palette = texturebake._palette(colors, (), 16)
    rgb = list(map(texturebake._channels, palette))
    remap = {word: min(range(len(palette)), key=lambda i: sum((a - b) ** 2 for a, b in
             zip(rgb[i], texturebake._channels(word)))) for word in colors}
    directory, payload = bytearray(), bytearray()
    start = 48 + 12 * len(cooked)
    for frames, ticks, size, additive in cooked:
        directory.extend(struct.pack('>4BII', len(frames), ticks, world_fx.ADDITIVE if additive else 0,
                                     0, size, start + len(payload)))
        for frame in frames:
            payload.extend(((remap[color] << 4) | alpha) if alpha else 0 for color, alpha in frame)
    words = (*palette, *((0,) * (16 - len(palette))))
    packet = (struct.pack('>4s3I16H', b'GFX1', start + len(payload), len(cooked), SIZE, *words) +
              directory + payload)
    packet = world_fx.append_blend(packet)
    return bytes(packet), {'sha256': hashlib.sha256(packet).hexdigest(), 'bytes': len(packet), 'layers': bindings,
                           'scope': 'Single billboards sampled from original grenade states. Ordered opacity and '
                                    'palette remapping approximate alpha rendering. Source add uses saturated '
                                    'RGB555 addition bound to the destination map palette.'}
