"""Run an unmodified libretro core and save actual software-video callbacks."""
from pathlib import Path
import argparse
import array
import ctypes as C
import hashlib
import json
import statistics
import time
from PIL import Image

ENV = C.CFUNCTYPE(C.c_bool,C.c_uint,C.c_void_p)
VIDEO = C.CFUNCTYPE(None,C.c_void_p,C.c_uint,C.c_uint,C.c_size_t)
AUDIO = C.CFUNCTYPE(None,C.c_int16,C.c_int16)
BATCH = C.CFUNCTYPE(C.c_size_t,C.c_void_p,C.c_size_t)
POLL = C.CFUNCTYPE(None)
INPUT = C.CFUNCTYPE(C.c_int16,C.c_uint,C.c_uint,C.c_uint,C.c_uint)

class Variable(C.Structure):
    _fields_ = [('key',C.c_char_p),('value',C.c_char_p)]
class Info(C.Structure):
    _fields_ = [('name',C.c_char_p),('version',C.c_char_p),('extensions',C.c_char_p),
                ('fullpath',C.c_bool),('block_extract',C.c_bool)]
class Game(C.Structure):
    _fields_ = [('path',C.c_char_p),('data',C.c_void_p),('size',C.c_size_t),('meta',C.c_char_p)]
class Geometry(C.Structure):
    _fields_ = [('base_width',C.c_uint),('base_height',C.c_uint),('max_width',C.c_uint),
                ('max_height',C.c_uint),('aspect',C.c_float)]
class Timing(C.Structure):
    _fields_ = [('fps',C.c_double),('sample_rate',C.c_double)]
class AV(C.Structure):
    _fields_ = [('geometry',Geometry),('timing',Timing)]

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--core',type=Path,required=True)
    parser.add_argument('--rom',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--frames',type=int,default=600)
    parser.add_argument('--pad',choices=['3 button pad','6 button pad'],default='3 button pad')
    parser.add_argument('--region',choices=['US','Europe'],default='US')
    parser.add_argument('--drc',choices=['enabled','disabled'],default='disabled')
    parser.add_argument('--expect-static',action='store_true')
    args = parser.parse_args()
    lock = json.loads((Path(__file__).parent/'toolchain-lock.json').read_text())
    if digest(args.core) != lock['emulator']['dll_sha256']:
        raise SystemExit('Emulator DLL does not match the diagnostic tool pin')
    out = args.output.resolve();out.mkdir(parents=True,exist_ok=True)
    system = out/'empty-system';system.mkdir(exist_ok=True)
    if any(system.iterdir()):
        raise SystemExit('System directory must be empty for the no-external-BIOS run')
    options = {b'picodrive_region':args.region.encode(),b'picodrive_renderer':b'accurate',
               b'picodrive_drc':args.drc.encode(),b'picodrive_frameskip':b'disabled',
               b'picodrive_input1':args.pad.encode(),b'picodrive_input2':args.pad.encode(),
               b'picodrive_overclk68k':b'disabled'}
    defaults = {};commands = set();pixel_format = [0]
    directory_bytes = str(system).encode()
    def environment(cmd,data):
        commands.add(cmd)
        if cmd in (9,31):
            C.cast(data,C.POINTER(C.c_char_p))[0] = directory_bytes;return True
        if cmd == 10:
            pixel_format[0] = C.cast(data,C.POINTER(C.c_int))[0];return pixel_format[0] == 2
        if cmd == 15:
            value = C.cast(data,C.POINTER(Variable)).contents
            result = options.get(value.key,defaults.get(value.key))
            if result is not None:
                value.value = result;return True
            return False
        if cmd == 16:
            values = C.cast(data,C.POINTER(Variable));index = 0
            while values[index].key:
                raw = values[index].value
                defaults[values[index].key] = raw.split(b'; ',1)[-1].split(b'|',1)[0]
                index += 1
            return True
        if cmd == 17:
            C.cast(data,C.POINTER(C.c_bool))[0] = False;return True
        if cmd in (35,52):
            C.cast(data,C.POINTER(C.c_uint))[0] = 0;return True
        if cmd in (18,36):
            C.cast(data,C.POINTER(C.c_bool))[0] = False;return True
        return cmd in (1,8,11,12,13,32,37,44)
    frame = [0];video_count = [0];duplicates = [0];hashes = [];captures = []
    save_at = {60,120,300,args.frames}
    decoded = []
    def video(data,width,height,pitch):
        video_count[0] += 1
        if not data:
            duplicates[0] += 1;return
        packed = b''.join(C.string_at(data+y*pitch,width*2) for y in range(height))
        hashes.append(hashlib.sha256(packed).hexdigest())
        if width == 320 and height == 224:
            def counter_value(y):
                return sum(((int.from_bytes(packed[(y*width+18+i*12)*2:(y*width+18+i*12)*2+2],
                                            'little') >> 11) > 24) << i for i in range(16))
            decoded.append((frame[0],counter_value(72),counter_value(184)))
        if frame[0] in save_at:
            words = array.array('H');words.frombytes(packed)
            rgb = bytes(component for pixel in words for component in
                        (((pixel>>11)&31)*255//31,((pixel>>5)&63)*255//63,(pixel&31)*255//31))
            path = out/f'frame-{frame[0]:04d}.png'
            Image.frombytes('RGB',(width,height),rgb).save(path)
            captures.append({'frame':frame[0],'file':path.name,'sha256':digest(path),
                             'width':width,'height':height,'video_sha256':hashes[-1]})
    callbacks = [ENV(environment),VIDEO(video),AUDIO(lambda left,right:None),
                 BATCH(lambda data,count:count),POLL(lambda:None),INPUT(lambda port,device,index,button:0)]
    core = C.CDLL(str(args.core.resolve()))
    for name,callback in zip(['environment','video_refresh','audio_sample','audio_sample_batch','input_poll','input_state'],callbacks):
        function = getattr(core,'retro_set_'+name);function.argtypes=[type(callback)];function(callback)
    core.retro_get_system_info.argtypes=[C.POINTER(Info)]
    core.retro_get_system_av_info.argtypes=[C.POINTER(AV)]
    core.retro_load_game.argtypes=[C.POINTER(Game)];core.retro_load_game.restype=C.c_bool
    core.retro_set_controller_port_device.argtypes=[C.c_uint,C.c_uint]
    info = Info();core.retro_get_system_info(C.byref(info))
    core.retro_init()
    path_bytes = str(args.rom.resolve()).encode();game = Game(path_bytes,None,0,None)
    if not core.retro_load_game(C.byref(game)):
        raise SystemExit('Core rejected ROM')
    core.retro_set_controller_port_device(0,1);core.retro_set_controller_port_device(1,1)
    av = AV();core.retro_get_system_av_info(C.byref(av))
    timings = []
    for index in range(1,args.frames+1):
        frame[0] = index
        start = time.perf_counter();core.retro_run();timings.append(time.perf_counter()-start)
    core.retro_unload_game();core.retro_deinit()
    ordered = sorted(timings)
    receipt = {'core_name':info.name.decode(),'core_version':info.version.decode(),
               'core_sha256':digest(args.core),'rom_sha256':digest(args.rom),
               'requested_frames':args.frames,'video_callbacks':video_count[0],
               'null_video_callbacks':duplicates[0],'distinct_frame_hashes':len(set(hashes)),
               'pixel_format':'RGB565' if pixel_format[0]==2 else pixel_format[0],
               'emulated_fps':av.timing.fps,'external_bios':False,
               'system_directory_empty':True,'input':'No buttons pressed on either port',
               'options':{k.decode():v.decode() for k,v in options.items()},
               'host_run_seconds':sum(timings),
               'host_run_ms':{'median':statistics.median(timings)*1000,
                              'p95':ordered[int(len(ordered)*.95)-1]*1000,
                              'worst':max(timings)*1000},
               'captures':captures,'environment_commands':sorted(commands),
               'counter_samples':[{'frame':f,'region_a':a,'region_b':b} for f,a,b in decoded
                                  if f in save_at],
               'counter_regions_always_equal':all(a==b for _,a,b in decoded),
               'last_500_counter_deltas':sorted(set((after[1]-before[1])&65535 for before,after in
                                                   zip(decoded[-501:-1],decoded[-500:]))),
               'limits':'Host execution timing is not target FPS or input/audio/game performance.'}
    (out/'emulator-receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps(receipt,indent=2))
    if args.expect_static:
        if len(set(hashes)) != 1:
            raise SystemExit('Negative control was not static')
    elif (len(set(hashes)) < 100 or receipt['last_500_counter_deltas'] != [1]
          or not receipt['counter_regions_always_equal']):
        raise SystemExit('Animation or steady SH2 loop cadence failed')

if __name__ == '__main__':
    main()
