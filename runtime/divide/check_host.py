"""Verify exact division bounds with C overflow traps and integer-only oracle."""
from pathlib import Path
import argparse,ctypes as C,hashlib,json,os,random,subprocess
ROOT=Path(__file__).resolve().parents[2]
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--cc',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args();out=a.output.resolve()
    if not out.is_relative_to(ROOT/'build') or (out/'validation-receipt.json').exists():raise SystemExit('Use a fresh owning build output')
    out.mkdir(parents=True,exist_ok=True);source=ROOT/'runtime/divide';env=dict(os.environ);env['PATH']=str(a.cc.parent)+os.pathsep+env.get('PATH','')
    flags=['-std=c11','-O2','-Wall','-Wextra','-Werror','-pedantic','-ftrapv','-fsanitize=undefined','-fsanitize-undefined-trap-on-error']
    command=[str(a.cc),*flags,str(source/'divide.c'),str(source/'test_divide.c'),'-o',str(out/'check.exe')];subprocess.run(command,env=env,check=True)
    run=subprocess.run([str(out/'check.exe')],env=env,text=True,capture_output=True,check=True);(out/'host.txt').write_text(run.stdout)
    subprocess.run([str(a.cc),*flags,'-shared',str(source/'divide.c'),'-o',str(out/'divide.dll')],env=env,check=True)
    dll_directory=os.add_dll_directory(str(a.cc.parent)) if os.name=='nt' else None
    library=C.CDLL(str(out/'divide.dll'));domain=library.divide_unit_domain;domain.argtypes=[C.c_int64,C.c_int32];domain.restype=C.c_int
    generator=random.Random(0x391d1);cases=[]
    for d in [1,2,3,31,65535,2147483647]:
        low=-(1<<31)*d-(d-1);high=((1<<31)-1)*d+d-1
        cases.extend((n,d) for n in [-(1<<63),low-1,low,low+1,-1,0,1,high-1,high,high+1,(1<<63)-1])
    cases.extend((generator.randrange(-(1<<63),1<<63),generator.randrange(1,1<<31)) for _ in range(100000))
    for _ in range(10000):
        d=generator.randrange(1,1<<31);low=-(1<<31)*d-(d-1);high=((1<<31)-1)*d+d-1
        cases.extend((n,d) for n in [low-1,low,low+1,high-1,high,high+1])
    accepted=0
    for n,d in cases:
        q=abs(n)//d
        if n<0:q=-q
        expected=0 if -(1<<31)<=q<(1<<31) else 2
        if domain(n,d)!=expected:raise SystemExit('Exact integer domain oracle mismatch')
        accepted+=expected==0
    for d in [0,-1,-(1<<31)]:
        if domain(0,d)!=1:raise SystemExit('Invalid divisor accepted')
    result={'status':'PASS','cases':len(cases),'accepted_32bit_quotients':accepted,'oracle':'Python arbitrary-precision abs(n)//positive_d with sign restoration; no floating-point','compiler_sha256':digest(a.cc),'sources':{str(f.relative_to(ROOT)):digest(f) for f in source.glob('*') if f.is_file()},'overflow_checks':'C-ftrapv and undefined-behavior trap','hardware':'Host has no MMIO path; exact target software-comparison proof still required'}
    (out/'validation-receipt.json').write_text(json.dumps(result,indent=2)+'\n');print(run.stdout.strip());print(json.dumps({k:result[k] for k in ['status','cases','accepted_32bit_quotients']}))
    if dll_directory:dll_directory.close()
if __name__=='__main__':main()
