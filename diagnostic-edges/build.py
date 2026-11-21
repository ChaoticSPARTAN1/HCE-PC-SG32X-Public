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
    parser.add_argument('--baseline',type=Path,required=True)
    parser.add_argument('--baseline-receipt-sha256',required=True)
    parser.add_argument('--software-divide',action='store_true')
    parser.add_argument('--bad-divide',action='store_true')
    parser.add_argument('--reference-edges',action='store_true')
    parser.add_argument('--bad-edges',action='store_true')
    parser.add_argument('--edge-threshold',type=int,default=256)
    args=parser.parse_args()
    source=ROOT/'diagnostic-edges';out=args.output.resolve()
    if not out.is_relative_to(ROOT/'build'):raise SystemExit('Candidate output must remain in the owning build directory')
    if (out/'candidate-receipt.json').exists():
        raise SystemExit('Candidate already finalized; use a fresh output directory')
    out.mkdir(parents=True,exist_ok=True)
    baseline=args.baseline.resolve();baseline_receipt=baseline/'candidate-receipt.json'
    if not baseline.is_relative_to(ROOT/'build') or digest(baseline_receipt)!=args.baseline_receipt_sha256:raise SystemExit('Explicit baseline receipt pin mismatch')
    base=json.loads(baseline_receipt.read_text());base_source=(baseline/'source').resolve()
    base_inventory={relative.replace('\\','/'):expected for relative,expected in base['baseline_sources'].items()}
    base_inventory.update({relative.replace('\\','/'):expected for relative,expected in base['sources'].items()})
    for relative,entry in base['division_integration'].items():base_inventory[relative.replace('\\','/')]=entry['integrated_sha256']
    runtime_sources=[ROOT/'runtime/raster/raster.c',ROOT/'runtime/view/view.c',ROOT/'runtime/culling/culling.c',ROOT/'runtime/divide/divide.c',ROOT/'runtime/scan_edges/scan_edges.c']
    input_sources=[*source.glob('*'),*list((ROOT/'runtime/scan_edges').glob('*'))]
    input_sources=[path for path in input_sources if path.is_file()]
    source_hashes={str(path.relative_to(ROOT)):digest(path) for path in input_sources}
    snapshot=out/'source'
    for relative,expected in base_inventory.items():
        path=(base_source/relative).resolve();target=(snapshot/relative).resolve()
        if not path.is_relative_to(base_source) or not target.is_relative_to(snapshot) or digest(path)!=expected:raise SystemExit('Frozen baseline source mismatch')
        target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(path,target)
    for path in input_sources:
        target=snapshot/path.relative_to(ROOT)
        target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(path,target)
    integrate=runpy.run_path(str(snapshot/'diagnostic-edges/integrate.py'))['integrate']
    integration={} if args.reference_edges else integrate(snapshot)
    (out/'edge-integration.json').write_text(json.dumps(integration,indent=2)+'\n')
    scene=args.scene.resolve()
    if not scene.is_relative_to(ROOT/'build') or digest(scene)!=args.scene_sha256:raise SystemExit('Scene input pin mismatch')
    scene_data=scene.read_bytes()
    if len(scene_data)<64 or scene_data[:4]!=b'WLD5':raise SystemExit('Invalid scene envelope')
    if args.scene_sha256!=base['scene_sha256'] or args.textures_sha256!=base['textures_sha256'] or args.bvh_sha256!=base['bvh_sha256']:raise SystemExit('Division comparison requires unchanged source scene, textures and hierarchy')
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
    with (out/'scene-config.h').open('a') as config:
        config.write(f'#define DIVIDE_ACCELERATION_ENABLED {0 if args.software_divide else 1}\n#define DIVIDE_CONTROL_BAD {1 if args.bad_divide else 0}\n')
    compiler_root=args.compiler_root.resolve()
    lock=json.loads((snapshot/'diagnostic-c/toolchain-lock.json').read_text())
    for relative,expected in lock['compiler_files'].items():
        path=(compiler_root/relative).resolve()
        if not path.is_relative_to(compiler_root) or digest(path)!=expected:
            raise SystemExit('Native compiler pin mismatch: '+relative)
    bootstrap_args=['--sh-tools',str(args.sh_tools.resolve()),'--md-tools',str(args.md_tools.resolve()),
                    '--bootstrap',str(args.bootstrap.resolve()),'--bootstrap-sha256',args.bootstrap_sha256]
    for relative,expected in base_inventory.items():
        if relative.replace('\\','/').startswith('diagnostic/') and digest(ROOT/relative)!=expected:raise SystemExit('Bootstrap build source differs from frozen baseline')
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
           '-fdata-sections','-O2','-Wall','-Wextra','-Werror','-I',snapshot/'runtime/raster','-I',snapshot/'runtime/view','-I',snapshot/'runtime/culling','-I',snapshot/'runtime/divide','-I',snapshot/'runtime/scan_edges','-I',snapshot/'diagnostic-raster','-I',out,'-fstack-usage']
    if args.freeze_timer:
        flags+=['-DBENCH_TIMER_FROZEN=1']
    if args.software_divide:flags+=['-DDIVIDE_FORCE_SOFTWARE=1']
    if args.bad_edges:flags+=['-DSCAN_FORCE_FAILURE=1']
    if not 1<=args.edge_threshold<=1000000:raise SystemExit('Invalid edge algorithm threshold')
    flags+=[f'-DSCAN_DDA_MIN_PIXELS={args.edge_threshold}']
    objects=[]
    for path in [source/'main.c',source/'scene.c',source/'textures.c',source/'bvh.c',source/'math_test.c',*[ROOT/'diagnostic-raster'/name for name in ('memory.c','timer.c','expand.c')],*runtime_sources]:
        obj=out/(('diagnostic_' if path.parent==source else 'runtime_')+path.stem+'.o')
        run([compiler,*flags,'-c',snapshot/path.relative_to(ROOT),'-o',obj]);objects.append(obj)
    cache_flags=['--defsym','BENCH_CACHE_DISABLED=1'] if args.cache_disabled else []
    run([sh/'sh-elf-as.exe','--big','--isa=sh2','--small',*cache_flags,snapshot/'diagnostic-edges/start.s','-o',out/'start.o'])
    libgcc=compiler_root/'lib/gcc/sh-elf/15.2.0/libgcc.a'
    run([sh/'sh-elf-ld.exe','-EB','--gc-sections','-T',snapshot/'diagnostic-edges/sh2.ld',out/'start.o',*objects,libgcc,
         '-Map',out/'target.map','-o',out/'target.elf'])
    run([sh/'sh-elf-objcopy.exe','-O','binary',out/'target.elf',out/'target.bin'])
    md=args.md_tools.resolve()
    run([md/'as.exe','-m68000','--register-prefix-optional',snapshot/'diagnostic-raster/host.s','-o',out/'host.o'])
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
    for offset,size,value in [(0x120,48,'PARTIAL SOURCE WORLD DIAGNOSTIC'),
                              (0x150,48,'PARTIAL SOURCE WORLD DIAGNOSTIC'),
                              (0x180,14,'GM DIAG-0011'),(0x3c0,16,'WORLD DIAGNOSTIC')]:
        rom[offset:offset+size]=value.encode().ljust(size,b' ')
    rom_end=bvh_offset+len(bvh_data)
    rom.extend(bytes((rom_end+0x1ffff)//0x20000*0x20000-len(rom)))
    rom[0x20000:0x20000+len(scene_data)]=scene_data
    if texture_data:rom[texture_offset:texture_offset+len(texture_data)]=texture_data
    rom[bvh_offset:bvh_offset+len(bvh_data)]=bvh_data
    if args.bad_bvh:rom[bvh_offset+64+12]^=128
    if args.bad_textures:
        if not texture_data:raise SystemExit('Invalid-texture control requires an explicit packet')
        rom[texture_offset+64+7]^=2
    if args.bad_scene:rom[0x20000]^=1
    struct.pack_into('>I',rom,0x1a4,len(rom)-1)
    checksum=sum(struct.unpack('>'+str((len(rom)-512)//2)+'H',rom[512:]))&65535
    struct.pack_into('>H',rom,0x18e,checksum)
    destination=out/'32x-world-diagnostic.32x';destination.write_bytes(rom)
    if any(digest(ROOT/relative)!=expected for relative,expected in source_hashes.items()):
        raise SystemExit('Source changed during candidate build; no completion receipt written')
    if digest(baseline_receipt)!=args.baseline_receipt_sha256 or any(digest(base_source/relative)!=expected for relative,expected in base_inventory.items()):raise SystemExit('Frozen baseline changed during edge build')
    receipt={'rom':destination.name,'sha256':digest(destination),'size':len(rom),
             'target_binary_bytes':len(program),'runtime_translation_units':len(runtime_sources),
             'bss_bytes':symbols['__bss_end']-symbols['__bss_start'],
             'static_ram_end_offset':symbols['__bss_end']-0x06000000,
             'reserved_stack_bytes':16384,'stack_top':0x0603f000,
             'undefined_symbols':undefined.strip(),'libc_linked':False,'libgcc_linked':True,
             'libgcc_sha256':digest(libgcc),
             'scene_sha256':args.scene_sha256,'scene_bytes':len(scene_data),'source_vertices':scene_vertices,'source_triangles':scene_triangles,'bad_scene_control':args.bad_scene,
             'textures_sha256':args.textures_sha256,'textures_bytes':len(texture_data),'textures_rom_offset':texture_offset,'quality_modes':3 if texture_data else 1,
             'bad_textures_control':args.bad_textures,
             'division_accelerated':not args.software_divide,'bad_division_control':args.bad_divide,'division_minimum_wait_cycles':39,
             'baseline_receipt_sha256':args.baseline_receipt_sha256,'baseline_rom_sha256':base['sha256'],'baseline_sources':base_inventory,'edge_integration':integration,'edge_dda':not args.reference_edges,'bad_edges_control':args.bad_edges,'edge_algorithm_threshold_pixels':args.edge_threshold,
             'bvh_sha256':args.bvh_sha256,'bvh_bytes':len(bvh_data),'bvh_rom_offset':bvh_offset,'bvh_nodes':bvh_nodes,'bvh_depth':bvh_depth,'bad_bvh_control':args.bad_bvh,
             'frozen_timer_control':args.freeze_timer,
             'cache_enabled':not args.cache_disabled,
             'compiler_source_sha256':lock['gcc_source_sha256'],
             'toolchain_lock_sha256':digest(ROOT/'diagnostic-c/toolchain-lock.json'),
             'sources':source_hashes,
             'prior_build_source_sha256':digest(ROOT/'diagnostic/build.py'),
             'bootstrap_sha256':args.bootstrap_sha256,'status':'Partial source geometry diagnostic; original topology; incomplete materials and camera interpretation; PortRenderer remains unimplemented'}
    (out/'candidate-receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
    # Absolute execution paths belong only beside the ignored candidate.
    (out/'commands.private.json').write_text(json.dumps(commands,indent=2)+'\n')
    print(json.dumps({key:receipt[key] for key in ('rom','sha256','size','target_binary_bytes')}))

if __name__=='__main__':
    main()
