"""Compare complete reference and candidate color/depth buffers on the host."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess


ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / 'build/candidate016-final'
RENDER = ROOT / 'runtime/game_render'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--cc', type=Path, required=True)
    parser.add_argument('--visibility', type=Path)
    parser.add_argument('--map-folder', type=Path, help='Compare both renderer paths using a different pinned installer map')
    parser.add_argument('--moving', action='store_true', help='Include pitched moving views for a selected map')
    parser.add_argument('--compact-bvh', action='store_true', help='Compare the packed hierarchy against the original')
    args = parser.parse_args()
    out = args.output.resolve()
    if not out.is_relative_to(ROOT / 'build') or out.exists():
        raise SystemExit('Use a fresh private output directory')
    original = BASELINE / 'source/diagnostic-navigation-timer'
    target = args.candidate / 'source/diagnostic-navigation-timer'
    receipt = json.loads((args.candidate / 'benchmark-receipt.json').read_text())
    candidate_sources = target / 'baseline'
    reference_sources = original / 'baseline'
    source_root = args.candidate / 'source'
    frustum_support = 'frustum-support' in receipt['features']
    if args.compact_bvh and (not frustum_support or args.visibility):
        raise SystemExit('Compact BVH comparison requires the frustum candidate without source visibility')
    pinned = ['scene.c', 'view.c', 'raster.c', 'projection_cache.h', 'gradient_divide.h', 'vertex_cache.h']
    if frustum_support:
        pinned.extend(('bvh.c', 'frustum_support.h'))
    for path in pinned:
        file = candidate_sources / path
        key = str(file.relative_to(source_root))
        if digest(file) != receipt['sources'][key]:
            raise SystemExit('Benchmark source pin mismatch: ' + path)
    packets = ('world.bin', 'textures.bin', 'world.bvh')
    if args.map_folder:
        packet_folder = args.map_folder.resolve()
        if not packet_folder.is_relative_to(ROOT / 'build'):
            raise SystemExit('Map comparison input must be in private build storage')
        pins = json.loads((packet_folder / 'map-receipt.json').read_text())
        for filename in packets:
            if digest(packet_folder / filename) != pins['files'][filename]['sha256']:
                raise SystemExit('Map packet pin mismatch: ' + filename)
    else:
        packet_folder = BASELINE
        pins = json.loads((BASELINE / 'candidate-receipt.json').read_text())
        for filename, key, candidate_key in zip(packets,
                ('scene_sha256', 'textures_sha256', 'bvh_sha256'),
                ('scene_sha256', 'texture_sha256', 'bvh_sha256')):
            if digest(BASELINE / filename) != pins[key] or receipt[candidate_key] != pins[key]:
                raise SystemExit('Reference packet pin mismatch: ' + filename)
    out.mkdir()
    config = args.candidate.resolve()
    if args.map_folder:
        world = (packet_folder / 'world.bin').read_bytes()
        hierarchy = (packet_folder / 'world.bvh').read_bytes()
        vertices, faces = struct.unpack_from('>2I', world, 12)
        nodes = struct.unpack_from('>I', hierarchy, 16)[0]
        depth = struct.unpack_from('>I', hierarchy, 32)[0]
        (out / 'scene-config.h').write_text(f'#define WORLD_VERTEX_COUNT {vertices}\n'
            f'#define WORLD_TRIANGLE_COUNT {faces}\n#define WORLD_BVH_NODE_COUNT {nodes}\n'
            f'#define WORLD_BVH_DEPTH {depth}\n', encoding='ascii')
        config = out
    cc = args.cc.resolve()
    env = dict(os.environ, PATH=str(cc.parent) + os.pathsep + os.environ.get('PATH', ''))
    flags = ['-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', '-fsanitize=undefined',
             '-fsanitize-undefined-trap-on-error', '-ftrapv', '-I', str(config),
             '-I', str(reference_sources), '-I', str(original), '-I', str(RENDER)]
    if 'depth-rejection' in receipt['features']:
        flags.append('-DCHECK_DEPTH_REJECTION')
    if frustum_support:
        flags.append('-DCHECK_FRUSTUM_SUPPORT')
    if args.compact_bvh:
        flags.append('-DCHECK_COMPACT_BVH')
        import runpy
        import sys
        sys.path.insert(0, str(ROOT))
        from installer.spatial import compact_bvh
        compact = compact_bvh((packet_folder / 'world.bvh').read_bytes())
        if compact[:4] != b'BVH2':
            raise SystemExit('Selected hierarchy exceeds the compact representation')
        (out / 'compact.bvh').write_bytes(compact)
        bvh_source = out / 'compact-bvh.c'
        transform = runpy.run_path(str(RENDER / 'integrate.py'))['compact_bvh_layout']
        bvh_source.write_text(transform((candidate_sources / 'bvh.c').read_text()), encoding='utf-8')
    else:
        bvh_source = candidate_sources / 'bvh.c'
    if args.map_folder:
        if not args.moving:
            flags.append('-DCHECK_FIXED_CAMERAS_ONLY')
    if args.visibility:
        if args.map_folder:
            binding = json.loads(args.visibility.with_name('visibility-receipt.json').read_text())
            if (binding.get('map_receipt_sha256') != digest(packet_folder / 'map-receipt.json') or
                    binding.get('scene_sha256') != pins['files']['world.bin']['sha256']):
                raise SystemExit('Visibility packet is bound to a different source map')
            expected = binding.get('packet_sha256')
        else:
            expected = receipt['source_visibility_sha256']
        if digest(args.visibility) != expected:
            raise SystemExit('Reference visibility packet pin mismatch')
        flags.append('-DCHECK_SOURCE_VISIBILITY')
    names = ['world_open', 'world_palette', 'world_camera', 'world_render', 'view_prepare',
             'view_transform', 'view_clip_triangle', 'view_project_vertex', 'view_project_triangle',
             'raster_surface_valid', 'raster_clear', 'raster_triangle']
    definitions = [f'-D{name}=reference_{name}' for name in names]
    def compile_one(source, output, extra=()):
        subprocess.run([str(cc), *flags, *extra, '-c', str(source.resolve()), '-o', str(output)], check=True, env=env)
        return output

    common = [compile_one(reference_sources / (stem + '.c'), out / f'reference-{stem}.o', definitions)
              for stem in ('scene', 'view', 'raster')]
    common.extend(compile_one(path, out / (path.stem + '.o')) for path in
                  [reference_sources / (stem + '.c') for stem in ('bvh', 'culling', 'textures')] +
                  [original / 'viewer_camera.c', Path(__file__).with_name('reference.c')])
    common.extend(compile_one(candidate_sources / (stem + '.c'), out / (stem + '.o'))
                  for stem in ('view', 'raster'))
    for name in ('source_visibility', 'divide'):
        if (candidate_sources / (name + '.c')).is_file():
            common.append(compile_one(candidate_sources / (name + '.c'), out / (name + '.o')))
    candidate_definitions = ()
    if frustum_support:
        candidate_definitions = tuple(f'-Dworld_bvh_{name}=candidate_world_bvh_{name}'
                                      for name in ('open', 'select', 'selected'))
        bvh_flags = (*candidate_definitions, '-DGAME_BVH_COMPACT=1') if args.compact_bvh else candidate_definitions
        common.append(compile_one(bvh_source, out / 'candidate-bvh.o', bvh_flags))
    results = []
    for slots in ((receipt['cache_slots'],) if args.map_folder else (receipt['cache_slots'], 1)):
        scene_source = candidate_sources / 'scene.c'
        if args.visibility:
            source = scene_source.read_text(encoding='utf-8')
            header = '#include "source_visibility_render.h"'
            draw = '            if(result==RASTER_DEGENERATE)stats->degenerate++;'
            if source.count(header) != 1 or source.count(draw) != 1:
                raise SystemExit('Visibility scene trace context changed')
            scene_source = out / 'trace-scene.c'
            scene_source.write_text(source.replace(header, header + '\n'
                'extern uint32_t trace_pixel, trace_face;\n').replace(draw,
                '            if (trace_pixel < width * height && depth[trace_pixel] < trace_depth)\n'
                '                trace_face = i;\n' + draw).replace(
                '            result=raster_triangle(',
                '            uint16_t trace_depth = trace_pixel < width * height ? depth[trace_pixel] : 0;\n'
                '            result=raster_triangle('), encoding='utf-8')
        scene = compile_one(scene_source, out / f'scene-{slots}.o',
                            (*candidate_definitions, f'-DGAME_RENDER_VERTEX_CACHE_SLOTS={slots}'))
        executable = out / f'compare-{slots}.exe'
        subprocess.run([str(cc), *map(str, common), str(scene), '-o', str(executable)], check=True, env=env)
        packet_paths = [str(packet_folder / name) for name in packets]
        if args.compact_bvh:
            packet_paths.append(str(out / 'compact.bvh'))
        if args.visibility:
            packet_paths.append(str(args.visibility.resolve()))
        result = subprocess.check_output([str(executable), *packet_paths],
                                         text=True, env=env)
        print(f'{slots} slots: {result.strip()}')
        results.append({'slots': slots, 'stdout': result.strip()})
    (out / 'reference-receipt.json').write_text(json.dumps({'rom_sha256': receipt['rom_sha256'],
        'host_compiler_sha256': digest(cc), 'checks': results, 'quotient_comparisons_per_configuration': 5800000,
        'scene_sha256': digest(packet_folder / 'world.bin'), 'native_map_trial': not bool(args.map_folder),
        'flags': ['undefined behavior trap', 'signed overflow trap']}, indent=2) + '\n')


if __name__ == '__main__':
    main()
