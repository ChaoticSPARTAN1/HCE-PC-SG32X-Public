"""Compare eager and deferred texture access using the same banked ROM bytes."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compare(previous, candidate, compiler, out):
    reference = json.loads((previous / 'candidate-receipt.json').read_text())
    current = json.loads((candidate / 'candidate-receipt.json').read_text())
    rom = candidate / current['rom']
    if (reference['mapper'] != 'SSF' or current['mapper'] != 'SSF' or
            reference['assets'] != current['assets'] or
            digest(rom) != current['sha256'] or
            'deferred-banks' not in current['renderer_features']):
        raise ValueError('Expected identical banked asset packets and a deferred-bank candidate')

    snapshot = candidate / 'source'
    base = snapshot / 'diagnostic-navigation-timer/baseline'
    renderer = candidate / 'renderer'
    session = snapshot / 'runtime/game_session'
    banks = snapshot / 'runtime/game_banks'
    for filename, expected in current['renderer_files'].items():
        if digest(renderer / filename) != expected:
            raise ValueError(f'Candidate renderer changed: {filename}')
    if digest(previous / 'renderer/scene.c') != reference['renderer_files']['scene.c']:
        raise ValueError('Eager reference scene changed')

    flags = ['-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', '-ftrapv',
             '-fsanitize=undefined', '-fsanitize-undefined-trap-on-error', '-DCHECK_DEFERRED_BANKS']
    for path in (candidate, renderer, base, session, banks, snapshot / 'runtime/viewer_camera'):
        flags.extend(('-I', str(path)))
    env = dict(os.environ, PATH=str(compiler.parent) + os.pathsep + os.environ.get('PATH', ''))
    reference_object = out / 'eager.o'
    rename = [f'-D{name}=reference_{name}' for name in ('world_open', 'world_palette', 'world_camera', 'world_render')]
    subprocess.run([str(compiler), *flags, *rename, '-c', str(previous / 'renderer/scene.c'),
                    '-o', str(reference_object)], check=True, env=env)
    sources = [*(renderer / name for name in ('scene.c', 'view.c', 'raster.c')),
               base / 'bvh.c', base / 'culling.c', snapshot / 'runtime/viewer_camera/viewer_camera.c',
               session / 'banked_textures.c', session / 'cartridge.c', banks / 'banks.c',
               Path(__file__).with_name('reference.c')]
    executable = out / 'compare.exe'
    subprocess.run([str(compiler), *flags, *map(str, sources), str(reference_object),
                    '-o', str(executable)], check=True, env=env)
    result = subprocess.check_output([str(executable), str(rom)], text=True, env=env).strip()
    (out / 'receipt.json').write_text(json.dumps({'reference': reference['sha256'], 'candidate': current['sha256'],
                                               'result': result}, indent=2) + '\n', encoding='utf-8')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--previous', type=Path, required=True)
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--cc', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    previous, candidate, output = (path.resolve() for path in (args.previous, args.candidate, args.output))
    if not all(path.is_relative_to(ROOT / 'build') and path != ROOT / 'build'
               for path in (previous, candidate, output)):
        parser.error('Use private build directories')
    output.mkdir(parents=True, exist_ok=False)
    print(compare(previous, candidate, args.cc.resolve(), output))


if __name__ == '__main__':
    main()
