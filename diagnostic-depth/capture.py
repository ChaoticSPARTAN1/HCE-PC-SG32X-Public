"""Capture actual video and target-generated world diagnostic records through libretro."""
from pathlib import Path
import argparse,array,ctypes as C,hashlib,json,runpy,struct
from PIL import Image
ROOT=Path(__file__).resolve().parents[1]
api=runpy.run_path(str(ROOT/'diagnostic/capture.py'))
ENV,VIDEO,AUDIO,BATCH,POLL,INPUT=[api[name] for name in ['ENV','VIDEO','AUDIO','BATCH','POLL','INPUT']]
Variable,Info,Game,AV=[api[name] for name in ['Variable','Info','Game','AV']]
FIELDS=['magic','index','case','sample','width','view_height','views','camera','source_triangles','flags',
        'render_ticks','expand_ticks','flip_ticks','cadence_ticks','projected','empty','degenerate',
        'covered','written','unique','max_poll_delta','polls','stack_bytes','clear_ticks','transform_ticks','clip_project_ticks','raster_ticks','transformed','raster_rejected','textured','quality_mode','fallback','cull_ticks','nodes_tested','nodes_rejected','candidates','culled','cache_hits','divide_hardware','divide_software','divide_domain_rejected','divide_faults','divide_accelerated','divide_wait_cycles','depth_fast','depth_fallback','depth_selftest_cases','checksum']
MATH_FIELDS=['magic','version','cases','hardware_cases','range_cases','case_hash','accelerated','wait_cycles','hardware_batch_ticks','software_batch_ticks','batch_count','hardware_batch_hash','software_batch_hash','invalid_cases','hardware_calls','software_calls','faults','max_poll_delta','reserved18','reserved19','reserved20','reserved21','reserved22','checksum']
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--core',type=Path,required=True);parser.add_argument('--rom',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True);parser.add_argument('--region',choices=['US','Europe'],default='US')
    parser.add_argument('--drc',choices=['enabled','disabled'],default='disabled')
    parser.add_argument('--quality-modes',type=int,choices=[1,3],required=True)
    parser.add_argument('--divide-mode',choices=['hardware','software'],required=True)
    parser.add_argument('--expect-scene-failure',action='store_true')
    parser.add_argument('--expect-texture-failure',action='store_true')
    parser.add_argument('--expect-bvh-failure',action='store_true')
    parser.add_argument('--expect-division-failure',action='store_true')
    parser.add_argument('--expect-depth-failure',action='store_true')
    parser.add_argument('--max-frames',type=int,default=30000);parser.add_argument('--expect-timer-failure',action='store_true')
    args=parser.parse_args();out=args.output.resolve()
    if (out/'emulator-receipt.json').exists():raise SystemExit('Use a new output directory for a new proof run')
    out.mkdir(parents=True,exist_ok=True);system=out/'empty-system';system.mkdir(exist_ok=True)
    if any(system.iterdir()):raise SystemExit('External BIOS directory must be empty')
    lock=json.loads((ROOT/'diagnostic/toolchain-lock.json').read_text())
    if digest(args.core)!=lock['emulator']['dll_sha256']:raise SystemExit('Emulator pin mismatch')
    directory=str(system).encode();defaults={}
    options={b'picodrive_region':args.region.encode(),b'picodrive_renderer':b'accurate',b'picodrive_drc':args.drc.encode(),
             b'picodrive_frameskip':b'disabled',b'picodrive_input1':b'3 button pad',b'picodrive_input2':b'6 button pad',
             b'picodrive_overclk68k':b'disabled'}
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
        if cmd==17:C.cast(data,C.POINTER(C.c_bool))[0]=False;return True
        if cmd in (35,52):C.cast(data,C.POINTER(C.c_uint))[0]=0;return True
        if cmd in (18,36):C.cast(data,C.POINTER(C.c_bool))[0]=False;return True
        return cmd in (1,8,11,12,13,32,37,44)
    frame=[0];last=[None];video_count=[0];hashes=set();captures=[];pending=[]
    def video(data,width,height,pitch):
        video_count[0]+=1
        if not data:return
        raw=b''.join(C.string_at(data+y*pitch,width*2) for y in range(height))
        last[0]=(raw,width,height);hashes.add(hashlib.sha256(raw).hexdigest())
    def save(name):
        if last[0] is None:return
        raw,w,h=last[0];pixels=array.array('H');pixels.frombytes(raw)
        rgb=bytes(c for p in pixels for c in (((p>>11)&31)*255//31,((p>>5)&63)*255//63,(p&31)*255//31))
        destination=out/name;Image.frombytes('RGB',(w,h),rgb).save(destination)
        captures.append({'file':name,'sha256':digest(destination),'emulator_frame':frame[0],'width':w,'height':h})
    callbacks=[ENV(environment),VIDEO(video),AUDIO(lambda a,b:None),BATCH(lambda data,n:n),POLL(lambda:None),INPUT(lambda a,b,c,d:0)]
    core=C.CDLL(str(args.core.resolve()))
    for name,callback in zip(['environment','video_refresh','audio_sample','audio_sample_batch','input_poll','input_state'],callbacks):
        function=getattr(core,'retro_set_'+name);function.argtypes=[type(callback)];function(callback)
    core.retro_get_system_info.argtypes=[C.POINTER(Info)];core.retro_get_system_av_info.argtypes=[C.POINTER(AV)]
    core.retro_load_game.argtypes=[C.POINTER(Game)];core.retro_load_game.restype=C.c_bool
    core.retro_get_memory_data.argtypes=[C.c_uint];core.retro_get_memory_data.restype=C.c_void_p
    info=Info();core.retro_get_system_info(C.byref(info));core.retro_init()
    game=Game(str(args.rom.resolve()).encode(),None,0,None)
    if not core.retro_load_game(C.byref(game)):raise SystemExit('Core rejected benchmark')
    av=AV();core.retro_get_system_av_info(C.byref(av));ram=core.retro_get_memory_data(2)
    records=[];status=None;calibration=None;swap=None;math_report=None;depth_report=None
    def words(raw):
        if swap:
            data=bytearray(raw);data[0::2]=raw[1::2];data[1::2]=raw[0::2];raw=data
        return struct.unpack('>'+str(len(raw)//4)+'I',raw)
    for index in range(1,args.max_frames+1):
        frame[0]=index;core.retro_run();raw=C.string_at(ram+0x800,12)
        for ready,name in pending[:]:
            if index>=ready:save(name);pending.remove((ready,name))
        if swap is None:
            if int.from_bytes(raw[:4],'big') in (0x43414c34,0x444f4e45,0x4641494c):swap=False
            elif int.from_bytes(bytes([raw[1],raw[0],raw[3],raw[2]]),'big') in (0x43414c34,0x444f4e45,0x4641494c):swap=True
        if swap is not None:
            current=words(raw)
            math_values=words(C.string_at(ram+0xf000,96));math_checksum=0x44495639
            for value in math_values[1:23]:math_checksum^=value
            if math_values[0]==0x44495639 and math_values[23]==math_checksum:math_report=dict(zip(MATH_FIELDS,math_values))
            depth_values=words(C.string_at(ram+0xf100,96));depth_checksum=0x44505443
            for value in depth_values[1:23]:depth_checksum^=value
            if depth_values[0]==0x44505443 and depth_values[23]==depth_checksum:depth_report=list(depth_values)
            if current[0]==0x43414c34:calibration={'ticks_for_32_vblanks':current[1],'ntsc':current[2]}
            while len(records)<64*args.quality_modes:
                values=words(C.string_at(ram+0x2000+len(records)*192,192));checksum=0x574c4435
                for value in values[1:47]:checksum^=value
                if values[0]!=0x574c4435 or values[1]!=len(records) or values[47]!=checksum:break
                record=dict(zip(FIELDS,values));record['observed_emulator_frame']=index;records.append(record)
                if len(records)==1:pending.append((index+2,'first.png'))
                if record['quality_mode']==1 and record['case']==8 and record['sample']==0:pending.append((index+2,'base-first.png'))
                if record['quality_mode']==2 and record['case']==16 and record['sample']==0:pending.append((index+2,'baked-first.png'))
                if record['sample']==7:pending.append((index+2,f'case-{record["case"]:02d}.png'))
            if current[0] in (0x444f4e45,0x4641494c):status=list(current);break
    # A status can commit during VBlank before the newly flipped bank reaches video output.
    if status:
        for _ in range(2):
            frame[0]+=1;core.retro_run()
            for ready,name in pending[:]:
                if frame[0]>=ready:save(name);pending.remove((ready,name))
    save('final.png');core.retro_unload_game();core.retro_deinit()
    receipt={'core_name':info.name.decode(),'core_version':info.version.decode(),'core_sha256':digest(args.core),
             'capture_source_sha256':digest(Path(__file__)),
             'rom_sha256':digest(args.rom),'emulator_frames':frame[0],'nominal_emulator_fps':av.timing.fps,
             'video_callbacks':video_count[0],'distinct_video_hashes':len(hashes),'external_bios':False,
             'options':{k.decode():v.decode() for k,v in options.items()},'calibration':calibration,'final_status':status,
             'memory_word_swap':swap,'record_count':len(records),'quality_modes':args.quality_modes,'division_mode':args.divide_mode,'division_selftest':math_report,'depth_selftest':depth_report,'records':records,'captures':captures,
             'timing_source':'Target-generated SH2 WDT interval counter /8192; not host runtime',
             'physical_execution':'NOT RUN','game_performance':'NOT MEASURED'}
    (out/'emulator-receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps({k:receipt[k] for k in ['rom_sha256','emulator_frames','distinct_video_hashes','calibration','final_status','record_count']},indent=2))
    if args.expect_depth_failure:
        if status!=[0x4641494c,0,12] or records:raise SystemExit('Depth comparison guard did not fail closed')
    elif args.expect_division_failure:
        if status!=[0x4641494c,0,9] or records:raise SystemExit('Division comparison guard did not fail closed')
    elif args.expect_bvh_failure:
        if status!=[0x4641494c,0,8] or records:raise SystemExit('Invalid hierarchy guard did not fail closed')
    elif args.expect_texture_failure:
        if status!=[0x4641494c,0,7] or records:raise SystemExit('Invalid texture guard did not fail closed')
    elif args.expect_scene_failure:
        if status!=[0x4641494c,0,2] or records:raise SystemExit('Invalid scene guard did not fail closed')
    elif args.expect_timer_failure:
        if status!=[0x4641494c,0,0x02000000] or records:raise SystemExit('Frozen-timer guard did not fail closed')
    elif not status or status[0]!=0x444f4e45 or status[1]!=64*args.quality_modes or status[2]!=72*args.quality_modes or len(records)!=64*args.quality_modes:
        raise SystemExit('Benchmark did not complete every measured image')
    else:
        if not depth_report or depth_report[2]!=2048 or depth_report[3]+depth_report[4]!=2048:raise SystemExit('Exact target depth proof missing')
        if not math_report or math_report['cases']!=4162 or math_report['faults'] or math_report['hardware_batch_hash']!=math_report['software_batch_hash'] or math_report['accelerated']!=(args.divide_mode=='hardware') or math_report['wait_cycles']!=39:raise SystemExit('Exact target division proof missing or invalid')
        if args.divide_mode=='hardware' and (math_report['hardware_cases']<2048 or math_report['hardware_calls']<4096):raise SystemExit('No actual target hardware division workload')
        if args.divide_mode=='software' and math_report['hardware_calls']:raise SystemExit('Software control used hardware acceleration')
if __name__=='__main__':main()
