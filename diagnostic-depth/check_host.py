"""Run the frozen normalized-depth projection through the camera reference suite."""
from pathlib import Path
import argparse,hashlib,json,os,subprocess
ROOT=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser();p.add_argument('--cc',type=Path,required=True);p.add_argument('--candidate',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
s=a.candidate.resolve()/'source';out=a.output.resolve();out.mkdir(parents=True,exist_ok=True)
if (out/'host-receipt.json').exists():raise SystemExit('Use new proof output')
env=dict(os.environ);env['PATH']=str(a.cc.parent)+os.pathsep+env.get('PATH','')
flags=['-std=c11','-O2','-Wall','-Wextra','-Werror','-fsanitize=undefined','-fsanitize-undefined-trap-on-error','-ftrapv']
includes=[x for d in ['runtime/raster','runtime/view','runtime/divide','runtime/depth_fraction','diagnostic-depth','diagnostic-raster'] for x in ['-I',str(s/d)]]
files=['runtime/view/view.c','runtime/view/test_view.c','runtime/raster/raster.c','runtime/divide/divide.c','runtime/depth_fraction/normalized.c','diagnostic-depth/depth_counts.c']
command=[str(a.cc),*flags,*includes,*[str(s/f) for f in files],'-lm','-o',str(out/'check.exe')]
subprocess.run(command,env=env,check=True);r=subprocess.run([str(out/'check.exe')],env=env,check=True,capture_output=True,text=True)
(out/'stdout.txt').write_text(r.stdout)
receipt={'status':'PASS','stdout':r.stdout,'rom_sha256':json.loads((a.candidate/'candidate-receipt.json').read_text())['sha256'],'flags':flags,'sources':{f:hashlib.sha256((s/f).read_bytes()).hexdigest() for f in files}}
(out/'host-receipt.json').write_text(json.dumps(receipt,indent=2)+'\n');print(r.stdout)
