"""Measure lossless chart storage alternatives using generated TXP5 bytes."""

import argparse
import hashlib
import json
from pathlib import Path
import struct
import zlib


ROOT = Path(__file__).resolve().parents[1]
MIB = 1 << 20
CHUNK = 16 << 10
MISSING = 0xFFFFFFFF


def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def _lz_chart(data):
    """Encode a single indexed chart with 1..128 literal or 3..130 match tokens."""
    last = {}
    result, literals = bytearray(), bytearray()
    cursor = 0

    def flush():
        if literals:
            result.append(len(literals) - 1)
            result.extend(literals)
            literals.clear()

    while cursor < len(data):
        key = data[cursor:cursor + 3]
        previous = last.get(key, -256)
        distance = cursor - previous
        length = 0
        if len(key) == 3 and 1 <= distance <= 255:
            length = 3
            limit = min(len(data) - cursor, 130)
            while length < limit and data[cursor + length] == data[cursor + length - distance]:
                length += 1
        if length:
            flush()
            result.extend((0x80 | (length - 3), distance))
            end = cursor + length
            while cursor < end:
                last[data[cursor:cursor + 3]] = cursor
                cursor += 1
        else:
            literals.append(data[cursor])
            if len(literals) == 128:
                flush()
            last[key] = cursor
            cursor += 1
    flush()
    return bytes(result)


def _restore_chart(encoded, size):
    result = bytearray()
    cursor = 0
    while cursor < len(encoded):
        code = encoded[cursor]
        cursor += 1
        count = (code & 0x7F) + (3 if code & 0x80 else 1)
        if len(result) + count > size:
            raise ValueError('Chart output exceeds its original size')
        if code & 0x80:
            if cursor >= len(encoded) or not 1 <= encoded[cursor] <= len(result):
                raise ValueError('Invalid chart backreference')
            distance = encoded[cursor]
            cursor += 1
            for _ in range(count):
                result.append(result[-distance])
        else:
            if cursor + count > len(encoded):
                raise ValueError('Truncated chart literal')
            result.extend(encoded[cursor:cursor + count])
            cursor += count
    if len(result) != size:
        raise ValueError('Decoded chart has the wrong size')
    return bytes(result)


def _rom_size(packet_lengths):
    end = 0x20000
    for length in packet_lengths:
        end = ((end + 0xFFFF) & ~0xFFFF) + length
    return (end + 0x1FFFF) & ~0x1FFFF


def _measure_one(folder, row):
    data = (folder / 'textures.bin').read_bytes()
    if _sha256(data) != row['files']['textures.bin']['sha256']:
        raise ValueError('TXP5 identity changed')
    fields = struct.unpack_from('>16I', data)
    magic, version, total, faces, side, _, face_offset, _, pixel_offset, pixels = fields[:10]
    if (magic, version, total, side) != (0x54585035, 1, len(data), 16) or pixels != len(data) - pixel_offset:
        raise ValueError('Expected verified TXP5 with 16x16 charts')
    size = side * side
    original = data[pixel_offset:]
    if len(original) % size:
        raise ValueError('TXP5 pixel section is not chart aligned')
    charts = [original[i:i + size] for i in range(0, len(original), size)]
    unique = tuple(dict.fromkeys(charts))
    indexed = {chart: index for index, chart in enumerate(unique)}
    restored = []
    lz_payload = 0
    raw_charts = 0
    for chart in unique:
        encoded = _lz_chart(chart)
        if len(encoded) >= size:
            restored.append(chart)
            lz_payload += size
            raw_charts += 1
        else:
            result = _restore_chart(encoded, size)
            if result != chart:
                raise ValueError('Chart codec changed a texel')
            restored.append(result)
            lz_payload += len(encoded)
    for face in range(faces):
        offsets = struct.unpack_from('>2I', data, face_offset + face * 20 + 12)
        for offset in offsets:
            if offset == MISSING:
                continue
            start = offset - pixel_offset
            if start < 0 or start % size or start >= len(original):
                raise ValueError('Face references a malformed chart')
            chart = charts[start // size]
            if restored[indexed[chart]] != data[offset:offset + size]:
                raise ValueError('Chart reassignment changed face pixels')

    # Each independent chunk has at most 16 KiB of decompressed output and a raw fallback.
    block_count, block_payload, raw_blocks = 0, 0, 0
    unique_pixels = b''.join(unique)
    for index in range(0, len(unique_pixels), CHUNK):
        block = unique_pixels[index:index + CHUNK]
        codec = zlib.compressobj(level=9, wbits=-15)
        compressed = codec.compress(block) + codec.flush()
        if zlib.decompress(compressed, wbits=-15) != block:
            raise ValueError('Chunk compression changed chart bytes')
        block_payload += min(len(compressed), len(block))
        raw_blocks += len(compressed) >= len(block)
        block_count += 1
    # Hypothetical wrappers reserve a short directory header and 4-byte descriptors.
    variants = {'txp5': len(data), 'dedup_txp5': pixel_offset + len(unique_pixels),
                'dedup_chart_lz': pixel_offset + 16 + len(unique) * 4 + lz_payload,
                'dedup_16k_deflate': pixel_offset + 16 + block_count * 4 + block_payload}
    before = row['files']['world.bin']['bytes']
    after = [row['files'][name]['bytes'] for name in ('world.bvh', 'navigation.ncb', 'spawns.bin')]
    return {'key': row['key'], 'faces': faces, 'original_charts': len(charts), 'unique_charts': len(unique),
            'chart_lz_raw_fallbacks': raw_charts, 'deflate_raw_fallbacks': raw_blocks,
            'chart_lz_max_decoded_bytes': size, 'deflate_max_decoded_bytes': CHUNK,
            'asset_bytes': {key: before + value + sum(after) for key, value in variants.items()},
            'aligned_rom_bytes': {key: _rom_size((before, value, *after)) for key, value in variants.items()},
            'textures_bytes': variants, 'exact_chart_roundtrip': True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--maps', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    maps, output = args.maps.resolve(), args.output.resolve()
    build = ROOT / 'build'
    if not maps.is_relative_to(build) or not output.is_relative_to(build) or output.exists():
        parser.error('Use an ignored map set and a fresh ignored report path')
    manifest_path = maps / 'map-packs.json'
    manifest = json.loads(manifest_path.read_text(encoding='ascii'))
    results = []
    for item in manifest['maps']:
        key = item['key']
        if not isinstance(key, str) or not key.isascii() or not key.isalnum():
            raise ValueError('Invalid map directory key')
        row = _measure_one(maps / key, item)
        results.append(row)
        print(key, row['aligned_rom_bytes'], flush=True)
    summary = {}
    for key in results[0]['textures_bytes']:
        sizes = [r['aligned_rom_bytes'][key] for r in results]
        summary[key] = {'sum_texture_bytes': sum(r['textures_bytes'][key] for r in results),
                        'sum_asset_bytes': sum(r['asset_bytes'][key] for r in results),
                        'sum_per_map_aligned_rom_bytes': sum(sizes), 'largest_map_bytes': max(sizes),
                        'largest_map': results[sizes.index(max(sizes))]['key'],
                        'maps_fit_unbanked': sum(size <= 4 * MIB for size in sizes),
                        'maps_fit_16_mib_before_game_assets': sum(size <= 16 * MIB for size in sizes)}
    result = {'map_set_sha256': _sha256(manifest_path.read_bytes()), 'maps': results, 'summary': summary,
              'scope': 'Lossless storage measurement on generated chart texels. Aligned sizes reserve 128 KiB '
                       'per diagnostic ROM and exclude game assets. Target decode and bank throughput unmeasured.'}
    output.write_text(json.dumps(result, indent=2) + '\n', encoding='ascii')
    print(json.dumps(summary), flush=True)


if __name__ == '__main__':
    main()
