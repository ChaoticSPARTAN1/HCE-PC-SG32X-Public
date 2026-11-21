"""Check scanline bounds against independent per-pixel halfspaces."""
from pathlib import Path
import argparse,hashlib,json,os,subprocess
ROOT=Path(__file__).resolve().parents[2]
p=argparse.ArgumentParser();p.add_argument('--cc',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args();out=a.output.resolve()
if not out.is_relative_to(ROOT/'build') or (out/'validation-receipt.json').exists():raise SystemExit('Use a fresh owning build output')
out.mkdir(parents=True,exist_ok=True);env=dict(os.environ);env['PATH']=str(a.cc.parent)+os.pathsep+env.get('PATH','')
command=[str(a.cc),'-std=c11','-O2','-Wall','-Wextra','-Werror','-pedantic','-ftrapv','-fsanitize=undefined','-fsanitize-undefined-trap-on-error','-I',str(ROOT/'runtime/divide'),str(ROOT/'runtime/scan_edges/scan_edges.c'),str(ROOT/'runtime/scan_edges/test_scan_edges.c'),str(ROOT/'runtime/divide/divide.c'),'-o',str(out/'check.exe')]
subprocess.run(command,env=env,check=True);run=subprocess.run([str(out/'check.exe')],env=env,text=True,capture_output=True,check=True);(out/'host.txt').write_text(run.stdout)
def sha(f):return hashlib.sha256(f.read_bytes()).hexdigest()
result={'status':'PASS','coefficient_sets':40000,'oracle':'Independent int64 per-pixel halfspace evaluation; no bound formula used by oracle','checks':'Signedfloor/negative/zeroedges,after-lastadvance,extreme32bitbounds,atomicinvalid/range/doneoutput; UB/-ftrapv','compiler_sha256':sha(a.cc),'sources':{str(f.relative_to(ROOT)):sha(f) for f in (ROOT/'runtime/scan_edges').glob('*') if f.is_file()}}
(out/'validation-receipt.json').write_text(json.dumps(result,indent=2)+'\n');print(run.stdout.strip())
