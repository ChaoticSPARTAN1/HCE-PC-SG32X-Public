"""Build pinned Build 016 renderer benchmarks with fixed camera snapshots."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import struct
import subprocess


ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / 'build/candidate016-final'
ROM_SHA256 = '4168b7740d98b92664bba27e6c4d2ee9ae26e371ca05c3f68950d9628096e7e8'
RENDER = ROOT / 'runtime/game_render'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fixed_camera_main(source, substitute):
    source = substitute(source, 'pending.ready=1;pending.phase=2;', 'pending.ready=0;pending.phase=2;')
    source = substitute(source, '  input=pending.input;width=resolution?160:80;height=(resolution?112:56)/views;', '''
  input=pending.input;
  unsigned fixture = completed % 24u;
  mode = fixture / 8u;
  resolution = (fixture >> 1) & 1u;
  views = 1u + ((fixture >> 2) & 1u);
  width = resolution ? 160u : 80u;
  height = (resolution ? 112u : 56u) / views;
  if (fixture & 1u) { ViewCamera swap = cameras[0]; cameras[0] = cameras[1]; cameras[1] = swap; }
  uint32_t render_start = now(&pending);
''')
    source = substitute(source, '  if(color.before!=0x5af1c3e7', '''
  uint32_t render_ticks = now(&pending) - render_start;
  uint32_t color_hash = 2166136261u, depth_hash = 2166136261u;
  for (i = 0; i < width * height * views; i++) {
      color_hash = (color_hash ^ color.data[i]) * 16777619u;
      depth_hash = (depth_hash ^ depth.data[i]) * 16777619u;
      if (!(i & 255u)) timer_sample(&pending);
  }
  if(color.before!=0x5af1c3e7''')
    return substitute(source, '  pending.phase=7;telemetry(words);', '''
  words[2] = fixture;
  words[4] = render_ticks;
  words[5] = stats.clear_ticks;
  words[6] = stats.cull_ticks;
  words[7] = stats.transform_ticks;
  words[8] = stats.clip_ticks;
  words[9] = stats.raster_ticks;
  words[10] = stats.candidates;
  words[11] = stats.transformed;
  words[12] = stats.cache_hits;
  words[13] = stats.projected;
  words[14] = stats.raster.covered;
  words[15] = color_hash;
  words[16] = depth_hash;
  words[21] = pending.timer.max_delta;
  pending.phase=7;telemetry(words);''')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--feature', choices=['cache', 'gradient', 'project', 'clip', 'projection-cache',
        'small-spans', 'row-hooks', 'affine-profile', 'source-visibility', 'device-divide', 'exact-fractions',
        'unclipped-projection', 'depth-rejection', 'cached-outcodes', 'edge-walk', 'gradient-device', 'fast-clamp', 'frustum-support'],
        action='append', default=[])
    parser.add_argument('--unprofiled', action='store_true', help='Record complete render timing without per-face timing hooks')
    parser.add_argument('--visibility', type=Path, help='Receipt-bound experimental source visibility packet')
    parser.add_argument('--stationary-cache', action='store_true', help='Repeat each case with an exact low-resolution world cache')
    parser.add_argument('--cache-slots', type=int, choices=[1, 128, 256, 512, 1024], default=512)
    args = parser.parse_args()
    out = args.output.resolve()
    if not out.is_relative_to(ROOT / 'build') or out == ROOT / 'build' or out.exists():
        raise SystemExit('Use a fresh private build directory')
    receipt = json.loads((BASELINE / 'candidate-receipt.json').read_text())
    base_rom = BASELINE / receipt['rom']
    if digest(base_rom) != ROM_SHA256 or receipt['sha256'] != ROM_SHA256:
        raise SystemExit('Frozen ROM pin mismatch')
    for relative, expected in receipt['sources'].items():
        if digest(BASELINE / 'source' / relative) != expected:
            raise SystemExit(f'Frozen source pin mismatch: {relative}')
    toolchain = ROOT / 'tools-local/sh2-c/install'
    tool_lock = BASELINE / 'source/diagnostic-c/toolchain-lock.json'
    for relative, expected in json.loads(tool_lock.read_text())['compiler_files'].items():
        if digest(toolchain / relative) != expected:
            raise SystemExit(f'Compiler pin mismatch: {relative}')
    commands = json.loads((BASELINE / 'commands.private.json').read_text())
    if not all(str(BASELINE) in ' '.join(cmd) for cmd in commands):
        raise SystemExit('Frozen build command path mismatch')
    out.mkdir()
    snapshot = out / 'source'
    shutil.copytree(BASELINE / 'source', snapshot)
    for name in ('scene-config.h', 'font.h'):
        shutil.copyfile(BASELINE / name, out / name)
    variant = snapshot / 'diagnostic-navigation-timer'
    integrator = runpy.run_path(str(RENDER / 'integrate.py'))
    originals = BASELINE / 'source/diagnostic-navigation-timer/baseline'
    integrator['integrate'](originals, variant / 'baseline', args.feature)
    main_c = variant / 'main.c'
    main_source = fixed_camera_main(main_c.read_text(), integrator['replace_once'])
    if 'device-divide' in args.feature:
        replace = integrator['replace_once']
        main_source = replace(main_source, '#include "scene.h"', '#include "scene.h"\n#include "divide.h"')
        main_source = replace(main_source, ' pending.phase=1;', ' if (!divide_unit_init()) fail(bank, 14);\n pending.phase=1;')
    visibility_blob = b''
    if args.visibility:
        if 'source-visibility' not in args.feature or not args.visibility.resolve().is_relative_to(ROOT / 'build'):
            raise SystemExit('Source visibility requires the explicit feature and a private packet')
        pvs = json.loads(args.visibility.with_name('visibility-receipt.json').read_text())
        if pvs['scene_sha256'] != receipt['scene_sha256'] or digest(args.visibility) != pvs['packet_sha256']:
            raise SystemExit('Source visibility packet binding mismatch')
        visibility_blob = args.visibility.read_bytes()
        with (out / 'scene-config.h').open('a', encoding='utf-8') as config:
            config.write(f'\n#define SOURCE_VISIBILITY_ROM_OFFSET {receipt["size"]}\n')
            config.write(f'#define SOURCE_VISIBILITY_BYTES {len(visibility_blob)}\n')
        replace = integrator['replace_once']
        main_source = replace(main_source, '#include "scene.h"', '#include "scene.h"\n#include "source_visibility_render.h"')
        main_source = replace(main_source, ' WorldScene scene;', ' GameRenderVisibility visibility;\n WorldScene scene;')
        main_source = replace(main_source, ' if(!world_bvh_open(', '''
 if(!game_render_visibility_open((const uint8_t *)(0x22000000u+SOURCE_VISIBILITY_ROM_OFFSET),
     SOURCE_VISIBILITY_BYTES,scene.triangles,&visibility))fail(bank,13);
 if(!world_bvh_open(''')
        main_source = replace(main_source, '(unsigned)world_render(&scene,', '(unsigned)world_render_with_source_visibility(&scene,')
        main_source = replace(main_source, '&textures,mode,&bvh);', '&textures,mode,&bvh,&visibility);')
    if args.unprofiled:
        main_source = integrator['replace_once'](main_source, 'WorldClock clock={now,&pending};', '')
        main_source = integrator['replace_once'](main_source, '&stats,&hooks,&clock,', '&stats,&hooks,0,')
    if args.stationary_cache:
        replace = integrator['replace_once']
        for filename in ('frame_cache.c', 'frame_cache.h'):
            shutil.copyfile(RENDER / filename, variant / 'baseline' / filename)
        main_source = replace(main_source, '#include "scene.h"', '#include "scene.h"\n#include "frame_cache.h"')
        main_source = replace(main_source, 'static WalkState pending;', '''static WalkState pending;
static GameRenderFrameCache frame_cache;
static uint8_t cached_color[80u * 56u];
static uint16_t cached_depth[80u * 56u];''')
        main_source = replace(main_source, 'unsigned fixture = completed % 24u;', 'unsigned fixture = (completed / 2u) % 24u;')
        main_source = replace(main_source, '  pending.phase=3;\n  for(view=0;view<views;view++) {', '''
  pending.phase=3;
  if (frame_cache.views != views && !game_render_frame_cache_init(&frame_cache, cached_color, cached_depth,
      80u * 56u, views)) fail(bank, 15);
  unsigned restored = 0;
  for(view=0;view<views;view++) {
   GameRenderFrameKey key = { .camera = cameras[view], .map_revision = 1u, .asset_revision = 1u,
                              .width = (uint16_t)width, .height = (uint16_t)height, .profile = (uint8_t)mode };
   if (game_render_frame_cache_restore(&frame_cache, view, &key, color.data + view * width * height,
                                       depth.data + view * width * height, &hooks)) {
      restored++;
      continue;
   }''')
        main_source = replace(main_source, '   if(result)fail(bank,0x100u|result);', '''
   if(result)fail(bank,0x100u|result);
   game_render_frame_cache_store(&frame_cache, view, &key, color.data + view * width * height,
                                 depth.data + view * width * height, &hooks);''')
        main_source = replace(main_source, '  words[21] = pending.timer.max_delta;',
                              '  words[18] = restored;\n  words[21] = pending.timer.max_delta;')
    main_c.write_text(main_source, encoding='utf-8')
    env = dict(os.environ, PATH=str(toolchain / 'bin') + os.pathsep + os.environ.get('PATH', ''))
    native = []
    for command in commands:
        if any(Path(arg).name in {'host.s', 'host.o', 'host.bin'} for arg in command):
            continue
        command = [arg.replace(str(BASELINE), str(out)) for arg in command]
        if command[0].endswith('sh-elf-gcc.exe'):
            command.insert(1, '-DGAME_RENDER_VERTEX_CACHE_SLOTS=' + str(args.cache_slots))
        if command[0].endswith('sh-elf-ld.exe'):
            modules = [stem for feature, stem in [('source-visibility', 'source_visibility'), ('device-divide', 'divide')]
                       if feature in args.feature]
            if args.stationary_cache:
                modules.append('frame_cache')
            for stem in modules:
                compile_command = native[0][:]
                compile_command[compile_command.index('-c') + 1] = str(variant / 'baseline' / (stem + '.c'))
                extra_object = str(out / ('runtime_' + stem + '.o'))
                compile_command[compile_command.index('-o') + 1] = extra_object
                subprocess.run(compile_command, cwd=out, env=env, check=True)
                native.append(compile_command)
                command.insert(command.index('-Map'), extra_object)
        subprocess.run(command, cwd=out, env=env, check=True)
        native.append(command)
    undefined = subprocess.check_output([str(toolchain / 'bin/sh-elf-nm.exe'), '-u', str(out / 'target.elf')], text=True)
    if undefined.strip():
        raise SystemExit('Unexpected target helper dependency')
    symbol_text = subprocess.check_output([str(toolchain / 'bin/sh-elf-nm.exe'), '-n', str(out / 'target.elf')], text=True)
    symbols = {p[2]: int(p[0], 16) for line in symbol_text.splitlines() if len(p := line.split()) == 3}
    program = (out / 'target.bin').read_bytes()
    program += bytes((-len(program)) & 3)
    if len(program) >= 0x1f000:
        raise SystemExit('Target image exceeds original payload reservation')
    rom = bytearray(base_rom.read_bytes())
    if visibility_blob:
        rom.extend(visibility_blob)
        rom.extend(bytes((-len(rom)) & 0x1ffff))
        if len(rom) > 0x400000:
            raise SystemExit('Visibility packet exceeds the unbanked diagnostic window')
        struct.pack_into('>I', rom, 0x1a4, len(rom) - 1)
    rom[0x1000:0x20000] = bytes(0x1f000)
    rom[0x1000:0x1000 + len(program)] = program
    struct.pack_into('>I', rom, 0x3dc, len(program))
    rom[0x180:0x18e] = b'GM PERF-0001  '
    struct.pack_into('>H', rom, 0x18e, sum(struct.unpack_from(f'>{(len(rom)-512)//2}H', rom, 512)) & 65535)
    destination = out / 'renderer-benchmark.32x'
    destination.write_bytes(rom)
    result = {
        'baseline_rom_sha256': ROM_SHA256,
        'rom_sha256': digest(destination),
        'features': args.feature,
        'unprofiled': args.unprofiled,
        'stationary_cache': args.stationary_cache,
        'cache_slots': args.cache_slots,
        'target_payload_bytes': len(program),
        'static_ram_end_offset': symbols['__bss_end'] - 0x06000000,
        'scene_sha256': receipt['scene_sha256'],
        'texture_sha256': receipt['textures_sha256'],
        'bvh_sha256': receipt['bvh_sha256'],
        'source_visibility_sha256': hashlib.sha256(visibility_blob).hexdigest() if visibility_blob else None,
        'sources': {str(p.relative_to(snapshot)): digest(p) for p in snapshot.rglob('*') if p.is_file()},
    }
    (out / 'benchmark-receipt.json').write_text(json.dumps(result, indent=2) + '\n')
    (out / 'commands.private.json').write_text(json.dumps(native, indent=2) + '\n')
    print(json.dumps({k: v for k, v in result.items() if k != 'sources'}, indent=2))


if __name__ == '__main__':
    main()
