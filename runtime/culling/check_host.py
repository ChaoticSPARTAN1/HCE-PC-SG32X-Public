"""Build the real culler with overflow traps, then compare to exact integer math."""
from pathlib import Path
import argparse,os,shutil,subprocess,sys
ROOT=Path(__file__).resolve().parents[2]
def main():
    p=argparse.ArgumentParser();p.add_argument('--cc',default='gcc');p.add_argument('--bvh',type=Path)
    p.add_argument('--cases',type=int,default=50000);args=p.parse_args()
    cc=shutil.which(args.cc)
    if not cc:raise SystemExit('Supply a host C compiler')
    out=ROOT/'build/culling-host';out.mkdir(parents=True,exist_ok=True)
    env=dict(os.environ);env['PATH']=str(Path(cc).parent)+os.pathsep+env.get('PATH','')
    flags=['-std=c11','-Wall','-Wextra','-Werror','-pedantic','-O2','-ftrapv',
           '-fsanitize=undefined','-fsanitize-undefined-trap-on-error','-fno-sanitize-recover=all',
           '-I',str(ROOT/'runtime/culling'),'-I',str(ROOT/'runtime/view'),'-I',str(ROOT/'runtime/raster')]
    source=ROOT/'runtime/culling/culling.c';test=out/('test-culling.exe' if os.name=='nt' else 'test-culling')
    subprocess.run([cc,*flags,str(source),str(ROOT/'runtime/culling/test_culling.c'),'-o',str(test)],env=env,check=True)
    subprocess.run([str(test)],env=env,check=True)
    library=out/('culling-reference.dll' if os.name=='nt' else 'culling-reference.so')
    subprocess.run([cc,*flags,'-shared','-static-libgcc',*(['-fPIC'] if os.name!='nt' else []),str(source),'-o',str(library)],env=env,check=True)
    command=[sys.executable,'-B',str(ROOT/'runtime/culling/reference_check.py'),'--library',str(library),'--cases',str(args.cases)]
    if args.bvh:command+=['--bvh',str(args.bvh.resolve())]
    subprocess.run(command,env=env,check=True)
    print('PASS C boundaries, invalidation and full-range inputs under signed-overflow/undefined-behavior traps')
if __name__=='__main__':main()
