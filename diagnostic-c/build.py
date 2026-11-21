"""Build a separate freestanding SH2 C candidate without changing earlier proof."""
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
    parser.add_argument('--force-test-failure',action='store_true')
    args=parser.parse_args()
    source=ROOT/'diagnostic-c';out=args.output.resolve()
    if (out/'candidate-receipt.json').exists():
        raise SystemExit('Candidate already finalized; use a fresh output directory')
    out.mkdir(parents=True,exist_ok=True)
    runtime_sources=sorted((ROOT/'runtime/src').glob('*.c'))
    input_sources=[*source.glob('*'),*runtime_sources,*list((ROOT/'runtime/include/port').glob('*.h')),
                   *list((ROOT/'diagnostic').glob('*'))]
    input_sources=[path for path in input_sources if path.is_file()]
    source_hashes={str(path.relative_to(ROOT)):digest(path) for path in input_sources}
    snapshot=out/'source'
    for path in input_sources:
        target=snapshot/path.relative_to(ROOT)
        target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(path,target)
    compiler_root=args.compiler_root.resolve()
    lock=json.loads((source/'toolchain-lock.json').read_text())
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
           '-fdata-sections','-O2','-Wall','-Wextra','-Werror','-I',snapshot/'runtime/include','-I',out]
    if args.force_test_failure:
        flags+=['-DDIAGNOSTIC_FORCE_TEST_FAILURE=1']
    objects=[]
    for path in [source/'main.c',source/'memory.c',*runtime_sources]:
        obj=out/(('diagnostic_' if path.parent==source else 'runtime_')+path.stem+'.o')
        run([compiler,*flags,'-c',snapshot/path.relative_to(ROOT),'-o',obj]);objects.append(obj)
    run([sh/'sh-elf-as.exe','--big','--isa=sh2','--small',snapshot/'diagnostic-c/start.s','-o',out/'start.o'])
    libgcc=compiler_root/'lib/gcc/sh-elf/15.2.0/libgcc.a'
    run([sh/'sh-elf-ld.exe','-EB','--gc-sections','-T',snapshot/'diagnostic-c/sh2.ld',out/'start.o',*objects,libgcc,
         '-Map',out/'target.map','-o',out/'target.elf'])
    run([sh/'sh-elf-objcopy.exe','-O','binary',out/'target.elf',out/'target.bin'])
    undefined=subprocess.check_output([str(compiler_root/'bin/sh-elf-nm.exe'),'-u',str(out/'target.elf')],text=True)
    if undefined.strip():
        raise SystemExit('Target has unresolved library/helper symbols: '+undefined)
    program=(out/'target.bin').read_bytes()
    program+=bytes((-len(program))&3)
    if len(program)>=0x3d000:
        raise SystemExit('Target image exceeds layout or alignment bound')
    rom=bytearray((out/'bootstrap-baseline/32x-framebuffer-diagnostic.32x').read_bytes())
    rom[0x1000:]=bytes(len(rom)-0x1000)
    rom[0x1000:0x1000+len(program)]=program
    struct.pack_into('>I',rom,0x3dc,len(program))
    for offset,size,value in [(0x120,48,'32X NATIVE C CONTRACT DIAGNOSTIC'),
                              (0x150,48,'32X NATIVE C CONTRACT DIAGNOSTIC'),
                              (0x180,14,'GM DIAG-0003'),(0x3c0,16,'32X NATIVE C')]:
        rom[offset:offset+size]=value.encode().ljust(size,b' ')
    checksum=sum(struct.unpack('>'+str((len(rom)-512)//2)+'H',rom[512:]))&65535
    struct.pack_into('>H',rom,0x18e,checksum)
    destination=out/'32x-native-c-diagnostic.32x';destination.write_bytes(rom)
    if any(digest(ROOT/relative)!=expected for relative,expected in source_hashes.items()):
        raise SystemExit('Source changed during candidate build; no completion receipt written')
    receipt={'rom':destination.name,'sha256':digest(destination),'size':len(rom),
             'target_binary_bytes':len(program),'runtime_translation_units':len(runtime_sources),
             'undefined_symbols':undefined.strip(),'libc_linked':False,'libgcc_linked':True,
             'libgcc_sha256':digest(libgcc),
             'forced_test_failure':args.force_test_failure,
             'compiler_source_sha256':lock['gcc_source_sha256'],
             'toolchain_lock_sha256':digest(source/'toolchain-lock.json'),
             'sources':source_hashes,
             'prior_build_source_sha256':digest(ROOT/'diagnostic/build.py'),
             'bootstrap_sha256':args.bootstrap_sha256,'status':'Independent C diagnostic, not a game build'}
    (out/'candidate-receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
    # Absolute execution paths belong only beside the ignored candidate.
    (out/'commands.private.json').write_text(json.dumps(commands,indent=2)+'\n')
    print(json.dumps({key:receipt[key] for key in ('rom','sha256','size','target_binary_bytes')}))

if __name__=='__main__':
    main()
