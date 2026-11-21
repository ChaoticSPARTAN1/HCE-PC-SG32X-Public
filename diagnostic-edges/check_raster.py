"""Run baseline raster references against both hybrid and all-DDA integration."""
from pathlib import Path
import argparse,hashlib,json,os,subprocess
ROOT=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser();p.add_argument('--cc',type=Path,required=True);p.add_argument('--candidate',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args();out=a.output.resolve()
if not out.is_relative_to(ROOT/'build') or (out/'raster-receipt.json').exists():raise SystemExit('Use a fresh owning build output')
out.mkdir(parents=True,exist_ok=True);source=a.candidate.resolve()/'source';env=dict(os.environ);env['PATH']=str(a.cc.parent)+os.pathsep+env.get('PATH','');results={}
for threshold in [1,256]:
    command=[str(a.cc),'-std=c11','-O2','-Wall','-Wextra','-Werror','-pedantic','-ftrapv','-fsanitize=undefined','-fsanitize-undefined-trap-on-error',f'-DSCAN_DDA_MIN_PIXELS={threshold}','-I',str(source/'runtime/raster'),'-I',str(source/'runtime/divide'),'-I',str(source/'runtime/scan_edges'),str(source/'runtime/raster/raster.c'),str(source/'runtime/raster/test_raster.c'),str(source/'runtime/divide/divide.c'),str(source/'runtime/scan_edges/scan_edges.c'),'-o',str(out/f'check-{threshold}.exe')]
    subprocess.run(command,env=env,check=True);result=subprocess.run([str(out/f'check-{threshold}.exe')],env=env,text=True,capture_output=True,check=True);(out/f'check-{threshold}.txt').write_text(result.stdout);results[str(threshold)]=result.stdout
(out/'raster-receipt.json').write_text(json.dumps({'status':'PASS','thresholds':results,'candidate_receipt_sha256':hashlib.sha256((a.candidate/'candidate-receipt.json').read_bytes()).hexdigest(),'checks':'2000integercoverage+800extremeUV/depth/q+sharededge/mask/clamp/quality+64pixelwidegradientregressions underUB/-ftrapv'},indent=2)+'\n')
print('PASS baseline raster references with all-DDA and hybrid traversal')
