"""Rebuild a pinned division candidate with an isolated exact occlusion trial."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import runpy
import shutil
import struct
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--receipt-sha256', required=True)
    parser.add_argument('--compiler-root', type=Path, required=True)
    parser.add_argument('--sh-tools', type=Path, required=True)
    parser.add_argument('--md-tools', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--executed-counters', action='store_true',
                        help='Count only coverage actually visited after occlusion rejection')
    args = parser.parse_args()
    candidate, out = args.candidate.resolve(), args.output.resolve()
    if (not candidate.is_relative_to(ROOT / 'build') or not out.is_relative_to(ROOT / 'build') or
            out.exists() or digest(candidate / 'candidate-receipt.json') != args.receipt_sha256):
        raise SystemExit('Use a pinned frozen candidate and a new owning build directory')
    base = json.loads((candidate / 'candidate-receipt.json').read_text())
    if (not base['division_accelerated'] or base['bad_division_control'] or
            base['bad_scene_control'] or base['bad_textures_control'] or base['bad_bvh_control'] or
            base['frozen_timer_control'] or digest(candidate / base['rom']) != base['sha256']):
        raise SystemExit('A validated normal division baseline is required')
    expected = {name.replace('\\', '/'): value for name, value in base['baseline_sources'].items()}
    expected.update({name.replace('\\', '/'): value for name, value in base['sources'].items()})
    for name, recipe in base['division_integration'].items():
        expected[name.replace('\\', '/')] = recipe['integrated_sha256']
    actual = {str(p.relative_to(candidate / 'source')).replace('\\', '/')
              for p in (candidate / 'source').rglob('*') if p.is_file()}
    if actual != set(expected):
        raise SystemExit('Frozen source file set is incomplete or has unbound additions')
    for name, value in expected.items():
        if digest(candidate / 'source' / name) != value:
            raise SystemExit('Frozen source mismatch: ' + name)
    for name, key in (('world.bin', 'scene_sha256'), ('textures.bin', 'textures_sha256'), ('world.bvh', 'bvh_sha256')):
        if digest(candidate / name) != base[key]:
            raise SystemExit('Frozen source packet identity mismatch')
    compiler = args.compiler_root.resolve()
    sh, md = args.sh_tools.resolve(), args.md_tools.resolve()
    tool_lock = json.loads((candidate / 'source/diagnostic/toolchain-lock.json').read_text())
    compiler_lock = json.loads((candidate / 'source/diagnostic-c/toolchain-lock.json').read_text())
    for relative, value in compiler_lock['compiler_files'].items():
        if digest(compiler / relative) != value:
            raise SystemExit('Compiler identity mismatch')
    for folder, section in ((sh, 'sh'), (md, 'md')):
        for relative, value in tool_lock[section]['files'].items():
            if digest(folder / relative) != value:
                raise SystemExit('Assembler/linker identity mismatch')
    allowed = {compiler / 'bin/sh-elf-gcc.exe', *(sh / name for name in tool_lock['sh']['files']),
               *(md / name for name in tool_lock['md']['files'])}
    out.mkdir(parents=True)
    shutil.copytree(candidate / 'source', out / 'source')
    for name in ('font.h', 'scene-config.h', 'world.bin', 'textures.bin', 'world.bvh'):
        shutil.copy2(candidate / name, out / name)
    changes = runpy.run_path(str(ROOT / 'diagnostic-occlusion/integrate.py'))['integrate'](out / 'source', args.executed_counters)
    (out / 'occlusion-integration.json').write_text(json.dumps(changes, indent=2) + '\n', encoding='utf-8')
    baseline_commands = json.loads((candidate / 'commands.private.json').read_text())
    commands = []
    env = dict(os.environ)
    env['PATH'] = str(compiler / 'bin') + os.pathsep + env.get('PATH', '')
    for original in baseline_commands:
        if Path(original[0]).resolve() not in allowed:
            raise SystemExit('Unexpected tool in frozen command recipe')
        command = [str(out) + arg[len(str(candidate)):] if arg.startswith(str(candidate) + os.sep)
                   else arg for arg in original]
        destination = command[command.index('-o') + 1] if '-o' in command else (
            command[-1] if Path(command[0]).name == 'sh-elf-objcopy.exe' else None)
        if destination is None or not Path(destination).resolve().is_relative_to(out):
            raise SystemExit('Compile/link output escapes the new candidate')
        subprocess.run(command, cwd=out, env=env, check=True)
        commands.append(command)
    program = (out / 'target.bin').read_bytes()
    program += bytes((-len(program)) & 3)
    if len(program) >= 0x1f000:
        raise SystemExit('Diagnostic code exceeds its reserved region')
    rom = bytearray((candidate / base['rom']).read_bytes())
    rom[0x1000:0x20000] = bytes(0x1f000)
    rom[0x1000:0x1000 + len(program)] = program
    struct.pack_into('>I', rom, 0x3dc, len(program))
    rom[0x180:0x18e] = b'GM DIAG-0013'.ljust(14, b' ')
    struct.pack_into('>H', rom, 0x18e, sum(struct.unpack('>' + str((len(rom) - 512) // 2) + 'H', rom[512:])) & 65535)
    target = out / '32x-world-diagnostic.32x'
    target.write_bytes(rom)
    symbols = subprocess.check_output([str(compiler / 'bin/sh-elf-nm.exe'), '-n', str(out / 'target.elf')], text=True)
    values = {parts[2]: int(parts[0], 16) for line in symbols.splitlines() if len(parts := line.split()) == 3}
    undefined = subprocess.check_output([str(compiler / 'bin/sh-elf-nm.exe'), '-u', str(out / 'target.elf')], text=True)
    if undefined.strip() or values['__bss_end'] >= 0x0603b000:
        raise SystemExit('Unresolved code or static RAM overlaps reserved stack')
    receipt = dict(base)
    receipt.update(sha256=digest(target), target_binary_bytes=len(program),
                   bss_bytes=values['__bss_end'] - values['__bss_start'],
                   static_ram_end_offset=values['__bss_end'] - 0x06000000,
                   occlusion_baseline_sha256=base['sha256'],
                   occlusion_baseline_receipt_sha256=args.receipt_sha256,
                   occlusion_integration=changes,
                   coverage_counter_scope='executed samples excluding pre-culled triangles' if args.executed_counters else 'all original triangle coverage preserved',
                   sources={str(p.relative_to(out / 'source')): digest(p)
                            for p in (out / 'source').rglob('*') if p.is_file()},
                   experiment_sources={str(p.relative_to(ROOT)): digest(p)
                                       for p in (ROOT / 'diagnostic-occlusion').glob('*') if p.is_file()},
                   status='Unqualified exact occlusion experiment; native timing and correctness review required')
    if digest(candidate / 'candidate-receipt.json') != args.receipt_sha256:
        raise SystemExit('Baseline changed during build')
    if any(digest(candidate / 'source' / name) != value for name, value in expected.items()):
        raise SystemExit('Frozen baseline source changed during build')
    (out / 'commands.private.json').write_text(json.dumps(commands, indent=2) + '\n', encoding='utf-8')
    (out / 'candidate-receipt.json').write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'rom': target.name, 'sha256': receipt['sha256'], 'size': len(rom)}))


if __name__ == '__main__':main()
