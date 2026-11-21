"""Verify target-generated SSF window and RV transaction evidence in PicoDrive."""

import argparse
import ctypes as C
import hashlib
import json
from pathlib import Path
import struct
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from diagnostic.capture import AUDIO, AV, BATCH, ENV, Game, INPUT, Info, POLL, VIDEO, Variable


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def unpack(data, swapped, fmt):
    if swapped:
        words = bytearray(data)
        words[0::2], words[1::2] = data[1::2], data[0::2]
        data = words
    return struct.unpack('>' + fmt, data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build', required=True, type=Path)
    parser.add_argument('--drc', choices=('enabled', 'disabled'), default='disabled')
    parser.add_argument('--region', choices=('US', 'Europe'), default='US')
    args = parser.parse_args()
    folder = args.build.resolve()
    if not folder.is_relative_to(ROOT / 'build'):
        parser.error('Use an ignored build directory')
    build = json.loads((folder / 'bank-build.json').read_text(encoding='ascii'))
    rom = folder / 'ssf-bank-probe.32x'
    if sha(rom) != build['rom_sha256']:
        raise SystemExit('Probe ROM identity changed')
    core_path = ROOT / 'tools-local/picodrive/picodrive_libretro.dll'
    lock = json.loads((ROOT / 'diagnostic/toolchain-lock.json').read_text(encoding='utf-8'))
    if sha(core_path) != lock['emulator']['dll_sha256']:
        raise SystemExit('Pinned emulator identity mismatch')
    output = folder / f'verify-{args.region}-{args.drc}.json'
    if output.exists():
        parser.error('Use fresh evidence output')
    directory = folder / 'empty-system'
    directory.mkdir(exist_ok=True)
    if any(directory.iterdir()):
        parser.error('BIOS replacement run requires an empty system directory')
    directory_bytes = str(directory).encode()
    options = {b'picodrive_region': args.region.encode(), b'picodrive_drc': args.drc.encode(),
               b'picodrive_renderer': b'accurate', b'picodrive_frameskip': b'disabled'}
    defaults = {}

    def environment(command, pointer):
        if command in (9, 31):
            C.cast(pointer, C.POINTER(C.c_char_p))[0] = directory_bytes
            return True
        if command == 10:
            return C.cast(pointer, C.POINTER(C.c_int))[0] == 2
        if command == 15:
            entry = C.cast(pointer, C.POINTER(Variable)).contents
            result = options.get(entry.key, defaults.get(entry.key))
            if result is None:
                return False
            entry.value = result
            return True
        if command == 16:
            entries = C.cast(pointer, C.POINTER(Variable))
            index = 0
            while entries[index].key:
                defaults[entries[index].key] = entries[index].value.split(b'; ', 1)[-1].split(b'|', 1)[0]
                index += 1
            return True
        if command == 17:
            C.cast(pointer, C.POINTER(C.c_bool))[0] = False
            return True
        if command in (35, 52):
            C.cast(pointer, C.POINTER(C.c_uint))[0] = 0
            return True
        return command in (1, 8, 11, 12, 13, 32, 37, 44)

    core = C.CDLL(str(core_path))
    callbacks = [ENV(environment), VIDEO(lambda data, width, height, pitch: None),
                 AUDIO(lambda left, right: None), BATCH(lambda data, count: count),
                 POLL(lambda: None), INPUT(lambda port, device, index, button: 0)]
    names = ('environment', 'video_refresh', 'audio_sample', 'audio_sample_batch', 'input_poll', 'input_state')
    for name, callback in zip(names, callbacks):
        function = getattr(core, 'retro_set_' + name)
        function.argtypes = [type(callback)]
        function(callback)
    core.retro_get_system_info.argtypes = [C.POINTER(Info)]
    core.retro_get_system_av_info.argtypes = [C.POINTER(AV)]
    core.retro_load_game.argtypes = [C.POINTER(Game)]
    core.retro_load_game.restype = C.c_bool
    core.retro_get_memory_data.argtypes = [C.c_uint]
    core.retro_get_memory_data.restype = C.c_void_p
    info, av = Info(), AV()
    core.retro_get_system_info(C.byref(info))
    core.retro_init()
    game = Game(str(rom).encode(), None, 0, None)
    if not core.retro_load_game(C.byref(game)):
        raise SystemExit('Core rejected the bank probe')
    core.retro_get_system_av_info(C.byref(av))
    memory = core.retro_get_memory_data(2)
    if not memory:
        raise SystemExit('Core did not expose host WRAM')
    swapped = None
    result = None
    runtime_service = build.get('runtime_service', False)
    expected_magic = b'BANK' if runtime_service else b'SSF1'
    ram_offset, ram_bytes = (0x860, 12) if runtime_service else (0x800, 14)
    for frame in range(1, 301):
        core.retro_run()
        raw = C.string_at(memory + ram_offset, ram_bytes)
        if swapped is None:
            if raw[:4] == expected_magic:
                swapped = False
            elif raw[:4] == expected_magic[1::-1] + expected_magic[3:1:-1]:
                swapped = True
        if swapped is not None:
            result = unpack(raw, swapped, 'IHHHH' if runtime_service else 'IHHIH')
            if result[1] & 0xF000 == 0xE000 or result[1] == 0x9007:
                break
    rows = []
    if not runtime_service and result and result[2] <= len(build['pages']):
        trace = C.string_at(memory + 0x840, 8 * result[2])
        for offset in range(0, len(trace), 8):
            seq, page, rv, mark = unpack(trace[offset:offset + 8], swapped, '4H')
            rows.append({'sequence': seq, 'page': page, 'rv_observations': rv, 'wram_marker': mark})
    core.retro_unload_game()
    core.retro_deinit()
    handshake = bool(rows and all(row == {'sequence': seq, 'page': build['pages'][seq - 1],
                     'rv_observations': 2, 'wram_marker': 0x5752} for seq, row in enumerate(rows, 1)))
    if runtime_service:
        wanted = 0xE305 if build['negative_corrupt'] else 0x9007
        passed = bool(result and result[1:3] == (wanted, 0x0306) and result[3] and
                      not result[3] & 1 and result[4] == 0)
    elif build['negative_corrupt']:
        passed = handshake and result[1:3] == (0xE305, 5) and result[4] == 0x5350
    elif build.get('skip_write', False):
        passed = handshake and result[1:3] == (0xE302, 2) and result[4] == 0x5350
    else:
        passed = handshake and result[1:] == (0x9007, 7, build['expected_signature'], 0x5350)
    report = {'rom_sha256': build['rom_sha256'], 'core_sha256': sha(core_path), 'core': info.name.decode(),
              'core_version': info.version.decode(), 'region': args.region, 'drc': args.drc,
              'frame': frame, 'runtime_service': runtime_service,
              'host_wram_result': result, 'traces': rows, 'passed': passed,
              'scope': 'Emulated native 68k RV readback and SH2 bank-window byte reads. '
                       'Physical mapper timing, cache coherency and simultaneous SH2 fetches are unqualified.'}
    output.write_text(json.dumps(report, indent=2) + '\n', encoding='ascii')
    print(json.dumps(report, indent=2))
    return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
