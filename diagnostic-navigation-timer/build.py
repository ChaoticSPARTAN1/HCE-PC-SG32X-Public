"""Build a partial source geometry diagnostic without changing earlier proof."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import runpy
import shutil
import struct
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler-root',type=Path,required=True)
    parser.add_argument('--sh-tools',type=Path,required=True)
    parser.add_argument('--md-tools',type=Path,required=True)
    parser.add_argument('--bootstrap',type=Path,required=True)
    parser.add_argument('--bootstrap-sha256',required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--freeze-timer',action='store_true')
    parser.add_argument('--inject-startup-gap',type=int,choices=[200])
    parser.add_argument('--skip-timer-epoch',action='store_true')
    parser.add_argument('--inject-runtime-gap',type=int,choices=[200])
    parser.add_argument('--scene',type=Path,required=True)
    parser.add_argument('--scene-sha256',required=True)
    parser.add_argument('--textures',type=Path)
    parser.add_argument('--textures-sha256')
    parser.add_argument('--bvh',type=Path,required=True)
    parser.add_argument('--bvh-sha256',required=True)
    parser.add_argument('--bad-bvh',action='store_true')
    parser.add_argument('--bad-scene',action='store_true')
    parser.add_argument('--bad-textures',action='store_true')
    parser.add_argument('--cache-disabled',action='store_true')
    parser.add_argument('--navigation',type=Path,required=True)
    parser.add_argument('--navigation-sha256',required=True)
    args=parser.parse_args()
    if args.skip_timer_epoch and args.inject_startup_gap is None:
        parser.error('Skipping the epoch is only a startup-gap regression control')
    source=ROOT/'diagnostic-navigation-timer';out=args.output.resolve()
    if not out.is_relative_to(ROOT/'build'):raise SystemExit('Candidate output must remain in the owning build directory')
    if (out/'candidate-receipt.json').exists():
        raise SystemExit('Candidate already finalized; use a fresh output directory')
    out.mkdir(parents=True,exist_ok=True)
    runtime_sources=[source/'viewer_camera.c',source/'navigation_collision.c']
    input_sources=[*source.rglob('*'),ROOT/'diagnostic-c/toolchain-lock.json',*list((ROOT/'diagnostic').glob('*'))]
    input_sources=[path for path in input_sources if path.is_file()]
    source_hashes={str(path.relative_to(ROOT)):digest(path) for path in input_sources}
    snapshot=out/'source'
    for path in input_sources:
        target=snapshot/path.relative_to(ROOT)
        target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(path,target)
    scene=args.scene.resolve()
    if not scene.is_relative_to(ROOT/'build') or digest(scene)!=args.scene_sha256:raise SystemExit('Scene input pin mismatch')
    scene_data=scene.read_bytes()
    if len(scene_data)<64 or scene_data[:4]!=b'WLD5':raise SystemExit('Invalid scene envelope')
    scene_vertices,scene_triangles=struct.unpack_from('>2I',scene_data,12)
    texture_data=b'';texture_offset=(0x20000+len(scene_data)+0xffff)&~0xffff
    if args.textures:
        texture_path=args.textures.resolve()
        if not args.textures_sha256 or not texture_path.is_relative_to(ROOT/'build') or digest(texture_path)!=args.textures_sha256:raise SystemExit('Texture packet pin mismatch')
        texture_data=texture_path.read_bytes()
        if len(texture_data)<64 or texture_data[:4]!=b'TXP5' or struct.unpack_from('>I',texture_data,12)[0]!=scene_triangles:raise SystemExit('Texture packet envelope mismatch')
        shutil.copy2(texture_path,out/'textures.bin')
    elif args.textures_sha256:raise SystemExit('Texture hash requires explicit texture packet')
    bvh_path=args.bvh.resolve()
    if not bvh_path.is_relative_to(ROOT/'build') or digest(bvh_path)!=args.bvh_sha256:raise SystemExit('Full-source hierarchy pin mismatch')
    bvh_data=bvh_path.read_bytes()
    if len(bvh_data)<64 or bvh_data[:4]!=b'BVH1' or struct.unpack_from('>I',bvh_data,12)[0]!=scene_triangles:raise SystemExit('Hierarchy envelope mismatch')
    bvh_nodes=struct.unpack_from('>I',bvh_data,16)[0];bvh_depth=struct.unpack_from('>I',bvh_data,32)[0]
    if not 1<=bvh_depth<=32 or bvh_nodes>2*scene_triangles-1:raise SystemExit('Hierarchy depth/node bound invalid')
    bvh_offset=(texture_offset+len(texture_data)+0xffff)&~0xffff;shutil.copy2(bvh_path,out/'world.bvh')
    if bvh_offset+len(bvh_data)>0x400000:raise SystemExit('Diagnostic cartridge exceeds unbanked4MiB; choose explicit chart quality, never crop source geometry')
    (out/'scene-config.h').write_text(f'#define WORLD_VERTEX_COUNT {scene_vertices}\n#define WORLD_TRIANGLE_COUNT {scene_triangles}\n#define WORLD_SCENE_BYTES {len(scene_data)}\n#define WORLD_TEXTURE_BYTES {len(texture_data)}\n#define WORLD_TEXTURE_ROM_OFFSET {texture_offset}\n#define WORLD_QUALITY_MODES {3 if texture_data else 1}\n#define WORLD_BVH_BYTES {len(bvh_data)}\n#define WORLD_BVH_ROM_OFFSET {bvh_offset}\n#define WORLD_BVH_NODE_COUNT {bvh_nodes}\n#define WORLD_BVH_DEPTH {bvh_depth}\n')
    shutil.copy2(scene,out/'world.bin')
    nav=args.navigation.resolve();nav_data=nav.read_bytes()
    if not nav.is_relative_to(ROOT/'build') or digest(nav)!=args.navigation_sha256 or nav_data[:4]!=b'NCB1':raise SystemExit('Navigation packet pin mismatch')
    nav_offset=(bvh_offset+len(bvh_data)+0xffff)&~0xffff
    if nav_offset+len(nav_data)>0x400000:raise SystemExit('Navigation packet exceeds cartridge bound')
    shutil.copy2(nav,out/'navigation.ncb')
    with (out/'scene-config.h').open('a') as config:config.write(f'#define NAV_PACKET_BYTES {len(nav_data)}\n#define NAV_PACKET_OFFSET {nav_offset}\n')
    compiler_root=args.compiler_root.resolve()
    lock=json.loads((ROOT/'diagnostic-c/toolchain-lock.json').read_text())
    for relative,expected in lock['compiler_files'].items():
        path=(compiler_root/relative).resolve()
        if not path.is_relative_to(compiler_root) or digest(path)!=expected:
            raise SystemExit('Native compiler pin mismatch: '+relative)
    bootstrap_args=['--sh-tools',str(args.sh_tools.resolve()),'--md-tools',str(args.md_tools.resolve()),
                    '--bootstrap',str(args.bootstrap.resolve()),'--bootstrap-sha256',args.bootstrap_sha256]
    subprocess.run([sys.executable,'-B',str(ROOT/'diagnostic/build.py'),*bootstrap_args,
                    '--output',str(out/'bootstrap-baseline')],cwd=ROOT,check=True)
    original=runpy.run_path(str(ROOT/'diagnostic/build.py'))
    rows=[]
    for char in range(128):
        values=original['LETTERS'].get(chr(char),[0]*7)
        rows.append('{'+','.join(str(value) for value in values)+'}')
    (out/'font.h').write_text('static const unsigned char font[128][7]={\n'+',\n'.join(rows)+'\n};\n')
    compiler=compiler_root/'bin/sh-elf-gcc.exe'
    sh=args.sh_tools.resolve()
    env=dict(os.environ)
    env['PATH']=str(compiler_root/'bin')+os.pathsep+env.get('PATH','')
    commands=[]
    def run(command):
        commands.append(list(map(str,command)))
        subprocess.run(list(map(str,command)),cwd=out,env=env,check=True)
    flags=['-m2','-mb','-std=c11','-ffreestanding','-fno-builtin','-fno-common',
           '-fno-asynchronous-unwind-tables','-fno-stack-protector','-ffunction-sections',
           '-fdata-sections','-O2','-Wall','-Wextra','-Werror','-I',snapshot/'diagnostic-navigation-timer/baseline','-I',snapshot/'diagnostic-navigation-timer','-I',out,'-fstack-usage']
    if args.freeze_timer:
        flags+=['-DBENCH_TIMER_FROZEN=1']
    if args.inject_startup_gap is not None:
        flags+=['-DNAV_TEST_STARTUP_GAP='+str(args.inject_startup_gap)]
    if args.skip_timer_epoch:
        flags+=['-DNAV_TEST_SKIP_EPOCH=1']
    if args.inject_runtime_gap is not None:
        flags+=['-DNAV_TEST_RUNTIME_GAP='+str(args.inject_runtime_gap)]
    objects=[]
    for path in [source/'main.c',*sorted((source/'baseline').glob('*.c')),*runtime_sources]:
        obj=out/(('diagnostic_' if path.parent==source else 'runtime_')+path.stem+'.o')
        run([compiler,*flags,'-c',snapshot/path.relative_to(ROOT),'-o',obj]);objects.append(obj)
    cache_flags=['--defsym','BENCH_CACHE_DISABLED=1'] if args.cache_disabled else []
    run([sh/'sh-elf-as.exe','--big','--isa=sh2','--small',*cache_flags,snapshot/'diagnostic-navigation-timer/baseline/start.s','-o',out/'start.o'])
    libgcc=compiler_root/'lib/gcc/sh-elf/15.2.0/libgcc.a'
    run([sh/'sh-elf-ld.exe','-EB','--gc-sections','-T',snapshot/'diagnostic-navigation-timer/baseline/sh2.ld',out/'start.o',*objects,libgcc,
         '-Map',out/'target.map','-o',out/'target.elf'])
    run([sh/'sh-elf-objcopy.exe','-O','binary',out/'target.elf',out/'target.bin'])
    md=args.md_tools.resolve()
    run([md/'as.exe','-m68000','--register-prefix-optional','-I',snapshot/'diagnostic-navigation-timer/baseline',snapshot/'diagnostic-navigation-timer/baseline/host.s','-o',out/'host.o'])
    run([md/'ld.exe','-e','entry','-Ttext=0x800','--oformat=binary',out/'host.o','-o',out/'host.bin'])
    undefined=subprocess.check_output([str(compiler_root/'bin/sh-elf-nm.exe'),'-u',str(out/'target.elf')],text=True)
    if undefined.strip():
        raise SystemExit('Target has unresolved library/helper symbols: '+undefined)
    symbol_text=subprocess.check_output([str(compiler_root/'bin/sh-elf-nm.exe'),'-n',str(out/'target.elf')],text=True)
    symbols={parts[2]:int(parts[0],16) for line in symbol_text.splitlines() if len(parts:=line.split())==3}
    program=(out/'target.bin').read_bytes()
    program+=bytes((-len(program))&3)
    if len(program)>=0x1f000:
        raise SystemExit('Target image exceeds layout or alignment bound')
    rom=bytearray((out/'bootstrap-baseline/32x-framebuffer-diagnostic.32x').read_bytes())
    host=(out/'host.bin').read_bytes()
    if len(host)>0x800:raise SystemExit('68000 diagnostic service exceeds reserved ROM region')
    rom[0x800:0x1000]=bytes(0x800);rom[0x800:0x800+len(host)]=host
    rom[0x1000:]=bytes(len(rom)-0x1000)
    rom[0x1000:0x1000+len(program)]=program
    struct.pack_into('>I',rom,0x3dc,len(program))
    for offset,size,value in [(0x120,48,'FIRST PERSON NAVIGATION PROTOTYPE'),
                              (0x150,48,'FIRST PERSON NAVIGATION PROTOTYPE'),
                              (0x180,14,'GM DIAG-0016'),(0x3c0,16,'NAVIGATION')]:
        rom[offset:offset+size]=value.encode().ljust(size,b' ')
    rom_end=nav_offset+len(nav_data)
    rom.extend(bytes((rom_end+0x1ffff)//0x20000*0x20000-len(rom)))
    rom[0x20000:0x20000+len(scene_data)]=scene_data
    if texture_data:rom[texture_offset:texture_offset+len(texture_data)]=texture_data
    rom[bvh_offset:bvh_offset+len(bvh_data)]=bvh_data
    rom[nav_offset:nav_offset+len(nav_data)]=nav_data
    if args.bad_bvh:rom[bvh_offset+64+12]^=128
    if args.bad_textures:
        if not texture_data:raise SystemExit('Invalid-texture control requires an explicit packet')
        rom[texture_offset+64+7]^=2
    if args.bad_scene:rom[0x20000]^=1
    struct.pack_into('>I',rom,0x1a4,len(rom)-1)
    checksum=sum(struct.unpack('>'+str((len(rom)-512)//2)+'H',rom[512:]))&65535
    struct.pack_into('>H',rom,0x18e,checksum)
    destination=out/'32x-navigation-prototype.32x';destination.write_bytes(rom)
    if any(digest(ROOT/relative)!=expected for relative,expected in source_hashes.items()):
        raise SystemExit('Source changed during candidate build; no completion receipt written')
    receipt={'rom':destination.name,'sha256':digest(destination),'size':len(rom),
             'target_binary_bytes':len(program),'runtime_translation_units':len(runtime_sources),
             'bss_bytes':symbols['__bss_end']-symbols['__bss_start'],
             'static_ram_end_offset':symbols['__bss_end']-0x06000000,
             'reserved_stack_bytes':16384,'stack_top':0x0603f000,
             'undefined_symbols':undefined.strip(),'libc_linked':False,'libgcc_linked':True,
             'libgcc_sha256':digest(libgcc),
             'navigation_sha256':args.navigation_sha256,'navigation_bytes':len(nav_data),'navigation_rom_offset':nav_offset,
             'scene_sha256':args.scene_sha256,'scene_bytes':len(scene_data),'source_vertices':scene_vertices,'source_triangles':scene_triangles,'bad_scene_control':args.bad_scene,
             'textures_sha256':args.textures_sha256,'textures_bytes':len(texture_data),'textures_rom_offset':texture_offset,'quality_modes':3 if texture_data else 1,
             'bad_textures_control':args.bad_textures,
             'bvh_sha256':args.bvh_sha256,'bvh_bytes':len(bvh_data),'bvh_rom_offset':bvh_offset,'bvh_nodes':bvh_nodes,'bvh_depth':bvh_depth,'bad_bvh_control':args.bad_bvh,
             'frozen_timer_control':args.freeze_timer,
             'startup_gap_control':args.inject_startup_gap,'skip_epoch_control':args.skip_timer_epoch,
             'runtime_gap_control':args.inject_runtime_gap,
             'cache_enabled':not args.cache_disabled,
             'compiler_source_sha256':lock['gcc_source_sha256'],
             'toolchain_lock_sha256':digest(ROOT/'diagnostic-c/toolchain-lock.json'),
             'sources':source_hashes,
             'prior_build_source_sha256':digest(ROOT/'diagnostic/build.py'),
             'bootstrap_sha256':args.bootstrap_sha256,'status':'First-person navigation prototype; engineering motion tuning, incomplete player physics/gameplay; source topology preserved'}
    (out/'candidate-receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
    # Absolute execution paths belong only beside the ignored candidate.
    (out/'commands.private.json').write_text(json.dumps(commands,indent=2)+'\n')
    print(json.dumps({key:receipt[key] for key in ('rom','sha256','size','target_binary_bytes')}))

if __name__=='__main__':
    main()
