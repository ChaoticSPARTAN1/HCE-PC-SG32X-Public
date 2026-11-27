"""Filter billboard texels and bind additive light to an indexed framebuffer."""

import struct

from . import inputs, muzzle_fx, texturebake


ADDITIVE = 0x80
BLEND_BYTES = 8 + 16 * 256
SHIELD_NOISE_BYTES = 12 + 256


def fit_image(image, side, *, upscale=False, additive=False):
    from PIL import Image

    filtered = image.convert('RGB') if additive else image.copy()
    if upscale:
        ratio = side / max(image.size)
        filtered = filtered.resize(tuple(max(1, round(v * ratio)) for v in image.size), Image.Resampling.LANCZOS)
    else:
        filtered.thumbnail((side, side), Image.Resampling.LANCZOS)
    result = filtered.convert('RGBA')
    if additive:
        result.putalpha(image.getchannel('A').resize(filtered.size, Image.Resampling.LANCZOS))
    canvas = Image.new('RGBA', (side, side))
    canvas.paste(result, ((side - result.width) // 2, (side - result.height) // 2))
    return canvas


def pixels(image, tint, additive):
    """Mode add uses ONE/ONE; source alpha is independent of emitted RGB."""
    result = []
    for red, green, blue, alpha in image.get_flattened_data():
        rgb = tuple(max(0, min(255, round(c * t))) for c, t in zip((red, green, blue), tint[1:], strict=True))
        color = texturebake._word(*rgb)
        level = (15 if color else 0) if additive else max(0, min(15, round(alpha * tint[0] * 15 / 255)))
        result.append((color, level))
    return result


def append_blend(packet):
    """Reserve a per-section table only when a row requests additive light."""
    count = struct.unpack_from('>I', packet, 8)[0]
    if not any(packet[48 + 12 * i + 2] & ADDITIVE for i in range(count)):
        return packet
    result = bytearray(packet)
    result.extend(b'ADD1' + bytes(BLEND_BYTES - 4))
    struct.pack_into('>I', result, 4, len(result))
    return bytes(result)


def _palette(textures, sky, pink):
    if not textures or len(textures) < 64 or textures[:4] != b'TXP5':
        raise inputs.InputError('World FX binding requires a direct texture palette')
    count = struct.unpack_from('>I', textures, 20)[0]
    offset = struct.unpack_from('>I', textures, 28)[0]
    if not 2 <= count <= 252 or offset < 64 or offset > len(textures) - 2 * count:
        raise inputs.InputError('World FX texture palette has invalid bounds')
    words = list(struct.unpack_from(f'>{count}H', textures, offset))
    if sky:
        if len(sky) < 20 or sky[:4] != b'SKY1':
            raise inputs.InputError('World FX sky palette is invalid')
        first, size = struct.unpack_from('>2I', sky, 12)
        if first != count or size > 253 - count or 20 + 2 * size > len(sky):
            raise inputs.InputError('World FX sky palette has invalid bounds')
        words.extend(struct.unpack_from(f'>{size}H', sky, 20))
    if any(word & 0x8000 for word in words):
        raise inputs.InputError('World FX palette is not RGB555')
    if pink:
        words[0] = 0x723f
    return words


def bind_palette(packet, textures, sky, *, pink=False, cancelled=lambda: False):
    """Bind each additive section; retain legacy sections byte for byte."""
    at, result, words, tables, section_index = 0, bytearray(), None, {}, 0
    counts = (4, 16, 3, 3, 3)
    if not packet:
        raise inputs.InputError('World FX packet is empty')
    while at < len(packet):
        inputs._check_cancel(cancelled)
        if packet[at:at + 4] == b'SHN1':
            if not section_index or len(packet) - at != SHIELD_NOISE_BYTES:
                raise inputs.InputError('World FX shield noise section has invalid bounds')
            _, size, width, height, max_level, reserved = struct.unpack_from('>4sI4B', packet, at)
            if (size != SHIELD_NOISE_BYTES or width != 16 or height != 16 or max_level != 15 or
                    reserved or any(value > 15 for value in packet[at + 12:at + size])):
                raise inputs.InputError('World FX shield noise payload has invalid bounds')
            result.extend(packet[at:at + size])
            at += size
            break
        if at > len(packet) - 48:
            raise inputs.InputError('World FX section is truncated')
        magic, size, count, side = struct.unpack_from('>4s3I', packet, at)
        if magic not in (b'GFX1', b'GFX2', b'GFX3', b'GFX4', b'GFX5'):
            raise inputs.InputError('World FX section is unknown')
        version = magic[-1] - ord('1')
        if version != section_index or size < 48 or size > len(packet) - at or count != counts[version]:
            raise inputs.InputError('World FX section has invalid bounds')
        section = packet[at:at + size]
        if any(word & 0x8000 for word in struct.unpack_from('>16H', section, 16)):
            raise inputs.InputError('World FX emission is not RGB555')
        if version == 4:
            if size != 48 + 28 * count or side != 8:
                raise inputs.InputError('World FX tracer section has invalid bounds')
            for index in range(count):
                row = 48 + 28 * index
                x, y, z, length, width, ticks, reserved = struct.unpack_from('>3iIHBB', section, row)
                if (any(not -65536 <= v <= 65536 for v in (x, y, z)) or
                        not 0 < length <= 256 * 65536 or not width or not 1 <= ticks <= 32 or reserved):
                    raise inputs.InputError('World FX tracer row has invalid bounds')
        else:
            expected, additive = 48 + 12 * count, False
            if size < expected or side != 16:
                raise inputs.InputError('World FX layer directory has invalid bounds')
            for index in range(count):
                frames, ticks, mode, reserved, extent, offset = struct.unpack_from('>4BII', section, 48 + 12 * index)
                if version and not any((frames, ticks, mode, reserved, extent, offset)):
                    continue
                if (not 1 <= frames <= 4 or not ticks or reserved or mode & ~0x82 or
                        (not version and mode & 2) or not 0 < extent <= 16 * 65536 or
                        offset != expected or frames * 256 > size - expected):
                    raise inputs.InputError('World FX layer has invalid bounds')
                expected += frames * 256
                additive |= bool(mode & ADDITIVE)
            if additive:
                if size - expected != BLEND_BYTES or section[expected:expected + 4] != b'ADD1':
                    raise inputs.InputError('World FX additive table has invalid bounds')
                if words is None:
                    words = _palette(textures, sky, pink)
                source = section[16:48]
                if source not in tables:
                    rows = bytearray()
                    rgb = tuple(texturebake._channels(word) for word in words)
                    for light_word in struct.unpack('>16H', source):
                        inputs._check_cancel(cancelled)
                        if light_word & 0x8000:
                            raise inputs.InputError('World FX emission is not RGB555')
                        row = bytearray(range(256))
                        if light_word:
                            light = texturebake._channels(light_word)
                            for index, background in enumerate(rgb):
                                target = tuple(min(31, a + b) for a, b in zip(light, background))
                                row[index] = min(range(len(rgb)), key=lambda j: (
                                    sum((a - b) ** 2 for a, b in zip(target, rgb[j])), j != index, j))
                        rows.extend(row)
                    signature = muzzle_fx.palette_hash(struct.unpack('>16H', source) + tuple(words))
                    tables[source] = b'ADD1' + struct.pack('>I', signature) + rows
                section = section[:expected] + tables[source]
            elif expected != size:
                raise inputs.InputError('World FX section has trailing bytes')
        result.extend(section)
        at += size
        section_index += 1
    return bytes(result)
