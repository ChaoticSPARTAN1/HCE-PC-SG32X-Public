"""Extend the pinned video capture with checksum-protected occlusion counters."""
from pathlib import Path
import hashlib

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'diagnostic-divide/capture.py'
PIN = '2cb9a1670929c115e4c649e9c90614bb78e346d945cd88e0a958afe5b34acf03'


def main():
    if hashlib.sha256(BASE.read_bytes()).hexdigest() != PIN:
        raise SystemExit('Base capture identity changed; review the extension before reuse')
    source = BASE.read_text()
    before = "record=dict(zip(FIELDS,values));record['observed_emulator_frame']=index;records.append(record)"
    after = """record=dict(zip(FIELDS,values));record['observed_emulator_frame']=index
                metrics=words(C.string_at(ram+0xb000+len(records)*24,24))
                check=0
                for value in metrics:check^=value
                if metrics[0] not in (0x4f434331,0x4f434332) or metrics[1]!=len(records) or check or metrics[3]>metrics[2]:
                    raise SystemExit('Occlusion telemetry did not commit coherently')
                record.update(occlusion_tests=metrics[2],occlusion_hidden=metrics[3],occlusion_reads=metrics[4],
                              coverage_counter_scope='executed samples excluding pre-culled triangles' if metrics[0]==0x4f434332 else 'all original triangle coverage preserved')
                records.append(record)"""
    if source.count(before) != 1:
        raise SystemExit('Capture extension context mismatch')
    source = source.replace(before, after)
    before = "    (out/'emulator-receipt.json').write_text("
    if source.count(before) != 1:
        raise SystemExit('Capture receipt context mismatch')
    source = source.replace(before, "    receipt['occlusion_capture_sha256']=digest(OCCLUSION_WRAPPER)\n" + before)
    namespace = {'__file__': str(BASE), '__name__': '__main__', 'OCCLUSION_WRAPPER': Path(__file__).resolve()}
    exec(compile(source, str(BASE), 'exec'), namespace)


if __name__ == '__main__':main()
