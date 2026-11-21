"""Compile bounded raster correctness checks independently of the game scaffold."""
from pathlib import Path
import argparse,os,subprocess
ROOT=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser();parser.add_argument('--cc',type=Path,required=True);parser.add_argument('--sanitize',action='store_true');args=parser.parse_args()
out=ROOT/'build/raster-host';out.mkdir(parents=True,exist_ok=True)
env=dict(os.environ);env['PATH']=str(args.cc.parent)+os.pathsep+env.get('PATH','')
command=[str(args.cc),'-std=c11','-Wall','-Wextra','-Werror','-pedantic','-O2','-I',str(ROOT/'runtime/raster'),
         str(ROOT/'runtime/raster/raster.c'),str(ROOT/'runtime/raster/test_raster.c'),'-o',str(out/'check.exe')]
if args.sanitize:command[1:1]=['-fsanitize=undefined','-fsanitize-undefined-trap-on-error']
subprocess.run(command,env=env,check=True);subprocess.run([str(out/'check.exe')],env=env,check=True)
timer=[str(args.cc),'-std=c11','-Wall','-Wextra','-Werror','-pedantic','-O2','-I',str(ROOT/'diagnostic-raster'),
       str(ROOT/'diagnostic-raster/timer.c'),str(ROOT/'diagnostic-raster/test_timer.c'),'-o',str(out/'timer.exe')]
if args.sanitize:timer[1:1]=['-fsanitize=undefined','-fsanitize-undefined-trap-on-error']
subprocess.run(timer,env=env,check=True);subprocess.run([str(out/'timer.exe')],env=env,check=True)
expand=[str(args.cc),'-std=c11','-Wall','-Wextra','-Werror','-pedantic','-O2','-I',str(ROOT/'diagnostic-raster'),'-I',str(ROOT/'runtime/raster'),
        str(ROOT/'diagnostic-raster/expand.c'),str(ROOT/'diagnostic-raster/test_expand.c'),'-o',str(out/'expand.exe')]
if args.sanitize:expand[1:1]=['-fsanitize=undefined','-fsanitize-undefined-trap-on-error']
subprocess.run(expand,env=env,check=True);subprocess.run([str(out/'expand.exe')],env=env,check=True)
