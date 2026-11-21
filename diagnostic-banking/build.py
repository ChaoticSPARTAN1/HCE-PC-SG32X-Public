"""Build a source-independent native SSF window probe from pinned local tools."""

import argparse
from array import array
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys


SOURCE = Path(__file__).resolve().parent
ROOT = SOURCE.parent
sys.path.insert(0, str(ROOT))
from installer.game_banks import adapt_pad_host
PAGES = (7, 8, 9, 17, 27, 8, 7)
OFFSETS = (0, 1, 2, 0x1FFE, 0x1FFF, 0x20001, 0x7FFFC, 0x7FFFF)
PAGE_BYTES = 1 << 19
BOOTSTRAP_SHA256 = '1560453ebb511bfbec67be147c0c067f926c4012659bf8bf65d9478ae2ac7103'


def _digest(value):
    return hashlib.sha256(value).hexdigest()


def sample(page, offset):
    return (page * 37 + offset * 13 + (offset >> 8) * 7 + (offset >> 16) * 23) & 255


def signature():
    result = 0x6B71A3C5
    for page in PAGES:
        for offset in OFFSETS:
            result = ((result << 5) | (result >> 27)) & 0xFFFFFFFF
            result ^= sample(page, offset) | page << 8
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--corrupt', action='store_true', help='Alter one far bank byte as a negative control')
    parser.add_argument('--plain-header', action='store_true', help='Disable explicit SSF selection for a control')
    parser.add_argument('--skip-write', action='store_true', help='Leave the original bank mapped')
    parser.add_argument('--runtime-service', action='store_true', help='Exercise the adapted native pad service')
    args = parser.parse_args()
    output = args.output.resolve()
    if not output.is_relative_to(ROOT / 'build') or output.exists():
        parser.error('Use a new ignored build directory')
    if args.runtime_service and args.skip_write:
        parser.error('Skip-write control uses the isolated service')
    output.mkdir(parents=True)
    local = ROOT / 'tools-local'
    sh = local / 'sh-elf/bin'
    md = local / 'sgdk/bin'
    native = local / 'sh2-c/install'
    lock = json.loads((ROOT / 'diagnostic/toolchain-lock.json').read_text(encoding='utf-8'))
    for group, directory in (('sh', sh), ('md', md)):
        for name, expected in lock[group]['files'].items():
            if _digest((directory / name).read_bytes()) != expected:
                raise SystemExit(f'Pinned tool mismatch: {name}')
    native_lock = json.loads((ROOT / 'diagnostic-c/toolchain-lock.json').read_text(encoding='utf-8'))
    for name, expected in native_lock['compiler_files'].items():
        if _digest((native / name).read_bytes()) != expected:
            raise SystemExit(f'Pinned native tool mismatch: {name}')

    def run(tool, *parameters):
        subprocess.run([str(tool), *map(str, parameters)], cwd=output, check=True)

    baseline = ROOT / 'diagnostic-navigation-timer/baseline'
    runtime = ROOT / 'runtime/game_banks'
    sources = [SOURCE / 'build.py', SOURCE / 'entry.s', SOURCE / 'host.s', SOURCE / 'main.c', baseline / 'sh2.ld']
    native_assembler = ['--defsym', 'BANK_RUNTIME_SERVICE=1'] if args.runtime_service else []
    run(sh / 'sh-elf-as.exe', '--big', '--isa=sh2', '--small', *native_assembler, SOURCE / 'entry.s', '-o', 'entry.o')
    compiler = native / 'bin/sh-elf-gcc.exe'
    flags = ('-m2', '-mb', '-std=c11', '-Os', '-Wall', '-Wextra', '-Werror', '-ffreestanding',
             '-fno-stack-protector', '-fstack-usage')
    runtime_flags = ['-DBANK_RUNTIME_SERVICE=1', '-I', runtime] if args.runtime_service else []
    run(compiler, *flags, *runtime_flags, '-c', SOURCE / 'main.c', '-o', 'main.o')
    extra_objects = []
    if args.runtime_service:
        run(compiler, *flags, '-c', runtime / 'banks.c', '-o', 'banks.o')
        extra_objects.extend(['banks.o', native / 'lib/gcc/sh-elf/15.2.0/libgcc.a'])
        sources.extend([runtime / 'banks.c', runtime / 'banks.h', runtime / 'bank_host.s', baseline / 'host.s',
                        baseline / 'pad_service.s', ROOT / 'installer/game_banks.py'])
    run(sh / 'sh-elf-ld.exe', '-EB', '-T', baseline / 'sh2.ld', 'entry.o', 'main.o', *extra_objects, '-o', 'target.elf')
    run(sh / 'sh-elf-objcopy.exe', '-O', 'binary', 'target.elf', 'target.bin')
    host_source = SOURCE / 'host.s'
    if args.runtime_service:
        host_source = output / 'adapted-host.s'
        edited = adapt_pad_host((baseline / 'host.s').read_text(encoding='utf-8'))
        probe = ('        move.l #0x42414e4b,0xff0860\n'
                 '        move.w 14(a4),0xff0864\n        move.w 8(a4),0xff0866\n'
                 '        move.w (a4),0xff0868\n        move.w 12(a4),0xff086a\n')
        edited = edited.replace('\nwait_ready:\n', '\nwait_ready:\n' + probe)
        edited = edited.replace('\nbank_idle_wait_active:\n', '\nbank_idle_wait_active:\n' + probe)
        host_source.write_text(edited, encoding='utf-8')
    md_assembler = ['--defsym', 'BANK_SKIP_WRITE=1'] if args.skip_write else []
    run(md / 'as.exe', '-m68000', '--register-prefix-optional', '-I', baseline, '-I', runtime,
        *md_assembler, host_source, '-o', 'host.o')
    run(md / 'ld.exe', '-e', 'entry', '-Ttext=0x800', '--oformat=binary', 'host.o', '-o', 'host.bin')

    template_root = ROOT / 'build/candidate016-final/bootstrap-baseline'
    template = (template_root / '32x-framebuffer-diagnostic.32x').read_bytes()
    expected = json.loads((template_root / 'build-receipt.json').read_text(encoding='utf-8'))['sha256']
    if _digest(template) != expected or _digest(template[0x3F0:0x800]) != BOOTSTRAP_SHA256:
        raise SystemExit('Owned bootstrap template identity mismatch')
    host, sh2 = (output / 'host.bin').read_bytes(), (output / 'target.bin').read_bytes()
    # Bootstrap copies complete longwords. Pad the final data section explicitly.
    sh2 += bytes(-len(sh2) & 3)
    if len(host) > 0x800 or len(sh2) >= 0x3A000:
        raise SystemExit('Native bootstrap program bounds exceeded')
    rom = bytearray(PAGE_BYTES * (max(PAGES) + 1))
    rom[:0x800] = template[:0x800]
    rom[0x800:0x800 + len(host)] = host
    rom[0x1000:0x1000 + len(sh2)] = sh2
    header = b'SEGA 32X' if args.plain_header else b'SEGA SSF'
    rom[0x100:0x110] = header.ljust(16, b' ')
    for offset in (0x120, 0x150):
        rom[offset:offset + 48] = b'32X SOURCE INDEPENDENT SSF BANK PROBE'.ljust(48, b' ')
    rom[0x180:0x18E] = b'GM BANK-0001'.ljust(14, b' ')
    rom[0x3C0:0x3D0] = b'32X BANK PROBE'.ljust(16, b' ')
    struct.pack_into('>I', rom, 0x1A4, len(rom) - 1)
    struct.pack_into('>I', rom, 0x3DC, len(sh2))
    for page in PAGES:
        for offset in OFFSETS:
            rom[page * PAGE_BYTES + offset] = sample(page, offset)
    if args.corrupt:
        rom[27 * PAGE_BYTES + OFFSETS[-1]] ^= 1
    checksum = array('H')
    checksum.frombytes(memoryview(rom)[0x200:])
    if sys.byteorder == 'little':
        checksum.byteswap()
    struct.pack_into('>H', rom, 0x18E, sum(checksum) & 65535)
    (output / 'ssf-bank-probe.32x').write_bytes(rom)
    receipt = {'rom_sha256': _digest(rom), 'rom_bytes': len(rom), 'template_sha256': expected,
               'owned_bootstrap_sha256': BOOTSTRAP_SHA256, 'header': header.decode('ascii'),
               'pages': PAGES, 'offsets': OFFSETS, 'page_bytes': PAGE_BYTES, 'mapper_register': 0xA130FF,
               'cache_through_window': 0x22380000, 'cached_window': 0x02380000,
               'expected_signature': signature(), 'negative_corrupt': args.corrupt,
               'plain_header': args.plain_header, 'skip_write': args.skip_write,
               'runtime_service': args.runtime_service, 'host_program_bytes': len(host), 'sh2_program_bytes': len(sh2),
               'actual_host_source_sha256': _digest(host_source.read_bytes()),
               'sources': {path.relative_to(ROOT).as_posix(): _digest(path.read_bytes()) for path in sources},
               'scope': 'Synthetic far bank bytes with native 68k/SH2 transactions'}
    (output / 'bank-build.json').write_text(json.dumps(receipt, indent=2) + '\n', encoding='ascii')
    print(json.dumps({key: receipt[key] for key in ('rom_sha256', 'rom_bytes', 'expected_signature')}))


if __name__ == '__main__':
    main()
