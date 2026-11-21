"""Host checks for coherent input snapshots; target protocol proof is separate."""
from pathlib import Path
import argparse,os,shutil,subprocess
ROOT=Path(__file__).resolve().parents[1]
def main():
    parser=argparse.ArgumentParser();parser.add_argument('--cc',default='gcc');args=parser.parse_args()
    cc=shutil.which(args.cc)
    if not cc:raise SystemExit('Supply a host compiler explicitly')
    out=ROOT/'build/input-host';out.mkdir(parents=True,exist_ok=True)
    env=dict(os.environ);env['PATH']=str(Path(cc).parent)+os.pathsep+env.get('PATH','')
    executable=out/('test-input.exe' if os.name=='nt' else 'test-input')
    subprocess.run([cc,'-std=c11','-Wall','-Wextra','-Werror','-pedantic','-O2',
                    '-I',str(ROOT/'runtime/input'),str(ROOT/'runtime/input/input.c'),
                    str(ROOT/'diagnostic-input/test_input.c'),'-o',str(executable)],env=env,check=True)
    subprocess.run([str(executable)],env=env,check=True)
    print('PASS coherent snapshots, edge transitions, overrides, invalid packets and sequence wrap')
if __name__=='__main__':main()
