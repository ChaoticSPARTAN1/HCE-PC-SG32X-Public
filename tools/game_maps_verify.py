"""Check owned map packets with the existing native packet readers on a host."""

import argparse
import ctypes as C
import hashlib
import json
import math
import os
from pathlib import Path
import struct
import subprocess


ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / 'diagnostic-navigation-timer' / 'baseline'


class Scene(C.Structure):
    _fields_ = [('data', C.c_void_p)] + [(name, C.c_uint32) for name in (
        'bytes', 'vertices', 'triangles', 'cameras', 'palette', 'vertex_offset', 'triangle_offset',
        'camera_offset', 'palette_offset')] + [(name, C.c_int32) for name in ('near_z', 'far_z', 'tan_x')]


class Bvh(C.Structure):
    _fields_ = [('data', C.c_void_p)] + [(name, C.c_uint32) for name in (
        'bytes', 'nodes', 'faces', 'index_offset', 'depth')]


class Textures(C.Structure):
    _fields_ = [('data', C.c_void_p)] + [(name, C.c_uint32) for name in (
        'bytes', 'faces', 'size', 'palette', 'face_offset', 'palette_offset', 'pixel_offset')]


class Navigation(C.Structure):
    _fields_ = [('data', C.c_void_p)] + [(name, C.c_uint32) for name in (
        'bytes', 'nodes', 'planes', 'node_offset', 'plane_offset', 'margin', 'tag', 'material_offset')]


class Hit(C.Structure):
    _fields_ = [(name, C.c_uint32) for name in ('blocked', 'fraction_q16', 'initial_overlap', 'visited')] + [
        ('entry_plane', C.c_int32)]


class Camera(C.Structure):
    _fields_ = [('position', C.c_int32 * 3), ('basis', C.c_int32 * 9)]


class WorldStats(C.Structure):
    _fields_ = [(name, C.c_uint32) for name in (
        'source_triangles', 'empty', 'projected', 'degenerate', 'unique', 'clear_ticks',
        'transform_ticks', 'clip_ticks', 'raster_ticks', 'transformed', 'textured', 'fallback',
        'cull_ticks', 'nodes_tested', 'nodes_rejected', 'candidates', 'culled', 'cache_hits',
        'generation_wraps')] + [('raster', C.c_uint32 * 9)]


def _sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _require(value, detail):
    if not value:
        raise ValueError(detail)


def _native_reader(compiler, folder, receipt):
    counts = {'WORLD_VERTEX_COUNT': receipt['geometry']['vertices'],
              'WORLD_TRIANGLE_COUNT': receipt['geometry']['triangles'],
              'WORLD_BVH_NODE_COUNT': receipt['bvh']['nodes'],
              'WORLD_BVH_DEPTH': receipt['bvh']['depth']}
    folder.mkdir()
    (folder / 'scene-config.h').write_text(''.join(f'#define {k} {v}\n' for k, v in counts.items()),
                                           encoding='ascii')
    library = folder / ('map-readers.dll' if os.name == 'nt' else 'map-readers.so')
    sources = [BASELINE / f'{name}.c' for name in ('scene', 'bvh', 'textures', 'view', 'raster', 'culling')]
    sources.append(ROOT / 'runtime/navigation_collision/navigation_collision.c')
    env = dict(os.environ)
    env['PATH'] = str(compiler.parent) + os.pathsep + env.get('PATH', '')
    command = [str(compiler), '-shared', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
               '-I', str(folder), *map(str, sources), '-o', str(library)]
    if os.name != 'nt':
        command.insert(2, '-fPIC')
    subprocess.run(command, check=True, env=env)
    dll = C.CDLL(str(library))
    dll.world_open.argtypes = [C.c_void_p, C.c_uint32, C.POINTER(Scene)]
    dll.world_bvh_open.argtypes = [C.c_void_p, C.c_uint32, C.POINTER(Scene), C.POINTER(Bvh), C.c_void_p]
    dll.world_textures_open.argtypes = [C.c_void_p, C.c_uint32, C.c_uint32, C.POINTER(Textures), C.c_void_p]
    dll.world_camera.argtypes = [C.POINTER(Scene), C.c_uint, C.POINTER(Camera)]
    dll.world_render.argtypes = [C.POINTER(Scene), C.POINTER(Camera), C.c_uint, C.c_uint,
                                 C.c_void_p, C.c_void_p, C.POINTER(WorldStats), C.c_void_p,
                                 C.c_void_p, C.POINTER(Textures), C.c_uint, C.POINTER(Bvh)]
    dll.nav_collision_open.argtypes = [C.c_void_p, C.c_uint32, C.POINTER(Navigation)]
    dll.nav_collision_sweep.argtypes = [C.POINTER(Navigation), C.POINTER(C.c_int32), C.POINTER(C.c_int32),
                                        C.c_uint32, C.c_uint32, C.POINTER(Hit)]
    return dll


def _verify_one(folder, receipt, compiler, output):
    for name, identity in receipt['files'].items():
        path = folder / name
        _require(path.stat().st_size == identity['bytes'] and _sha256(path) == identity['sha256'],
                 f'Packet identity changed: {name}')
    dll = _native_reader(compiler, output / receipt['key'], receipt)
    scene_data = (folder / 'world.bin').read_bytes()
    bvh_data = (folder / 'world.bvh').read_bytes()
    nav_data = (folder / 'navigation.ncb').read_bytes()
    scene, hierarchy, navigation = Scene(), Bvh(), Navigation()
    _require(dll.world_open(scene_data, len(scene_data), C.byref(scene)) == 1, 'Native WLD5 open failed')
    _require(dll.world_bvh_open(bvh_data, len(bvh_data), C.byref(scene), C.byref(hierarchy), None) == 1,
             'Native BVH1 open or complete face coverage failed')
    _require(dll.nav_collision_open(nav_data, len(nav_data), C.byref(navigation)) == 0, 'Native NCB1 open failed')
    textures = None
    if 'textures.bin' in receipt['files']:
        charts = (folder / 'textures.bin').read_bytes()
        textures = Textures()
        _require(dll.world_textures_open(charts, len(charts), scene.triangles, C.byref(textures), None) == 1,
                 'Native TXP5 open failed')
    spawn = (folder / 'spawns.bin').read_bytes()
    magic, version, total, count = struct.unpack_from('>4s3I', spawn)
    _require(magic == b'SPN1' and version == 1 and total == len(spawn) == 16 + 32 * count,
             'SPN1 envelope failed')
    _require(count == len(receipt['spawns']['eligible_indices']), 'SPN1 count differs from receipt')
    source = json.loads((folder / 'source-records.json').read_text(encoding='ascii'))
    geometry = source['geometry']
    _require(len(geometry['surfaces']) == scene.triangles, 'WLD5 omitted original faces')
    _require(geometry['source_sha256'] == _sha256(folder / 'bsp-source.bin'), 'Original BSP bytes changed')
    vertex_base = 0
    for material in geometry['materials']:
        positions = material['positions']
        for index, position in enumerate(positions):
            light_uvs = material['lightmap_uv']
            light = light_uvs[index][-2:] if index < len(light_uvs) else (0, 0)
            if material['lightmap_uv_encoding'] == 'packed_normal_snorm16':
                light = tuple((v & 32767) / 32767 - int(bool(v & 32768)) for v in light)
            original = (*position, *material['texture_uv'][index], *light)
            actual = struct.unpack_from('>7i', scene_data, scene.vertex_offset + 28 * (vertex_base + index))
            _require(actual == tuple(round(value * 65536) for value in original), 'WLD5 position or UV changed')
        first = material['first_surface']
        for face in range(first, first + material['surface_count']):
            actual = struct.unpack_from('>3I', scene_data, scene.triangle_offset + 16 * face)
            _require(actual == tuple(vertex_base + i for i in geometry['surfaces'][face]),
                     'WLD5 changed source face indices or winding')
        vertex_base += len(positions)
    _require(vertex_base == scene.vertices, 'WLD5 vertex coverage differs from the source')
    starts = source['placements']['players']
    indices, slayer, slayer_positions = [], [], set()
    for row in struct.iter_unpack('>3iIhh4HI', spawn[16:]):
        x, y, z, yaw, bsp, team, *filters, source_index = row
        original = starts[source_index]
        _require((bsp, team, filters) == (original['bsp'], original['team'], original['game_types']),
                 'SPN1 modified original placement filters')
        biped = receipt['biped']
        source_x, source_y, source_z = original['position']
        _require((x, y, z) == tuple(round(value * 65536) for value in
                                   (source_x, source_y, source_z + biped['standing camera height'])) and
                 yaw == round(original['facing'] / math.tau * (1 << 32)) & 0xFFFFFFFF,
                 'SPN1 position or facing differs from the original placement')
        point = (C.c_int32 * 3)(x, y, z - biped['eye_to_center_q16'])
        hit = Hit()
        result = dll.nav_collision_sweep(C.byref(navigation), point, point, biped['radius_q16'],
                                         biped['halfsegment_q16'], C.byref(hit))
        _require(result == 0 and not hit.blocked, 'SPN1 includes a blocked native capsule')
        indices.append(source_index)
        if any(value in (2, 12, 13, 14) for value in filters):
            slayer.append(source_index)
            slayer_positions.add((x, y, z))
    _require(indices == receipt['spawns']['eligible_indices'], 'SPN1 reordered or substituted source IDs')
    _require(slayer == receipt['spawns']['eligible_slayer_indices'] and len(slayer_positions) >= 4,
             'SPN1 has insufficient distinct eligible source records for Slayer')
    renders = []
    for index in range(scene.cameras):
        camera, stats = Camera(), WorldStats()
        _require(dll.world_camera(C.byref(scene), index, C.byref(camera)) == 1, 'WLD5 source camera missing')
        color, depth = (C.c_uint8 * (80 * 56))(), (C.c_uint16 * (80 * 56))()
        texture_ptr = C.byref(textures) if textures is not None else None
        status = dll.world_render(C.byref(scene), C.byref(camera), 80, 56, color, depth,
                                  C.byref(stats), None, None, texture_ptr, int(textures is not None),
                                  C.byref(hierarchy))
        renders.append({'source_camera': index, 'status': status,
                        'opaque_pixels': sum(pixel != 255 for pixel in color),
                        'image_sha256': hashlib.sha256(bytes(color)).hexdigest(),
                        'rendered_triangles': stats.projected})
    return {'key': receipt['key'], 'native_scene_faces': scene.triangles, 'native_bvh_nodes': hierarchy.nodes,
            'native_clear_spawns': len(indices), 'native_clear_slayer': len(slayer),
            'native_textures_opened': textures is not None, 'host_source_camera_renders': renders}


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
    manifest = json.loads((maps / 'map-packs.json').read_text(encoding='ascii'))
    results = []
    for item in manifest['maps']:
        key = item['key']
        if not isinstance(key, str) or not key.isascii() or not key.isalnum():
            raise ValueError('Invalid map directory key')
        folder = maps / key
        path = folder / 'map-receipt.json'
        _require(_sha256(path) == item['receipt_sha256'], 'Per-map receipt identity changed')
        receipt = json.loads(path.read_text(encoding='ascii'))
        result = _verify_one(folder, receipt, compiler, output)
        results.append(result)
        print(json.dumps(result), flush=True)
    summary = {'map_set_sha256': _sha256(maps / 'map-packs.json'), 'maps': results,
               'native_faces': sum(row['native_scene_faces'] for row in results),
               'native_clear_spawns': sum(row['native_clear_spawns'] for row in results),
               'native_clear_slayer': sum(row['native_clear_slayer'] for row in results),
               'scope': 'Host C packet opens, source-start capsule checks and 80x56 source camera probes'}
    (output / 'native-map-validation.json').write_text(json.dumps(summary, indent=2) + '\n', encoding='ascii')


if __name__ == '__main__':
    main()
