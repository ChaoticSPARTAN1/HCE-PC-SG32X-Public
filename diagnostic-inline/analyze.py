"""Summarize target-generated complete-world diagnostic counter records."""
from pathlib import Path
import argparse,csv,hashlib,json,math,statistics
def summary(values):
    s=sorted(values);return {'median':statistics.median(s),'p95':s[math.ceil(len(s)*.95)-1],'p99':s[math.ceil(len(s)*.99)-1],'maximum':max(s)}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--receipt',type=Path,required=True);p.add_argument('--candidate',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args();r=json.loads(a.receipt.read_text());records=r['records'];cases=[]
    build=json.loads((a.candidate/'candidate-receipt.json').read_text())
    if r['rom_sha256']!=build['sha256']:raise SystemExit('Receipt is not bound to candidate')
    modes=build['quality_modes']
    math_report=r.get('division_selftest')
    if not math_report or math_report['cases']!=4162 or math_report['accelerated']!=build['division_accelerated'] or math_report['hardware_batch_hash']!=math_report['software_batch_hash'] or math_report['faults'] or math_report['wait_cycles']!=39:raise SystemExit('Missing or invalid exact target division proof')
    if len(records)!=64*modes or r['final_status']!=[0x444f4e45,64*modes,72*modes]:raise SystemExit('Incomplete workload')
    for case in range(8*modes):
        group=[v for v in records if v['case']==case];assert len(group)==8 and sorted(v['sample'] for v in group)==list(range(8));first=group[0];ms=8192*1000/(23011361 if first['flags']&2 else 22801467)
        for v in group:
            if v['divide_accelerated']!=build['division_accelerated'] or v['divide_faults'] or v['divide_wait_cycles']!=39 or (v['divide_hardware']==0 if build['division_accelerated'] else v['divide_hardware']!=0):raise SystemExit('Division acceleration/fallback accounting failed')
            if v['max_poll_delta']>=192 or v['stack_bytes']>=16384 or v['source_triangles']!=build['source_triangles']*v['views'] or not 0<v['transformed']<=build['source_vertices']*v['views'] or v['raster_rejected'] or not v['written'] or not v['unique']:raise SystemExit('Source completeness, timer, stack or raster guard failed')
            if v['candidates']+v['culled']!=v['source_triangles'] or v['cache_hits']+v['transformed']!=v['candidates']*3 or v['empty']<v['culled'] or not 0<v['nodes_tested']<=build['bvh_nodes']*v['views'] or v['nodes_rejected']>v['nodes_tested']:raise SystemExit('Hierarchy/lazy transform accounting failed')
            if v['render_ticks']<sum(v[k+'_ticks'] for k in ['clear','transform','clip_project','raster','cull']):raise SystemExit('Phase sum exceeds render cost')
            if v['quality_mode']!=case//8 or (v['quality_mode'] and v['textured']+v['fallback']!=v['source_triangles']-v['empty']):raise SystemExit('Quality capability/fallback accounting failed')
        row={k:first[k] for k in ('case','width','view_height','views','source_triangles','quality_mode')}
        for phase in ['clear','transform','clip_project','raster','cull','render','expand','flip','cadence']:row[phase+'_ms']=summary([v[phase+'_ticks']*ms for v in group])
        row['complete_image_fps']=1000/row['cadence_ms']['median'];row['observed_cadence_frames']=summary([b['observed_emulator_frame']-x['observed_emulator_frame'] for x,b in zip(group,group[1:])])
        for key in ['projected','empty','degenerate','covered','written','unique','polls','textured','fallback','nodes_tested','nodes_rejected','candidates','culled','transformed','cache_hits','divide_hardware','divide_software','divide_domain_rejected']:row[key]=summary([v[key] for v in group])
        row['max_poll_delta_ticks']=max(v['max_poll_delta'] for v in group);row['stack_high_water_bytes']=max(v['stack_bytes'] for v in group);row['covered_per_unique']=statistics.median(v['covered']/v['unique'] for v in group);cases.append(row)
    out=a.output;out.mkdir(parents=True,exist_ok=True)
    if (out/'summary.json').exists():raise SystemExit('Use new analysis output')
    wraps=sum(bool(v['flags']&8) for v in records)
    if modes==3 and not wraps:raise SystemExit('Expected byte generation rollover was not observed')
    result={'rom_sha256':r['rom_sha256'],'receipt_sha256':hashlib.sha256(a.receipt.read_bytes()).hexdigest(),'calibration':r['calibration'],'timer_resolution_ms':ms,'division_selftest':math_report,'records':64*modes,'completed_images':72*modes,'samples_per_case':8,'generation_wrap_records':wraps,'cases':cases,'limits':'Conservative full-source hierarchy/lazy transform partial-material diagnostic on pinned emulator. DIVU adds minimum39NOPcycles because core lacks real busy/overflow model. Eight samples make p95/p99 equal maximum. Per-triangle checkpoints add overhead; stage aggregates are quantized. No physical, full-game FPS or final visual acceptance.'}
    (out/'summary.json').write_text(json.dumps(result,indent=2)+'\n')
    columns=['case','width','view_height','views','source_triangles','quality_mode','clear_ms','transform_ms','clip_project_ms','raster_ms','cull_ms','render_ms','expand_ms','flip_ms','cadence_ms','complete_image_fps','candidates','transformed','textured','fallback','divide_hardware','divide_software','divide_domain_rejected','max_poll_delta_ticks','stack_high_water_bytes']
    with (out/'costs.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=columns);w.writeheader()
        for row in cases:w.writerow({k:round(row[k]['median'],4) if isinstance(row[k],dict) else row[k] for k in columns})
    print(json.dumps({'rom_sha256':r['rom_sha256'],'cases':len(cases),'maximum_poll_delta_ticks':max(c['max_poll_delta_ticks'] for c in cases),'maximum_stack_bytes':max(c['stack_high_water_bytes'] for c in cases)}))
if __name__=='__main__':main()
