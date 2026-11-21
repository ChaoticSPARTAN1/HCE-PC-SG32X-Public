"""BigInt proof checks for normalized depth planning and ambiguous fallback."""
import argparse,collections,ctypes as C,hashlib,json,random
from pathlib import Path
LIMIT=((1<<31)-1)**2
SCALE=1<<30
class Plan(C.Structure):
 _fields_=[('dividend',C.c_uint64),('divisor',C.c_int32),('uncertainty',C.c_uint)]
def cases():
 for d in range(1,1025):
  for n in range(d+2):yield n,d,'exhaustive_small'
 for k in range(1,65535):
  q=(k*SCALE-(1<<29)+65533)//65534
  for d in [SCALE,LIMIT,LIMIT-1,(1<<61)+1,65537]:
   center=(q*d+SCALE-1)//SCALE
   for delta in [-2,-1,0,1,2]:
    n=center+delta
    if 0<=n<=LIMIT:yield n,d,'all_rounding_transitions'
 for bit in range(1,63):
  for d in [(1<<bit)-1,1<<bit,(1<<bit)+1,LIMIT-(1<<bit)]:
   if not 1<=d<=LIMIT:continue
   shift=max(d.bit_length()-30,0)
   for n in [0,1,d//2-1,d//2,d//2+1,d-1,d,d+1,LIMIT]:
    if 0<=n<=LIMIT:yield n,d,'power_and_limit'
   # Exact truncation-unit boundaries for numerator, with nearest neighbors.
   for units in [1,2,3,(d>>shift)//2,(d>>shift)-1]:
    for delta in [-1,0,1]:
     n=(units<<shift)+delta
     if 0<=n<=LIMIT:yield n,d,'truncation_boundaries'
 rng=random.Random(0xD3F032)
 for _ in range(200000):yield rng.randrange(LIMIT+1),rng.randrange(1,LIMIT+1),'random_domain'
 for _ in range(200000):
  d=min(rng.randrange(1,1<<rng.randrange(1,63)),LIMIT)
  yield rng.randrange(d),d,'random_bitwidth'
 for _ in range(100000):yield rng.getrandbits(64),rng.getrandbits(64),'random_uint64'
def main():
 p=argparse.ArgumentParser();p.add_argument('--library',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
 if a.output.exists():raise SystemExit('Use a fresh receipt')
 dll=C.CDLL(str(a.library.resolve()));plan=dll.depth_normalized_plan;resolve=dll.depth_normalized_resolve;exact=dll.depth_fraction_exact
 plan.argtypes=[C.c_uint64,C.c_uint64,C.POINTER(Plan)];plan.restype=C.c_int
 resolve.argtypes=[C.c_uint32,C.c_uint,C.POINTER(C.c_uint16)];resolve.restype=C.c_int
 exact.argtypes=[C.c_uint64,C.c_uint64,C.POINTER(C.c_uint16),C.POINTER(C.c_uint)];exact.restype=C.c_int
 counts=collections.defaultdict(collections.Counter);shifts=collections.Counter();max_delta=0;examples=[]
 for n,d,group in cases():
  out=Plan(123456,3456,789);before=bytes(out);status=plan(n,d,C.byref(out))
  if n>LIMIT or not 1<=d<=LIMIT:
   assert status==1 and bytes(out)==before;counts[group]['invalid_atomic']+=1;continue
  assert status==0 and 1<=out.divisor<=0x7fffffff
  q=out.dividend//out.divisor;assert 0<=q<=SCALE
  true_q=SCALE if n>=d else (n<<30)//d
  expected=(true_q*65534+(1<<29))>>30
  if n==0 or n>=d:
   assert out.divisor==1 and out.uncertainty==0 and out.dividend==true_q
  else:
   shift=max(d.bit_length()-30,0);shifts[shift]+=1
   assert out.dividend==(n>>shift)<<30 and out.divisor==d>>shift
   assert out.uncertainty==(2 if shift else 0)
   assert abs(q-true_q)<=out.uncertainty
   if shift:assert out.divisor>=1<<29
  max_delta=max(max_delta,abs(q-true_q))
  depth=C.c_uint16(12345);status=resolve(q,out.uncertainty,C.byref(depth))
  assert status in [0,2]
  if status==0:
   assert depth.value==expected;counts[group]['resolved_exact']+=1
  else:
   assert depth.value==12345 and out.uncertainty==2
   assert exact(n,d,C.byref(depth),None)==0 and depth.value==expected
   counts[group]['ambiguous_exact_fallback']+=1
   if len(examples)<5:examples.append([n,d,q,true_q,expected])
 # Directed invalid calls and independent resolve-domain contract.
 directed=0
 for n,d in [(0,0),(1,0),(LIMIT+1,1),(1,LIMIT+1),((1<<64)-1,1)]:
  out=Plan(123456,3456,789);before=bytes(out)
  assert plan(n,d,C.byref(out))==1 and bytes(out)==before;directed+=1
 assert plan(1,2,None)==1;directed+=1
 for q,u in [(SCALE+1,0),((1<<32)-1,2),(1,1),(1,3),(1,(1<<32)-1)]:
  out=C.c_uint16(12345);assert resolve(q,u,C.byref(out))==1 and out.value==12345;directed+=1
 assert resolve(1,0,None)==1;directed+=1
 receipt=dict(status='PASS',groups={k:dict(v) for k,v in counts.items()},cases=sum(sum(v.values()) for v in counts.values()),directed_invalid_atomicity=directed,maximum_observed_quotient_error=max_delta,normalization_shift_histogram=dict(sorted(shifts.items())),ambiguous_examples=examples,library_sha256=hashlib.sha256(a.library.read_bytes()).hexdigest(),test_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),scope='Exact arithmetic planning/resolution and host fallback only; no target division or FPS measurement')
 a.output.write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8');print(json.dumps(receipt,indent=2))
if __name__=='__main__':main()
