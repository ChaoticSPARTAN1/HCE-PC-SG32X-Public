"""Capture actual fixed-camera renderer frames and compare target telemetry."""
import argparse
import hashlib
import json
from pathlib import Path
import runpy


ROOT = Path(__file__).resolve().parents[1]
PREVIEW = ROOT / 'build/candidate016-final/source/diagnostic-navigation-timer/preview.py'


def capture(args):
    out = args.output.resolve()
    if not out.is_relative_to(ROOT / 'captures') or out.exists():
        raise SystemExit('Use a fresh private capture directory')
    out.mkdir(parents=True)
    receipt = json.loads((args.candidate / 'benchmark-receipt.json').read_text())
    rom = args.candidate / 'renderer-benchmark.32x'
    if hashlib.sha256(rom.read_bytes()).hexdigest() != receipt['rom_sha256']:
        raise SystemExit('Benchmark ROM pin mismatch')
    pins = json.loads((ROOT / 'build/candidate016-final/candidate-receipt.json').read_text())
    if hashlib.sha256(PREVIEW.read_bytes()).hexdigest() != pins['sources'][r'diagnostic-navigation-timer\preview.py']:
        raise SystemExit('Frozen preview source pin mismatch')
    source = PREVIEW.read_text()
    replace = runpy.run_path(str(ROOT / 'runtime/game_render/integrate.py'))['replace_once']
    source = replace(source, 'ROOT=Path(__file__).resolve().parents[1]', f'ROOT=Path({str(ROOT)!r})')
    source = replace(source, '    for frame in range(1,16001):', '    for frame in range(1,48001):')
    source = replace(source, '        words=[]', '''
        if len(records) == 49: break
        words=[]''')
    source = replace(source, '            elif last_frame>=3:break', '''
            else:
                body = raw[68*w*2:200*w*2]
                records[-1]['world_video_sha256'] = hashlib.sha256(body).hexdigest()
                if last_frame <= {image_bound}:
                    rgb=bytes(c for v in array.array('H',raw) for c in (((v>>11)&31)*255//31,((v>>5)&63)*255//63,(v&31)*255//31))
                    Image.frombytes('RGB',(w,h),rgb).save(out/f'case-{words[2]:02d}.png')
                if last_frame >= 49: break'''.replace('{image_bound}', '48' if receipt.get('stationary_cache') else '24'))
    patched = out / 'capture-driver.private.py'
    patched.write_text(source, encoding='utf-8')
    import subprocess
    import sys
    subprocess.run([sys.executable, '-B', str(patched), '--core', str(ROOT / 'tools-local/picodrive/picodrive_libretro.dll'),
                    '--rom', str(rom), '--output', str(out), '--region', args.region, '--drc', args.drc],
                   cwd=ROOT, check=True)
    result = json.loads((out / 'preview-receipt.json').read_text())
    records = result['records']
    copies = 2 if receipt.get('stationary_cache') else 1
    if len(records) != 49 or [record['words'][2] for record in records] != [(i // copies) % 24 for i in range(49)]:
        raise SystemExit('Benchmark capture did not contain all 24 cases twice')
    summary = []
    for i, rec in enumerate(records[:-1]):
        w = rec['words']
        after = records[i + 1]['words']
        summary.append({
            'case': w[2], 'mode': w[3] & 15, 'width': 160 if w[3] & 16 else 80,
            'views': (w[3] >> 8) & 15, 'primary_camera': 1 - (w[2] & 1),
            'render_ticks': w[4], 'clear_ticks': w[5], 'cull_ticks': w[6],
            'transform_ticks': w[7], 'clip_ticks': w[8], 'raster_ticks': w[9],
            'faces': w[10], 'transformed': w[11], 'cache_hits': w[12],
            'projected': w[13], 'covered': w[14], 'color_hash': w[15], 'depth_hash': w[16],
            'stack_bytes': w[17] >> 16, 'next_cadence_ticks': after[19],
            'restored_views': w[18] if receipt.get('stationary_cache') else 0,
            'ticks_per_second': w[20], 'max_poll_delta_ticks': w[21],
            'emulator_frames': rec['emulator_frame'] - records[i - 1]['emulator_frame'] if i else None,
            'world_video_sha256': rec['world_video_sha256'],
        })
    (out / 'renderer-report.json').write_text(json.dumps({'rom_sha256': receipt['rom_sha256'], 'region': args.region,
        'drc': args.drc, 'scope': 'Fixed-camera renderer diagnostic without gameplay, input work or physical timing',
        'records': summary}, indent=2) + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--region', choices=['US', 'Europe'], default='US')
    parser.add_argument('--drc', choices=['enabled', 'disabled'], default='disabled')
    capture(parser.parse_args())


if __name__ == '__main__':
    main()
