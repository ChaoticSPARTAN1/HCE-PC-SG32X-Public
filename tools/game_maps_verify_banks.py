"""Check exact TXP5 chart bytes and BTX1 indexing through the native reader."""

import argparse
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from installer.game_banks import FIXED_BYTES, MISSING, PAGE_BYTES, assemble_banked_rom, bank_textures
from tools.game_maps_verify import _require, _sha256


class Textures(C.Structure):
    _fields_ = [('data', C.c_void_p)] + [(name, C.c_uint32) for name in (
        'bytes', 'faces', 'size', 'palette', 'palette_offset', 'chart_bytes')]


class Chart(C.Structure):
    _fields_ = [('offset', C.c_uint32)] + [(name, C.c_uint8) for name in (
        'page', 'flat_index', 'masked', 'present')]


def _native_reader(compiler, output):
    source = ROOT / 'runtime/game_banks/banks.c'
    library = output / ('banks.dll' if os.name == 'nt' else 'banks.so')
    flags = [] if os.name == 'nt' else ['-fPIC']
    env = dict(os.environ)
    env['PATH'] = str(compiler.parent) + os.pathsep + env.get('PATH', '')
    subprocess.run([str(compiler), '-shared', *flags, '-std=c11', '-O2', '-Wall', '-Wextra',
                    '-Werror', str(source), '-o', str(library)], env=env, check=True)
    dll = C.CDLL(str(library))
    dll.game_banked_textures_open.argtypes = [C.c_void_p, C.c_uint32, C.c_uint32, C.c_uint32,
                                              C.POINTER(Textures)]
    dll.game_banked_texture_palette.argtypes = [C.POINTER(Textures), C.c_uint, C.POINTER(C.c_uint16)]
    dll.game_banked_texture_face.argtypes = [C.POINTER(Textures), C.c_uint, C.c_uint, C.POINTER(Chart)]
    return dll


def _verify(dll, packet, key):
    texture = bank_textures(packet)
    _, _, _, faces, size, palette, face_offset, palette_offset, pixel_offset, pixels = \
        struct.unpack_from('>10I', packet)
    image = assemble_banked_rom(b'', texture)
    _require(image[FIXED_BYTES:FIXED_BYTES + pixels] == packet[pixel_offset:],
             f'{key}: assembled source chart bytes changed')
    native, chart, color = Textures(), Chart(), C.c_uint16()
    _require(dll.game_banked_textures_open(texture.directory, len(texture.directory), len(image), faces,
                                           C.byref(native)) == 1, f'{key}: BTX1 open failed')
    _require((native.size, native.palette, native.chart_bytes) == (size, palette, pixels),
             f'{key}: BTX1 chart layout changed')
    for i in range(palette):
        valid = dll.game_banked_texture_palette(C.byref(native), i, C.byref(color))
        _require(valid and color.value == struct.unpack_from('>H', packet, palette_offset + 2 * i)[0],
                 f'{key}: palette entry {i} changed')
    count = 0
    for face, row in enumerate(struct.iter_unpack('>5I', packet[face_offset:palette_offset])):
        _, flags, flat, base, baked = row
        for mode, source_offset in enumerate((MISSING, base, baked)):
            valid = dll.game_banked_texture_face(C.byref(native), face, mode, C.byref(chart))
            _require(valid and (chart.masked, chart.flat_index, bool(chart.present)) ==
                     (flags, flat, source_offset != MISSING), f'{key}: face {face} metadata changed')
            if chart.present:
                offset = chart.page * PAGE_BYTES + chart.offset
                _require(chart.offset + size * size <= PAGE_BYTES and
                         offset == FIXED_BYTES + source_offset - pixel_offset and
                         image[offset:offset + size * size] == packet[source_offset:source_offset + size * size],
                         f'{key}: face {face} chart bytes changed')
                count += 1
    broken = bytearray(texture.directory)
    struct.pack_into('>H', broken, 66, pixels // (size * size))
    _require(not dll.game_banked_textures_open(bytes(broken), len(broken), len(image), faces,
                                              C.byref(native)), f'{key}: out-of-range chart accepted')
    return {'key': key, 'faces': faces, 'charted_face_modes': count, 'chart_bytes': pixels,
            'directory_bytes': len(texture.directory), 'txp5_sha256': texture.original_sha256,
            'btx1_sha256': hashlib.sha256(texture.directory).hexdigest(),
            'chart_sha256': hashlib.sha256(texture.charts).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--maps', type=Path, required=True)
    parser.add_argument('--cc', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    maps, compiler, output = args.maps.resolve(), args.cc.resolve(), args.output.resolve()
    build = ROOT / 'build'
    if not maps.is_relative_to(build) or not output.is_relative_to(build) or output.exists():
        parser.error('Map set and fresh verification output must be under the ignored build folder')
    output.mkdir(parents=True)
    manifest_path = maps / 'map-packs.json'
    manifest = json.loads(manifest_path.read_text(encoding='ascii'))
    dll = _native_reader(compiler, output)
    results = []
    for item in manifest['maps']:
        key = item['key']
        _require(isinstance(key, str) and key.isascii() and key.isalnum(), 'Invalid map directory key')
        folder = maps / key
        receipt_path = folder / 'map-receipt.json'
        _require(_sha256(receipt_path) == item['receipt_sha256'], f'{key}: map receipt identity changed')
        receipt = json.loads(receipt_path.read_text(encoding='ascii'))
        packet = (folder / 'textures.bin').read_bytes()
        identity = receipt['files']['textures.bin']
        _require(len(packet) == identity['bytes'] and hashlib.sha256(packet).hexdigest() == identity['sha256'],
                 f'{key}: TXP5 identity changed')
        results.append(_verify(dll, packet, key))
    summary = {'map_set_sha256': _sha256(manifest_path), 'maps': results,
               'faces': sum(row['faces'] for row in results),
               'charted_face_modes': sum(row['charted_face_modes'] for row in results),
               'exact_chart_bytes': sum(row['chart_bytes'] for row in results),
               'scope': 'Host C BTX1 reader, source TXP5 palette and chart bytes, malformed reference rejection'}
    (output / 'btx1-native-validation.json').write_text(json.dumps(summary, indent=2) + '\n', encoding='ascii')
    print(json.dumps({key: value for key, value in summary.items() if key != 'maps'}))


if __name__ == '__main__':
    main()
