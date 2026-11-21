"""Bake an optional, receipt-bound source PVS packet from an installer map set."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from installer.game_render_visibility import bake_source_visibility


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def bake_map(folder, output):
    pins = json.loads((folder / 'map-receipt.json').read_text())
    records_file = folder / 'source-records.json'
    if digest(records_file) != pins['files'][records_file.name]['sha256']:
        raise ValueError('Source geometry and visibility records changed after map conversion')
    if digest(folder / 'world.bin') != pins['files']['world.bin']['sha256']:
        raise ValueError('Native scene packet changed after map conversion')
    records = json.loads(records_file.read_text())
    collision = SimpleNamespace(**records['collision'])
    collision.trees = tuple(SimpleNamespace(**tree) for tree in collision.trees)
    visibility = SimpleNamespace(**records['visibility'])
    geometry = SimpleNamespace(**records['geometry'])
    packet, receipt = bake_source_visibility(geometry, visibility, collision)
    output.mkdir()
    if packet is not None:
        (output / 'source.pvs').write_bytes(packet)
    receipt.update({'map_key': pins['key'], 'scene_sha256': pins['files']['world.bin']['sha256'],
                    'map_receipt_sha256': digest(folder / 'map-receipt.json')})
    (output / 'visibility-receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--maps', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--only', help='Optional single map key')
    args = parser.parse_args()
    source = args.maps.resolve()
    out = args.output.resolve()
    if not source.is_relative_to(ROOT / 'build') or not out.is_relative_to(ROOT / 'build') or out.exists():
        raise SystemExit('Use private build input and a fresh build output directory')
    folders = sorted(path for path in source.iterdir() if path.is_dir() and
                     (not args.only or path.name == args.only))
    if not folders:
        raise SystemExit('No matching installer maps')
    out.mkdir(parents=True)
    reports = [bake_map(folder, out / folder.name) for folder in folders]
    (out / 'visibility-set.json').write_text(json.dumps(reports, indent=2) + '\n')
    print(json.dumps({'maps': len(reports), 'included': sum(r['included'] for r in reports),
                      'bytes': sum(r.get('bytes', 0) for r in reports)}, indent=2))


if __name__ == '__main__':
    main()
