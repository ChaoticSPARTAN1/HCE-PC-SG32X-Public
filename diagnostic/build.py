"""Build the independent framebuffer diagnostic from explicit local tools/inputs."""
from pathlib import Path
import argparse
import hashlib
import json
import struct
import subprocess

ROOT = Path(__file__).resolve().parents[1]

# Original five-column diagnostic letterforms; no external font asset is used.
LETTERS = {
    'A': [14,17,17,31,17,17,17], 'B': [30,17,17,30,17,17,30],
    'C': [14,17,16,16,16,17,14], 'D': [30,17,17,17,17,17,30],
    'E': [31,16,16,30,16,16,31], 'F': [31,16,16,30,16,16,16],
    'G': [14,17,16,23,17,17,15], 'H': [17,17,17,31,17,17,17],
    'I': [31,4,4,4,4,4,31], 'J': [7,2,2,2,18,18,12],
    'K': [17,18,20,24,20,18,17], 'L': [16,16,16,16,16,16,31],
    'M': [17,27,21,21,17,17,17], 'N': [17,25,21,19,17,17,17],
    'O': [14,17,17,17,17,17,14], 'P': [30,17,17,30,16,16,16],
    'Q': [14,17,17,17,21,18,13], 'R': [30,17,17,30,20,18,17],
    'S': [15,16,16,14,1,1,30], 'T': [31,4,4,4,4,4,4],
    'U': [17,17,17,17,17,17,14], 'V': [17,17,17,17,17,10,4],
    'W': [17,17,17,21,21,21,10], 'X': [17,17,10,4,10,17,17],
    'Y': [17,17,10,4,4,4,4], 'Z': [31,1,2,4,8,16,31],
    '0': [14,17,19,21,25,17,14], '1': [4,12,4,4,4,4,14],
    '2': [14,17,1,2,4,8,31], '3': [30,1,1,14,1,1,30],
    '4': [2,6,10,18,31,2,2], '5': [31,16,16,30,1,1,30],
    '6': [14,16,16,30,17,17,14], '7': [31,1,2,4,8,8,8],
    '8': [14,17,17,14,17,17,14], '9': [14,17,17,15,1,1,14],
    '-': [0,0,0,31,0,0,0], ' ': [0]*7,
}

def picture():
    image = bytearray([1] * (320*224))
    def box(x, y, w, h, color):
        assert 0 <= x <= 320-w and 0 <= y <= 224-h
        for row in range(y, y+h):
            image[row*320+x:row*320+x+w] = bytes([color])*w
    def text(x, y, message, color=5, scale=1):
        for char in message:
            for row, bits in enumerate(LETTERS[char]):
                for col in range(5):
                    if bits & (1 << (4-col)):
                        box(x+col*scale, y+row*scale, scale, scale, color)
            x += 6*scale
    for top, accent, label in [(0,6,'A'),(112,7,'B')]:
        box(0,top,320,2,accent)
        for x in range(0,320,16):
            box(x,top+2,1,108,3)
        for y in range(top+16,top+112,16):
            box(0,y,320,1,3)
        text(16,top+10,'32X HELLO WORLD',accent,2)
        text(16,top+32,'SH2 FRAMEBUFFER - REGION '+label)
        text(16,top+44,'SOURCE INDEPENDENT DIAGNOSTIC')
        text(16,top+58,'FRAME BITS 0 TO 15 - LSB LEFT')
        text(16,top+102,'NO GAME ASSETS - NO GAME FPS CLAIM',14)
        box(16,top+70,192,8,2)
        box(16,top+90,288,8,2)
        for index in range(8):
            box(224+index*10,top+68,10,12,8+index)
    return image

def sha(data):
    return hashlib.sha256(data).hexdigest()

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sh-tools', type=Path, required=True)
    parser.add_argument('--md-tools', type=Path, required=True)
    parser.add_argument('--bootstrap', type=Path, required=True)
    parser.add_argument('--bootstrap-sha256', required=True)
    parser.add_argument('--output', type=Path, default=ROOT/'build'/'diagnostic')
    args = parser.parse_args()
    source = ROOT/'diagnostic'
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with args.bootstrap.open("rb") as stream:
        boot = stream.read(0x411)
    if len(boot) != 0x410 or sha(boot) != args.bootstrap_sha256.lower():
        raise SystemExit('External startup length or SHA-256 mismatch')
    sh_tools, md_tools = args.sh_tools.resolve(), args.md_tools.resolve()
    lock = json.loads((source/'toolchain-lock.json').read_text())
    for group, directory in [('sh',sh_tools),('md',md_tools)]:
        for name, expected in lock[group]['files'].items():
            if sha((directory/name).read_bytes()) != expected:
                raise SystemExit('Pinned tool mismatch: '+name)
    def run(tool, *params):
        subprocess.run([str(tool), *map(str,params)],cwd=output,check=True)
    (output/'picture.raw').write_bytes(picture())
    run(sh_tools/'sh-elf-as.exe','--big','--isa=sh2','--small',source/'master.s','-o','master.o')
    run(sh_tools/'sh-elf-ld.exe','-EB','-T',source/'sh2.ld','master.o','-o','master.elf')
    run(sh_tools/'sh-elf-objcopy.exe','-O','binary','master.elf','master.bin')
    run(md_tools/'as.exe','-m68000','--register-prefix-optional',source/'host.s','-o','host.o')
    run(md_tools/'ld.exe','-e','entry','-Ttext=0x800','--oformat=binary','host.o','-o','host.bin')
    program = (output/'master.bin').read_bytes()
    host = (output/'host.bin').read_bytes()
    assert len(host) <= 0x800 and len(program) < 0x3e000
    rom = bytearray(0x20000)
    def u32(offset, value):
        struct.pack_into('>I',rom,offset,value)
    def string(offset, size, value):
        raw = value.encode('ascii')
        assert len(raw) <= size
        rom[offset:offset+size] = raw.ljust(size,b' ')
    for offset in range(0,0x100,4):
        u32(offset,0x3f0)
    u32(0,0x1000000)
    string(0x100,16,'SEGA 32X')
    string(0x110,16,'DIAGNOSTIC 2026')
    string(0x120,48,'32X SOURCE INDEPENDENT FRAMEBUFFER DIAGNOSTIC')
    string(0x150,48,'32X SOURCE INDEPENDENT FRAMEBUFFER DIAGNOSTIC')
    string(0x180,14,'GM DIAG-0001')
    string(0x190,16,'J')
    u32(0x1a0,0);u32(0x1a4,len(rom)-1)
    u32(0x1a8,0xff0000);u32(0x1ac,0xffffff)
    string(0x1b0,0x40,'')
    string(0x1f0,16,'JUE')
    # Adapter BIOS vector redirection uses six-byte jump-table entries.
    for offset in range(0x200,0x3c0,6):
        rom[offset:offset+2] = b'\x4e\xf9'
        u32(offset+2,0x880806)
    rom[0x200:0x202] = b'\x4e\xf9';u32(0x202,0x880800)
    string(0x3c0,16,'32X DIAGNOSTIC')
    for offset,value in [(0x3d0,0),(0x3d4,0x1000),(0x3d8,0),(0x3dc,len(program)),
                         (0x3e0,0x06000240),(0x3e4,0x06000244),(0x3e8,0x06000000),(0x3ec,0x06000120)]:
        u32(offset,value)
    rom[0x3f0:0x800] = boot
    rom[0x800:0x800+len(host)] = host
    rom[0x1000:0x1000+len(program)] = program
    checksum = sum(struct.unpack('>'+str((len(rom)-0x200)//2)+'H',rom[0x200:])) & 0xffff
    struct.pack_into('>H',rom,0x18e,checksum)
    destination = output/'32x-framebuffer-diagnostic.32x'
    destination.write_bytes(rom)
    receipt = {'rom':destination.name,'sha256':sha(rom),'size':len(rom),
               'bootstrap_sha256':sha(boot),'bootstrap_size':len(boot),
               'sh2_program_size':len(program),'host_program_size':len(host),
               'genesis_checksum':f'{checksum:04x}',
               'sources':{p.name:sha(p.read_bytes()) for p in source.iterdir() if p.is_file()},
               'toolchain_lock_sha256':sha((source/'toolchain-lock.json').read_bytes()),
               'scope':'Independent SH2 indexed8 diagnostic; no game runtime or assets'}
    (output/'build-receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps({k:receipt[k] for k in ('rom','sha256','size')}))

if __name__ == '__main__':
    main()
