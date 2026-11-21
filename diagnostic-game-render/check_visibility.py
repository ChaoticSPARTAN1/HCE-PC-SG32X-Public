"""Check optional source visibility packets against exact source plane signs."""
import argparse
import ctypes as c
import hashlib
import json
import os
from pathlib import Path
import random
import struct
import subprocess


ROOT = Path(__file__).resolve().parents[1]
TERMINAL = 0x80000000
UNKNOWN = 0xFFFFFFFF


class NativePacket(c.Structure):
    _fields_ = [('data', c.c_void_p)] + [(field, c.c_uint32) for field in
        ('faces', 'clusters', 'nodes', 'row_bytes', 'plane_offset', 'row_offset')]


def exact_plane(values):
    ratios = [float(value).as_integer_ratio() for value in values]
    denominator = max(pair[1] for pair in ratios)
    scaled = tuple(n * (denominator // d) for n, d in ratios)
    return (*scaled[:3], scaled[3] * 65536)


def exact_cluster(tree, planes, leaves, eye):
    cursor = 0
    for _ in tree:
        plane, back, front = tree[cursor]
        x, y, z, distance = planes[plane]
        cursor = front if x * eye[0] + y * eye[1] + z * eye[2] >= distance else back
        if cursor == UNKNOWN:
            return None
        if cursor & TERMINAL:
            index = cursor & ~TERMINAL
            return leaves[index] if index < len(leaves) and leaves[index] >= 0 else None
    return None


def check(native, folder, encoded):
    receipt = json.loads((encoded / 'visibility-receipt.json').read_text())
    packet = (encoded / 'source.pvs').read_bytes()
    if hashlib.sha256(packet).hexdigest() != receipt['packet_sha256']:
        raise ValueError('Source visibility packet changed after encoding')
    pins = json.loads((folder / 'map-receipt.json').read_text())
    source_file = folder / 'source-records.json'
    source_data = source_file.read_bytes()
    if hashlib.sha256(source_data).hexdigest() != pins['files'][source_file.name]['sha256']:
        raise ValueError('Source visibility records changed after map conversion')
    source = json.loads(source_data)
    raw_visibility = source['visibility']
    tree = source['collision']['trees'][0]
    leaves = source['collision']['render_leaf_clusters']
    owners = raw_visibility['surface_owners']
    storage = (c.c_uint32 * ((len(packet) + 3) // 4))()
    base = c.addressof(storage)
    c.memmove(base, packet, len(packet))
    opened = NativePacket()
    if not native.game_render_visibility_open(base, len(packet), len(owners), c.byref(opened)):
        raise ValueError('Native decoder rejected an authored source packet')
    for cluster, row in enumerate(raw_visibility['pvs_rows']):
        included = bytearray(opened.row_bytes)
        candidates = row | (1 << cluster)
        for face, mask in enumerate(owners):
            if not mask or mask & candidates:
                included[face >> 3] |= 1 << (face & 7)
        if bytes(included) != c.string_at(base + opened.row_offset + cluster * opened.row_bytes, opened.row_bytes):
            raise ValueError('Encoded PVS row lost or invented a source face candidate')

    scene = (folder / 'world.bin').read_bytes()
    hierarchy = (folder / 'world.bvh').read_bytes()
    if hashlib.sha256(scene).hexdigest() != receipt['scene_sha256']:
        raise ValueError('Source camera packet binding mismatch')
    scene_camera_offset = struct.unpack_from('>I', scene, 36)[0]
    cameras = [struct.unpack_from('>3i', scene, scene_camera_offset + i * 48) for i in range(2)]
    bounds = struct.unpack_from('>6i', hierarchy, 64)
    rng = random.Random(0x4A1E)
    points = cameras + [tuple(rng.randint(bounds[axis], bounds[axis + 3]) for axis in range(3))
                        for _ in range(256)]
    points += [(0, 0, 0), (-(1 << 31), 0, 0), (0, (1 << 31) - 1, 0)]
    planes = [exact_plane(values) for values in tree['planes']]
    known = 0
    for eye in points:
        target = native.game_render_visibility_row(c.byref(opened), (c.c_int32 * 3)(*eye))
        if target is None:
            continue
        expected = exact_cluster(tree['nodes3d'], planes, leaves, eye)
        if expected is None or target != base + opened.row_offset + expected * opened.row_bytes:
            raise ValueError('Native quantized traversal selected a different source cluster')
        known += 1
    negative = NativePacket()
    bad = bytearray(packet[:36])
    struct.pack_into('>I', bad, 32, 0xFFFFFFFF)
    c.memmove(base, bytes(bad), len(bad))
    if native.game_render_visibility_open(base, len(packet), len(owners), c.byref(negative)) or negative.data:
        raise ValueError('Native decoder accepted an out-of-range source plane')
    return {'map': folder.name, 'packet_sha256': receipt['packet_sha256'], 'source_rows': opened.clusters,
            'samples': len(points), 'known': known, 'conservative_unknown': len(points) - known}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cc', type=Path, required=True)
    parser.add_argument('--maps', type=Path, required=True)
    parser.add_argument('--packets', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    out = args.output.resolve()
    if not out.is_relative_to(ROOT / 'build') or out.exists():
        raise SystemExit('Use a fresh private output directory')
    out.mkdir()
    source = ROOT / 'runtime/game_render/source_visibility.c'
    library = out / 'visibility.dll'
    cc = args.cc.resolve()
    env = dict(os.environ, PATH=str(cc.parent) + os.pathsep + os.environ.get('PATH', ''))
    subprocess.run([str(cc), '-shared', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
                    '-fsanitize=undefined', '-fsanitize-undefined-trap-on-error', '-ftrapv',
                    str(source), '-o', str(library)], env=env, check=True)
    if os.name == 'nt':
        with os.add_dll_directory(str(cc.parent)):
            native = c.CDLL(str(library))
    else:
        native = c.CDLL(str(library))
    native.game_render_visibility_open.argtypes = [c.c_void_p, c.c_uint32, c.c_uint32, c.POINTER(NativePacket)]
    native.game_render_visibility_open.restype = c.c_int
    native.game_render_visibility_row.argtypes = [c.POINTER(NativePacket), c.POINTER(c.c_int32)]
    native.game_render_visibility_row.restype = c.c_void_p
    results = [check(native, folder, args.packets / folder.name) for folder in sorted(args.maps.iterdir())
               if folder.is_dir() and (args.packets / folder.name / 'source.pvs').is_file()]
    if not results:
        raise SystemExit('No matching source visibility packets')
    (out / 'visibility-reference-receipt.json').write_text(json.dumps(results, indent=2) + '\n')
    print('PASS', len(results), 'maps,', sum(row['source_rows'] for row in results), 'rows,',
          sum(row['samples'] for row in results), 'source-space points')


if __name__ == '__main__':
    main()
