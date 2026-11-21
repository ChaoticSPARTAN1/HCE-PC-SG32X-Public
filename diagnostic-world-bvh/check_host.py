"""Check the auxiliary fixed-point camera pipeline without reading game inputs."""
from pathlib import Path
import argparse,os,subprocess
ROOT=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser();parser.add_argument('--cc',type=Path,required=True);parser.add_argument('--sanitize',action='store_true');args=parser.parse_args()
out=ROOT/'build/view-host';out.mkdir(parents=True,exist_ok=True)
env=dict(os.environ);env['PATH']=str(args.cc.parent)+os.pathsep+env.get('PATH','')
flags=['-std=c11','-Wall','-Wextra','-Werror','-pedantic','-O2']
if args.sanitize:flags+=['-fsanitize=undefined','-fsanitize-undefined-trap-on-error']
command=[str(args.cc),*flags,'-I',str(ROOT/'runtime/raster'),'-I',str(ROOT/'runtime/view'),str(ROOT/'runtime/view/view.c'),str(ROOT/'runtime/view/test_view.c'),str(ROOT/'runtime/raster/raster.c'),'-lm','-o',str(out/'check.exe')]
subprocess.run(command,env=env,check=True);subprocess.run([str(out/'check.exe')],env=env,check=True)
packet=[str(args.cc),*flags,'-I',str(ROOT/'runtime/raster'),str(ROOT/'diagnostic-world-bvh/textures.c'),str(ROOT/'diagnostic-world-bvh/test_textures.c'),'-o',str(out/'textures.exe')]
subprocess.run(packet,env=env,check=True);subprocess.run([str(out/'textures.exe')],env=env,check=True)
