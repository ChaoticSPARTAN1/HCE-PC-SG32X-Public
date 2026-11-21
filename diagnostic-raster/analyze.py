"""Summarize target counter records; never substitute host execution timing."""
from pathlib import Path
import argparse,csv,hashlib,json,math,statistics
def percentile(values,fraction):return sorted(values)[math.ceil(len(values)*fraction)-1]
def summary(values):
    return {'median':statistics.median(values),'p95':percentile(values,.95),'p99':percentile(values,.99),'maximum':max(values)}
def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--receipt',type=Path,required=True);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    receipt=json.loads(args.receipt.read_text());records=receipt['records'];cases=[]
    if len(records)!=576 or receipt['final_status']!=[0x444f4e45,576,672]:raise SystemExit('Incomplete sweep cannot be promoted to a complete result')
    for case in range(48):
        group=[r for r in records if r['case']==case]
        if len(group)!=12 or sorted(r['sample'] for r in group)!=list(range(12)):raise SystemExit('Missing case samples')
        first=group[0];clock=23011361 if first['flags']&2 else 22801467;ms=8192*1000/clock
        if any(r['max_poll_delta']>=192 or r['stack_bytes']>=8192 or
               r['cadence_ticks']<r['clear_ticks']+r['raster_ticks']+r['expand_ticks'] for r in group):raise SystemExit('Counter/stack/phase guard failed')
        if first['triangles_per_view'] and any(r['written']==0 or r['covered']==0 for r in group):raise SystemExit('Raster workload wrote no pixels')
        row={key:first[key] for key in ['case','width','view_height','views','mode','triangles_per_view']}
        for phase in ['clear','raster','expand','cadence']:
            values=[r[phase+'_ticks']*ms for r in group if phase!='cadence' or r['sample']>0]
            row[phase+'_ms']=summary(values)
        row['complete_image_fps']=1000/row['cadence_ms']['median']
        for key in ['tested','covered','depth_rejected','masked','written','unique','polls']:
            row[key]=summary([r[key] for r in group])
        row['covered_per_unique']=statistics.median(r['covered']/r['unique'] for r in group if r['unique']) if first['triangles_per_view'] else None
        row['maximum_poll_delta_ticks']=max(r['max_poll_delta'] for r in group);row['stack_high_water_bytes']=max(r['stack_bytes'] for r in group)
        row['cadence_observed_emulator_frames']=summary([b['observed_emulator_frame']-a['observed_emulator_frame'] for a,b in zip(group,group[1:])])
        cases.append(row)
    args.output.mkdir(parents=True,exist_ok=True)
    result={'rom_sha256':receipt['rom_sha256'],'receipt_sha256':hashlib.sha256(args.receipt.read_bytes()).hexdigest(),
            'calibration':receipt['calibration'],'records':576,'measured_images':576,'all_completed_images':672,
            'samples_per_case':12,'cadence_samples_per_case':11,'timer_resolution_ms':8192*1000/(23011361 if records[0]['flags']&2 else 22801467),
            'cases':cases,'limits':'Emulated SH2 counter costs, not physical hardware or full-game FPS. n=0 is a clear/presentation baseline. Twelve samples make p95/p99 equal the observed maximum.'}
    (args.output/'summary.json').write_text(json.dumps(result,indent=2)+'\n')
    with (args.output/'response-curves.csv').open('w',newline='') as stream:
        columns=['case','width','view_height','views','mode','triangles_per_view','clear_ms','raster_ms','expand_ms','cadence_ms','complete_image_fps','covered','depth_rejected','masked','written','unique','maximum_poll_delta_ticks','stack_high_water_bytes']
        writer=csv.DictWriter(stream,fieldnames=columns);writer.writeheader()
        for row in cases:writer.writerow({k:round(row[k]['median'],4) if isinstance(row[k],dict) else row[k] for k in columns})
    print(json.dumps({k:result[k] for k in ['rom_sha256','records','calibration','timer_resolution_ms']}))
if __name__=='__main__':main()
