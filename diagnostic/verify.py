"""Rebuild twice and verify actual libretro output plus an SH2-halt control."""
from pathlib import Path
import argparse
import hashlib
import json
import struct
import subprocess
import sys
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sh-tools',type=Path,required=True)
    parser.add_argument('--md-tools',type=Path,required=True)
    parser.add_argument('--bootstrap',type=Path,required=True)
    parser.add_argument('--bootstrap-sha256',required=True)
    parser.add_argument('--core',type=Path,required=True)
    args = parser.parse_args()
    def run(script,*params):
        subprocess.run([sys.executable,'-B',str(ROOT/'diagnostic'/script),*map(str,params)],
                       cwd=ROOT,check=True)
    build_args = ['--sh-tools',args.sh_tools.resolve(),'--md-tools',args.md_tools.resolve(),
                  '--bootstrap',args.bootstrap.resolve(),'--bootstrap-sha256',args.bootstrap_sha256]
    paths = [ROOT/'build'/'diagnostic-clean-a',ROOT/'build'/'diagnostic-clean-b']
    for output in paths:
        run('build.py',*build_args,'--output',output)
    first = paths[0]/'32x-framebuffer-diagnostic.32x'
    second = paths[1]/first.name
    if first.read_bytes() != second.read_bytes():
        raise SystemExit('Independent rebuild outputs differ')
    runs = [('ntsc-pad3',[]),('pal-pad6',['--region','Europe','--pad','6 button pad']),
            ('ntsc-pad6-drc',['--pad','6 button pad','--drc','enabled'])]
    captures = ROOT/'captures'
    for name,options in runs:
        run('capture.py','--core',args.core.resolve(),'--rom',first,
            '--output',captures/('diagnostic-'+name),'--frames','600',*options)
    halted = bytearray(first.read_bytes())
    # Replace the SH2 entry branch with BRA self / NOP; retain valid cart checksum.
    halted[0x1240:0x1244] = bytes.fromhex('affe0009')
    struct.pack_into('>H',halted,0x18e,sum(struct.unpack('>'+str((len(halted)-512)//2)+'H',
                                                        halted[512:]))&65535)
    control = paths[0]/'sh2-halted-negative.32x';control.write_bytes(halted)
    run('capture.py','--core',args.core.resolve(),'--rom',control,
        '--output',captures/'diagnostic-negative-sh2-halted','--frames','600','--expect-static')
    negative = json.loads((captures/'diagnostic-negative-sh2-halted'/'emulator-receipt.json').read_text())
    assert negative['distinct_frame_hashes'] == 1
    black = Image.open(captures/'diagnostic-negative-sh2-halted'/'frame-0600.png')
    if black.getextrema() != ((0,0),(0,0),(0,0)):
        raise SystemExit('SH2 halt control did not produce black callback pixels')
    receipt = {'rom_sha256':hashlib.sha256(first.read_bytes()).hexdigest(),
               'rom_bytes':first.stat().st_size,'two_rebuilds_identical':True,
               'positive_runs':[name for name,_ in runs],
               'negative_control':'SH2 entry halted; one static video hash across 600 frames',
               'physical_hardware':'NOT RUN','game_performance':'NOT MEASURED'}
    (paths[0]/'verification.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps(receipt,indent=2))

if __name__ == '__main__':
    main()
