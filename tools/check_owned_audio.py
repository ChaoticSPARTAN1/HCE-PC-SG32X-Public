"""Inspect owned sound records and qualify supported PCM decoding without mixing."""
from pathlib import Path
import argparse
import hashlib
import json
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from installer import audio_codec, audio_source, bitmaps, cache, core, inputs
from installer.layouts import LayoutCatalog


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--xbox-input', required=True)
    parser.add_argument('--pc-input', required=True)
    parser.add_argument('--cache', action='append', help='Explicit diagnostic cache alias; default all source caches')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    inputs._reject_reparse(args.output)
    output = args.output.resolve()
    if output.exists() or not any(output.is_relative_to(ROOT / name) for name in ('build', 'private')):
        raise SystemExit('Use a new ignored project build/ or private/ directory')
    context = core.StageContext(core.Plan(args.xbox_input, args.pc_input, str(output)))
    result = core.hash_inputs(context, core.Cancellation())
    if result.status != core.Status.OK:
        raise SystemExit(result.status.value + ': ' + result.detail)
    expected = {f['alias']: f['sha256'] for f in context.state['input_manifest']['files']}
    observations = context.state['observations']
    sounds = next(o for o in observations if o.file.resource_type == 2)
    selected = [o for o in observations if not o.file.resource_type and
                (args.cache is None or o.file.alias in args.cache)]
    if args.cache and set(args.cache) != {o.file.alias for o in selected}:
        raise SystemExit('Requested diagnostic cache alias is absent')
    schemas, scenes, decoded = LayoutCatalog(), [], {}
    started = time.monotonic()
    with bitmaps.ResourceSession(sounds, expected[sounds.file.alias], resource_type=2) as external:
        for observation in selected:
            document = cache.read_cache(observation, expected[observation.file.alias])
            records = []
            for tag in document.tags:
                if tag.group != 'snd!':
                    continue
                sound = audio_source.decode_sound(document, tag.datum, schemas, external)
                summary = sound.summary()
                summary['decoded'] = []
                for perm in sound.permutations:
                    encoded_sha = hashlib.sha256(perm.samples).hexdigest()
                    key = f'{perm.encoding}:{sound.channels}:{encoded_sha}'
                    if key not in decoded:
                        try:
                            pcm = audio_codec.decode_pcm16(perm.samples, perm.encoding, sound.channels)
                        except audio_codec.AudioUnsupported as error:
                            decoded[key] = {'supported': False, 'reason': str(error)}
                        else:
                            decoded[key] = {'supported': True, 'pcm_bytes': len(pcm),
                                            'frames': len(pcm) // (2 * sound.channels),
                                            'pcm_sha256': hashlib.sha256(pcm).hexdigest()}
                    summary['decoded'].append({'pitch_range': perm.pitch_range,
                                                'permutation': perm.permutation, 'key': key})
                records.append(summary)
            scenes.append({'alias': observation.file.alias, 'sounds': records})
            print(observation.file.alias + ': ' + str(len(records)) + ' source sounds inspected', flush=True)
    report = {'source_manifest_digest': context.state['source_manifest_digest'], 'caches': scenes,
              'decoded_streams': decoded, 'elapsed_seconds': round(time.monotonic() - started, 3),
              'scope': 'original parameters/bytes and supported source-rate PCM; no resampling, mixer, PWM or playable audio acceptance'}
    output.mkdir(parents=True)
    (output / 'audio-summary.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps({'caches': len(scenes), 'sounds': sum(len(s['sounds']) for s in scenes),
                      'unique_streams': len(decoded), 'supported_streams': sum(d['supported'] for d in decoded.values()),
                      'elapsed_seconds': report['elapsed_seconds']}))
    return 0


if __name__ == '__main__':raise SystemExit(main())
