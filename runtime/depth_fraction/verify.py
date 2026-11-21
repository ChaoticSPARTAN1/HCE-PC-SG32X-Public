"""Exact Python integer oracle for the auxiliary depth quantizer DLL."""
import argparse,collections,ctypes as C,hashlib,json,random
from pathlib import Path
LIMIT=((1<<31)-1)**2
SCALE=1<<30

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--library',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
 if a.output.exists():raise SystemExit('Use a fresh receipt path')
 dll=C.CDLL(str(a.library.resolve()));f=dll.depth_fraction_exact
 f.argtypes=[C.c_uint64,C.c_uint64,C.POINTER(C.c_uint16),C.POINTER(C.c_uint)];f.restype=C.c_int
 hist=collections.Counter();counts=collections.Counter();groups=collections.defaultdict(collections.Counter);worst=[]
 def check(n,d,group):
  depth=C.c_uint16(12345);bits=C.c_uint(87654)
  status=f(n,d,C.byref(depth),C.byref(bits))
  expected=65534 if n>=d else ((((n<<30)//d)*65534+(1<<29))>>30)
  assert status==0 and depth.value==expected,(n,d,status,depth.value,expected)
  assert bits.value==0 if n==0 or n>=d else 16<=bits.value<=30
  hist[bits.value]+=1;counts[group]+=1;groups[group][bits.value]+=1
  if bits.value==30 and len(worst)<8:worst.append([n,d,expected])
 for d in range(1,1025):
  for n in range(d+2):check(n,d,'exhaustive_denominators_1_1024')
 # Every possible output transition. q is the first Q30 integer rounding to k.
 # n neighbors straddle the first numerator whose floor-Q30 reaches q for each d.
 for k in range(1,65535):
  q=(k*SCALE-(1<<29)+65533)//65534
  for d in [SCALE,LIMIT,LIMIT-1,(1<<61)+1,65537]:
   center=(q*d+SCALE-1)//SCALE
   for delta in [-2,-1,0,1,2]:
    n=center+delta
    if 0<=n<=LIMIT:check(n,d,'all_rounding_transitions_five_denominators')
 for bit in range(63):
  for d in [1<<bit,(1<<bit)-1,(1<<bit)+1,LIMIT-(1<<bit)]:
   if not 1<=d<=LIMIT:continue
   for n in [0,1,d//2-1,d//2,d//2+1,d-1,d,d+1,LIMIT]:
    if 0<=n<=LIMIT:check(n,d,'power_and_limit_adversarial')
 rng=random.Random(0xD3F032)
 for _ in range(200000):
  d=rng.randrange(1,LIMIT+1);n=rng.randrange(LIMIT+1);check(n,d,'seeded_uniform_domain')
 for _ in range(200000):
  d=rng.randrange(1,1<<rng.randrange(1,63));d=min(d,LIMIT);n=rng.randrange(d);check(n,d,'seeded_bitwidth_fractions')
 invalid_random=0
 for _ in range(100000):
  n=rng.getrandbits(64);d=rng.getrandbits(64)
  if n<=LIMIT and 1<=d<=LIMIT:check(n,d,'seeded_uint64_valid_subset')
  else:
   depth=C.c_uint16(12345);bits=C.c_uint(87654)
   assert f(n,d,C.byref(depth),C.byref(bits))==1 and depth.value==12345 and bits.value==87654
   invalid_random+=1
 invalid=[(0,0),(1,0),(LIMIT+1,1),(1,LIMIT+1),((1<<64)-1,LIMIT),(LIMIT,(1<<64)-1)]
 for n,d in invalid:
  depth=C.c_uint16(12345);bits=C.c_uint(87654)
  assert f(n,d,C.byref(depth),C.byref(bits))==1 and depth.value==12345 and bits.value==87654
 bits=C.c_uint(87654);assert f(1,2,None,C.byref(bits))==1 and bits.value==87654
 depth=C.c_uint16();assert f(1,2,C.byref(depth),None)==0 and depth.value==32767
 receipt=dict(status='PASS',oracle='65534 if n>=d else (((n<<30)//d)*65534+2^29)>>30; valid domain only',counts=dict(counts),total=sum(counts.values()),iteration_histogram=dict(sorted(hist.items())),group_iteration_histograms={k:dict(sorted(v.items())) for k,v in groups.items()},group_mean_bits={k:sum(b*c for b,c in v.items())/sum(v.values()) for k,v in groups.items()},mean_bits=sum(k*v for k,v in hist.items())/sum(hist.values()),thirty_bit_examples=worst,invalid_output_atomicity_cases=len(invalid)+1+invalid_random,optional_iterations_null='PASS',library_sha256=hashlib.sha256(a.library.read_bytes()).hexdigest(),test_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),scope='Host correctness and iteration distribution only; no target timing or FPS claim')
 a.output.write_text(json.dumps(receipt,indent=2)+'\n');print(json.dumps(receipt,indent=2))
if __name__=='__main__':main()
