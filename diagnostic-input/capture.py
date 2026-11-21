"""Read actual target input records and video while supplying libretro button edges."""
from pathlib import Path
import argparse,array,ctypes as C,hashlib,json,runpy,struct
from PIL import Image
ROOT=Path(__file__).resolve().parents[1]
api=runpy.run_path(str(ROOT/'diagnostic/capture.py'))
ENV,VIDEO,AUDIO,BATCH,POLL,INPUT=[api[name] for name in ['ENV','VIDEO','AUDIO','BATCH','POLL','INPUT']]
Variable,Info,Game,AV=[api[name] for name in ['Variable','Info','Game','AV']]
# Libretro IDs mapped to the original controller's U D L R B C A Start Z Y X Mode.
BUTTON_IDS=[4,5,6,7,0,8,1,3,11,9,10,2]
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def phases():
    rows=[dict(name='settle',frames=60,buttons=[0,0])]
    for port in range(2):
        for bit in range(12):
            held=[0,0];held[port]=1<<bit
            rows.append(dict(name=f'port-{port}-button-{bit}',frames=10,buttons=held))
            rows.append(dict(name=f'port-{port}-release-{bit}',frames=8,buttons=[0,0]))
    rows += [dict(name='opposite-directions',frames=10,buttons=[15,15]),
             dict(name='all-buttons',frames=12,buttons=[4095,4095]),
             dict(name='independent-combos',frames=12,buttons=[0x841,0x422]),
             dict(name='final-release',frames=10,buttons=[0,0])]
    return rows

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--core',type=Path,required=True);p.add_argument('--rom',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--pad-0',type=int,choices=[0,3,6],default=3);p.add_argument('--pad-1',type=int,choices=[0,3,6],default=6)
    p.add_argument('--override-0',type=int,choices=[0,3,6],default=0);p.add_argument('--override-1',type=int,choices=[0,3,6],default=0)
    p.add_argument('--region',choices=['US','Europe'],default='US');p.add_argument('--drc',choices=['enabled','disabled'],default='disabled')
    p.add_argument('--expect-failure',action='store_true');p.add_argument('--hotplug',action='store_true')
    args=p.parse_args();out=args.output.resolve()
    if (out/'emulator-receipt.json').exists():raise SystemExit('Use a new proof directory')
    out.mkdir(parents=True,exist_ok=True);system=out/'empty-system';system.mkdir(exist_ok=True)
    if any(system.iterdir()):raise SystemExit('External BIOS directory must be empty')
    lock=json.loads((ROOT/'diagnostic/toolchain-lock.json').read_text())
    if digest(args.core)!=lock['emulator']['dll_sha256']:raise SystemExit('Emulator pin mismatch')
    directory=str(system).encode();defaults={};pads=[args.pad_0,args.pad_1];overrides=[args.override_0,args.override_1]
    active_pads=list(pads);options_changed=[False]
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
    swap=None;frame=0;samples=[];failures=[];checks=0;captures=[]
    edge_press=[0,0];edge_release=[0,0];last_sequence=None;last_held=[0,0];edge_checks=0
    last_record_sequence=None;sequence_deltas=[];video_sample_age=[]
    def target_record():
        nonlocal swap
        raw=C.string_at(ram+0x800,20)
        if swap is None:
            if int.from_bytes(raw[:4],'big')==0x494e5036:swap=False
            elif int.from_bytes(bytes([raw[1],raw[0],raw[3],raw[2]]),'big')==0x494e5036:swap=True
            else:return None
        if swap:
            data=bytearray(raw);data[0::2]=raw[1::2];data[1::2]=raw[0::2];raw=data
        return dict(zip(['sequence','held0','held1','detected','overrides','effective','error','handshake'],struct.unpack('>8H',raw[4:])))
    def video_bits(y,count):
        if last[0] is None:return None
        raw,w,h=last[0]
        if w!=320 or h!=224:return None
        def lit(i):
            pixel=int.from_bytes(raw[(y*w+18+18*i)*2:(y*w+18+18*i)*2+2],'little')
            return (pixel>>11)>29 and (pixel&31)>29 and ((pixel>>5)&63)>59
        return sum(lit(i)<<i for i in range(count))
    def save(name):
        if last[0] is None:return
        raw,w,h=last[0];pixels=array.array('H');pixels.frombytes(raw)
        rgb=bytes(c for v in pixels for c in (((v>>11)&31)*255//31,((v>>5)&63)*255//63,(v&31)*255//31))
        dest=out/name;Image.frombytes('RGB',(w,h),rgb).save(dest)
        captures.append(dict(file=name,sha256=digest(dest),frame=frame))
    schedule=phases()
    if args.hotplug:
        schedule += [dict(name='disconnect-0',frames=16,buttons=[65,1026],devices=[0,pads[1]]),
                     dict(name='reconnect-0-held',frames=16,buttons=[65,1026],devices=pads),
                     dict(name='disconnect-1',frames=16,buttons=[65,1026],devices=[pads[0],0]),
                     dict(name='reconnect-1-held',frames=16,buttons=[65,1026],devices=pads),
                     dict(name='disconnect-both',frames=16,buttons=[65,1026],devices=[0,0]),
                     dict(name='reconnect-both-held',frames=16,buttons=[65,1026],devices=pads),
                     dict(name='release-after-hotplug',frames=16,buttons=[0,0],devices=pads)]
    for phase in schedule:
        if 'devices' in phase:
            active_pads[:]=phase['devices']
            for port in range(2):options[f'picodrive_input{port+1}'.encode()]=(f'{active_pads[port]} button pad' if active_pads[port] else 'None').encode()
            options_changed[0]=True
        current[:]=phase['buttons']
        for age in range(phase['frames']):
            frame+=1;core.retro_run();record=target_record()
            if record and phase['name']!='settle' and last_record_sequence is not None:
                delta=(record['sequence']-last_record_sequence)&65535;sequence_deltas.append(delta)
                if delta!=2:failures.append(dict(frame=frame,sequence_delta=delta))
            if record:last_record_sequence=record['sequence']
            vseq=video_bits(216,16)
            if record and vseq is not None and phase['name']!='settle':
                video_sample_age.append(((record['sequence']-vseq)&65535)//2)
            vheld=[video_bits(51,12),video_bits(111,12)]
            if phase['name']!='settle' and vseq is not None and vseq!=last_sequence:
                for port in range(2):
                    pressed=video_bits(65+port*60,12);released=video_bits(79+port*60,12)
                    edge_press[port] |= pressed;edge_release[port] |= released
                    if last_sequence is not None and ((vseq-last_sequence)&65535)==2:
                        edge_checks+=1
                        if pressed!=(vheld[port]&~last_held[port]) or released!=(last_held[port]&~vheld[port]):
                            failures.append(dict(frame=frame,phase=phase['name'],edge_port=port,
                                                 held=vheld[port],previous=last_held[port],pressed=pressed,released=released))
            if vseq is not None:last_sequence=vseq;last_held=vheld
            if phase['name']=='settle':continue
            if age>=5:
                expected=[current[i] & (0 if not active_pads[i] else 4095 if active_pads[i]==6 and (overrides[i] or active_pads[i])==6 else 255) for i in range(2)]
                caps=(active_pads[0]<<8)|active_pads[1];effective=(((overrides[0] or active_pads[0]) if active_pads[0] else 0)<<8)|((overrides[1] or active_pads[1]) if active_pads[1] else 0)
                checks+=1
                observed=[video_bits(51,12),video_bits(111,12)]
                if (not record or [record['held0'],record['held1']]!=expected or record['detected']!=caps or
                    record['effective']!=effective or record['error']!=0 or record['sequence']&1 or observed!=expected):
                    failures.append(dict(frame=frame,phase=phase['name'],expected=expected,record=record,video=observed,video_sequence=video_bits(216,16)))
                if age==phase['frames']-1:
                    samples.append(dict(frame=frame,phase=phase['name'],expected=expected,record=record,video=observed,video_sequence=video_bits(216,16)))
        if phase['name'] in ['all-buttons','independent-combos','final-release']:save(phase['name']+'.png')
    for port in range(2):
        required=0 if not pads[port] else 4095 if pads[port]==6 and (overrides[port] or pads[port])==6 else 255
        if edge_press[port]!=required or edge_release[port]!=required:
            failures.append(dict(edge_coverage_port=port,required=required,pressed=edge_press[port],released=edge_release[port]))
    core.retro_unload_game();core.retro_deinit()
    receipt=dict(rom_sha256=digest(args.rom),core_sha256=digest(args.core),capture_sha256=digest(Path(__file__)),
                 options={k.decode():v.decode() for k,v in options.items()},manual_overrides=overrides,hotplug=args.hotplug,
                 frames=frame,video_callbacks=video_count[0],input_callback_calls=input_count,
                 checks=checks,edge_checks=edge_checks,edge_press=edge_press,edge_release=edge_release,failures=failures,memory_word_swap=swap,samples=samples,captures=captures,
                 result='PASS' if not failures else 'FAIL',physical_execution='NOT RUN',
                 sample_sequence_deltas=sorted(set(sequence_deltas)),
                 video_sample_age_intervals=dict(min=min(video_sample_age,default=0),max=max(video_sample_age,default=0)),
                 limits='Scripted emulator protocol/COMM/video proof only; no physical receiver latency or game-input completion.')
    (out/'emulator-receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps({k:receipt[k] for k in ['rom_sha256','frames','checks','result']},indent=2))
    if failures:print(json.dumps(failures[:3],indent=2))
    if (bool(failures) != args.expect_failure):raise SystemExit('Input proof failed expectation')
if __name__=='__main__':main()
