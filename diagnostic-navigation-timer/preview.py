"""Read actual target input records and video while supplying libretro button edges."""
from pathlib import Path
import argparse,array,ctypes as C,hashlib,json,runpy,struct,random
from PIL import Image
ROOT=Path(__file__).resolve().parents[1]
api=runpy.run_path(str(ROOT/'diagnostic/capture.py'))
ENV,VIDEO,AUDIO,BATCH,POLL,INPUT=[api[name] for name in ['ENV','VIDEO','AUDIO','BATCH','POLL','INPUT']]
Variable,Info,Game,AV=[api[name] for name in ['Variable','Info','Game','AV']]
# Libretro IDs mapped to the original controller's U D L R B C A Start Z Y X Mode.
BUTTON_IDS=[4,5,6,7,0,8,1,3,11,9,10,2]
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--core',type=Path,required=True);p.add_argument('--rom',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--pad-0',type=int,choices=[0,3,6],default=3);p.add_argument('--pad-1',type=int,choices=[0,3,6],default=6)
    p.add_argument('--region',choices=['US','Europe'],default='US');p.add_argument('--drc',choices=['enabled','disabled'],default='disabled')
    p.add_argument('--stress',action='store_true')
    p.add_argument('--period',type=int,choices=range(2,14),default=5)
    p.add_argument('--pulses',type=int,default=300)
    p.add_argument('--seed',type=int)
    args=p.parse_args();out=args.output.resolve()
    if (out/'preview-receipt.json').exists():raise SystemExit('Use a new proof directory')
    out.mkdir(parents=True,exist_ok=True);system=out/'empty-system';system.mkdir(exist_ok=True)
    if any(system.iterdir()):raise SystemExit('External BIOS directory must be empty')
    lock=json.loads((ROOT/'diagnostic/toolchain-lock.json').read_text())
    if digest(args.core)!=lock['emulator']['dll_sha256']:raise SystemExit('Emulator pin mismatch')
    directory=str(system).encode();defaults={};pads=[args.pad_0,args.pad_1]
    options_changed=[False]
    options={b'picodrive_region':args.region.encode(),b'picodrive_renderer':b'accurate',b'picodrive_drc':args.drc.encode(),
             b'picodrive_frameskip':b'disabled',b'picodrive_input1':(f'{pads[0]} button pad' if pads[0] else 'None').encode(),
             b'picodrive_input2':(f'{pads[1]} button pad' if pads[1] else 'None').encode(),b'picodrive_overclk68k':b'disabled'}
    def environment(cmd,data):
        if cmd in (9,31):C.cast(data,C.POINTER(C.c_char_p))[0]=directory;return True
        if cmd==10:return C.cast(data,C.POINTER(C.c_int))[0]==2
        if cmd==15:
            var=C.cast(data,C.POINTER(Variable)).contents;value=options.get(var.key,defaults.get(var.key))
            if value is None:return False
            var.value=value;return True
        if cmd==16:
            variables=C.cast(data,C.POINTER(Variable));i=0
            while variables[i].key:
                defaults[variables[i].key]=variables[i].value.split(b'; ',1)[-1].split(b'|',1)[0];i+=1
            return True
        if cmd==17:
            C.cast(data,C.POINTER(C.c_bool))[0]=options_changed[0];options_changed[0]=False;return True
        if cmd in (35,52):C.cast(data,C.POINTER(C.c_uint))[0]=0;return True
        if cmd in (18,36):C.cast(data,C.POINTER(C.c_bool))[0]=False;return True
        return cmd in (1,8,11,12,13,32,37,44)
    current=[0,0];last=[None];video_count=[0];input_count=[0,0]
    def video(data,w,h,pitch):
        video_count[0]+=1
        if data:last[0]=(b''.join(C.string_at(data+y*pitch,w*2) for y in range(h)),w,h)
    def input_state(port,device,index,button):
        if port>1 or device!=1 or index!=0:return 0
        input_count[port]+=1
        if button==256:return sum(((current[port]>>bit)&1)<<key for bit,key in enumerate(BUTTON_IDS))
        return int(any(key==button and current[port]&(1<<bit) for bit,key in enumerate(BUTTON_IDS)))
    callbacks=[ENV(environment),VIDEO(video),AUDIO(lambda a,b:None),BATCH(lambda data,n:n),POLL(lambda:None),INPUT(input_state)]
    core=C.CDLL(str(args.core.resolve()))
    for name,callback in zip(['environment','video_refresh','audio_sample','audio_sample_batch','input_poll','input_state'],callbacks):
        function=getattr(core,'retro_set_'+name);function.argtypes=[type(callback)];function(callback)
    core.retro_get_system_info.argtypes=[C.POINTER(Info)];core.retro_get_system_av_info.argtypes=[C.POINTER(AV)]
    core.retro_load_game.argtypes=[C.POINTER(Game)];core.retro_load_game.restype=C.c_bool
    core.retro_get_memory_data.argtypes=[C.c_uint];core.retro_get_memory_data.restype=C.c_void_p
    core.retro_set_controller_port_device.argtypes=[C.c_uint,C.c_uint]
    info=Info();core.retro_get_system_info(C.byref(info));core.retro_init()
    game=Game(str(args.rom.resolve()).encode(),None,0,None)
    if not core.retro_load_game(C.byref(game)):raise SystemExit('Core rejected input diagnostic')
    core.retro_set_controller_port_device(0,1);core.retro_set_controller_port_device(1,1)
    av=AV();core.retro_get_system_av_info(C.byref(av));ram=core.retro_get_memory_data(2)
    records=[];last_frame=0;start=None;expected=[0,0,0];baseline=None;end=None
    pulse_count=args.pulses;period=args.period;settled_images=0
    rng=random.Random(args.seed);schedule=[(rng.randrange(2),rng.randrange(3)) if args.seed is not None else (i%2,(i//2)%3) for i in range(pulse_count)]
    if not 1<=pulse_count<=1200:raise SystemExit('Pulses outside bounded capture range')
    for frame in range(1,16001):
        current[:]=[0,0]
        if args.stress and start is not None:
            offset=frame-start
            if 0<=offset<pulse_count*period:
                pulse=offset//period;port,kind=schedule[pulse]
                if offset%period==0:
                    current[port]=[64,16,128][kind];expected[kind]+=1
                # Move independently while the renderer is busy, with periodic release.
                if offset%37<12:current[0]|=[1,8,33][(offset//150)%3]
                if offset%41<14:current[1]|=[8|32,4,34][(offset//170)%3]
            elif offset>=pulse_count*period and end is None:end=frame
        core.retro_run()
        if last[0] is None:continue
        raw,w,h=last[0]
        if (w,h)!=(320,224):continue
        words=[]
        for word in range(24):
            value=0
            for bit in range(32):
                x=8+(word%3)*104+bit*3;y=200+(word//3)*3
                pixel=int.from_bytes(raw[(y*w+x)*2:(y*w+x)*2+2],'little')
                if (pixel>>11)>29 and (pixel&31)>29 and ((pixel>>5)&63)>59:value|=1<<bit
            words.append(value)
        checksum=0x57414c4b
        for word in words[:23]:checksum^=word
        if words[0]==0x57414c4b and words[23]==checksum and words[1]!=last_frame:
            last_frame=words[1];records.append(dict(emulator_frame=frame,words=words))
            if args.stress:
                if start is None:
                    start=frame+3;baseline=words[14:17]
                if len(records)==1 or words[3]!=records[-2]['words'][3]:
                    rgb=bytes(c for v in array.array('H',raw) for c in (((v>>11)&31)*255//31,((v>>5)&63)*255//63,(v&31)*255//31))
                    Image.frombytes('RGB',(w,h),rgb).save(out/f'image-{last_frame:04d}.png')
                if end is not None:
                    settled_images+=1
                    if settled_images>=3:break
            elif last_frame>=3:break
    if last[0] is not None:
        raw,w,h=last[0];pixels=array.array('H');pixels.frombytes(raw)
        rgb=bytes(c for v in pixels for c in (((v>>11)&31)*255//31,((v>>5)&63)*255//63,(v&31)*255//31))
        Image.frombytes('RGB',(w,h),rgb).save(out/'preview.png')
    core.retro_unload_game();core.retro_deinit()
    receipt=dict(rom_sha256=digest(args.rom),emulator_frames=frame,records=records,harness_sha256=digest(Path(__file__)),emulator_sha256=digest(args.core),scope='Scripted single-emulator-frame short taps during busy rendering' if args.stress else 'Initial actual viewer image only; interactive proof pending')
    if args.stress:
        actual=[records[-1]['words'][14+i]-baseline[i] for i in range(3)] if records and baseline is not None else None
        receipt.update(expected_events=expected,actual_events=actual,passed=actual==expected and all(r['words'][21]==0 and r['words'][18]==0 for r in records) and settled_images>=3,region=args.region,pad_types=pads,seed=args.seed,period_frames=period,pulses=pulse_count,schedule=schedule,max_poll_gap_ticks=max(r['words'][17]&65535 for r in records),maximum_stack_bytes=max(r['words'][17]>>16 for r in records),ticks_per_second=records[-1]['words'][20],quality_combinations=sorted(set(r['words'][3]&65535 for r in records)),missed_samples=records[-1]['words'][18] if records else None)
    (out/'preview-receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps({k:v for k,v in receipt.items() if k not in ('records','schedule')},indent=2))
    if not records:raise SystemExit('No complete viewer telemetry decoded')
    if args.stress and not receipt['passed']:raise SystemExit('Scripted events did not match completed target telemetry')
if __name__=='__main__':main()

