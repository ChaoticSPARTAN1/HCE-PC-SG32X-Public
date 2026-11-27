"""Pack Needler ammo pose differences against the verified first-person sprite palette."""

import hashlib
import struct

from . import inputs, texturebake


ROUNDS = 20
WEAPON_ID = 4
MAX_AREA = 4096
PINK_RGB555 = 0x723f


def _changes(old, new):
    changes = [index for index, (a, b) in enumerate(zip(old, new)) if a != b]
    encoded = bytearray()
    cursor, i = 0, 0
    while i < len(changes):
        start = last = changes[i]
        i += 1
        while i < len(changes) and changes[i] <= last + 3 and changes[i] < start + 255:
            last = changes[i]
            i += 1
        gap = start - cursor
        while gap > 255:
            encoded.extend((255, 0))
            gap -= 255
        encoded.extend((gap, last - start + 1))
        encoded.extend(new[start:last + 1])
        cursor = last + 1
    return struct.pack('>H', len(encoded)) + encoded


def pack(pose_bank, poses, ammo_poses, *, emissive=False, armor_count=0):
    if not 1 <= len(ammo_poses) <= 19:
        raise inputs.InputError('Needler ammo requires a bounded set of sampled first-person poses')
    colors, = struct.unpack_from('>H', pose_bank, 14)
    palette = [texturebake._channels(word) for word in struct.unpack_from(f'>{colors}H', pose_bank, 24)]
    armor_start = colors - int(emissive) - armor_count
    if armor_start < 2:
        raise inputs.InputError('Needler ammo palette has insufficient base colors')
    remap = {}

    def indexed(sprite):
        rgba = sprite.rgba
        result = bytearray()
        for i in range(0, len(rgba), 4):
            px = i // 4
            if emissive and sprite.emissive and sprite.emissive[px]:
                result.append(colors - 1)
                continue
            if not rgba[i + 3]:
                result.append(0)
                continue
            shade = sprite.armor[px] if armor_count and sprite.armor else 0
            if shade:
                result.append(armor_start + shade - 1)
                continue
            word = texturebake._word(*rgba[i:i + 3])
            if word not in remap:
                rgb = texturebake._channels(word)
                remap[word] = min(range(1, armor_start), key=lambda j: sum((a - b) ** 2 for a, b in zip(rgb, palette[j])))
            result.append(remap[word])
        return result

    directory, payload, bindings = bytearray(), bytearray(), []
    entries = []
    for key, frames in sorted(ammo_poses.items()):
        base = poses[key]
        unmodified = indexed(base)
        variants = [indexed(frame) for frame in frames]
        if len(variants) != ROUNDS + 1:
            raise inputs.InputError('Needler ammo requires 21 source overlays with a bounded changed region')
        differences = {i for variant in variants for i, (a, b) in enumerate(zip(unmodified, variant)) if a != b}
        if not differences:
            continue
        xs, ys = [i % base.width for i in differences], [i // base.width for i in differences]
        x, y, width, height = min(xs), min(ys), max(xs) + 1 - min(xs), max(ys) + 1 - min(ys)
        if width * height > MAX_AREA:
            raise inputs.InputError('Needler ammo overlay exceeds its target scratch bound')
        cropped = [b''.join(variant[row * base.width + x:row * base.width + x + width]
                            for row in range(y, y + height)) for variant in variants]
        encoded = _changes(bytes(width * height), cropped[0]) + b''.join(
            _changes(old, new) for old, new in zip(cropped, cropped[1:]))
        entries.append((key, x, y, width, height, encoded, len(set(cropped))))
    if not entries:
        raise inputs.InputError('Needler ammo requires at least one pose with visible needle changes')
    start = 12 + 12 * len(entries)
    for key, x, y, width, height, encoded, distinct in entries:
        directory.extend(struct.pack('>5B3xI', key, x, y, width, height, start + len(payload)))
        payload.extend(encoded)
        bindings.append({'pose': key, 'rect': [x, y, width, height], 'bytes': len(encoded),
                         'distinct_indexed_frames': distinct})
    packet = struct.pack('>4s2I', b'NLR2' if emissive else b'NLR1', start + len(payload), len(entries)) + directory + payload
    return packet, {'bytes': len(packet), 'sha256': hashlib.sha256(packet).hexdigest(), 'poses': bindings,
                    'emissive_rgb555': PINK_RGB555 if emissive else None}
