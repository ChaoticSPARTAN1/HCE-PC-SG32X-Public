"""Synthetic exact-rational checks for conservative capsule BSP sweep."""
import argparse,ctypes as C,struct,random,json,hashlib,math
from fractions import Fraction
from pathlib import Path
ONE=1<<30;FREE=0x80000000;SOLID=0xffffffff
class Tree(C.Structure):
 _fields_=[('data',C.POINTER(C.c_uint8))]+[(n,C.c_uint32) for n in ['bytes','nodes','planes','node_offset','plane_offset','margin','tag','material_offset']]
class Hit(C.Structure):
 _fields_=[(n,C.c_uint32) for n in ['blocked','fraction_q16','initial_overlap','visited']]+[('entry_plane',C.c_int32)]
def packet(nodes,planes,margin=4):
 po=32+12*len(nodes);size=po+16*len(planes)
 return struct.pack('>8I',0x4e434231,1,len(nodes),len(planes),32,po,size,margin)+b''.join(struct.pack('>3I',*n) for n in nodes)+b''.join(struct.pack('>4i',*p) for p in planes)
def reference(nodes,planes,a,b,r,h):
 stack=[(0,Fraction(0),Fraction(1))];earliest=None
 while stack:
  node,lo,hi=stack.pop()
  if node==FREE:continue
  if node==SOLID:
   earliest=lo if earliest is None else min(earliest,lo);continue
  pi,back,front=nodes[node];p=planes[pi]
  da=sum(p[i]*a[i] for i in range(3))-p[3]*ONE
  db=sum(p[i]*b[i] for i in range(3))-p[3]*ONE
  support=(r+4)*ONE+h*abs(p[2])
  for child,x,y in [(back,support-da,support-db),(front,da+support,db+support)]:
   low,high=lo,hi
   if x<0 and y<0:continue
   if x<0:low=max(low,Fraction(-x,y-x))
   elif y<0:high=min(high,Fraction(x,x-y))
   if low<=high:stack.append((child,low,high))
 return earliest

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--library',type=Path,required=True);ap.add_argument('--output',type=Path,required=True);args=ap.parse_args()
 if args.output.exists():raise SystemExit('Use fresh receipt')
 dll=C.CDLL(str(args.library.resolve()));op=dll.nav_collision_open;sw=dll.nav_collision_sweep
 op.argtypes=[C.POINTER(C.c_uint8),C.c_uint32,C.POINTER(Tree)];op.restype=C.c_int
 sw.argtypes=[C.POINTER(Tree),C.POINTER(C.c_int32),C.POINTER(C.c_int32),C.c_uint32,C.c_uint32,C.POINTER(Hit)];sw.restype=C.c_int
 rng=random.Random(14032);queries=0;blocked=0;conservative_extra=0
 def check(nodes,planes,positions):
  nonlocal queries,blocked,conservative_extra
  raw=packet(nodes,planes);buf=(C.c_uint8*len(raw)).from_buffer_copy(raw);tree=Tree();assert op(buf,len(raw),C.byref(tree))==0
  for a,b,r,h in positions:
   ca=(C.c_int32*3)(*a);cb=(C.c_int32*3)(*b);hit=Hit(7,8,9,10)
   assert sw(C.byref(tree),ca,cb,r,h,C.byref(hit))==0
   expected=reference(nodes,planes,a,b,r,h);queries+=1
   if expected is not None:
    assert hit.blocked and hit.fraction_q16<=int(expected*65536),(a,b,expected,list((hit.blocked,hit.fraction_q16)))
   if hit.blocked:blocked+=1;conservative_extra+=expected is None
   else:assert hit.fraction_q16==65536
  return tree,buf
 # Plane z=0: free above, solid below. Parallel/touch/zero movement and sweep crossings.
 fixtures=[]
 for z0 in [-65536,-1,0,4,13112,65536]:
  for z1 in [-65536,-1,0,4,13112,65536]:fixtures.append(([0,0,z0],[65536,0,z1],13108,9831))
 check([(0,SOLID,FREE)],[(0,0,ONE,0)],fixtures)
 # Complete random finite trees, unit axis planes with both occupancy windings.
 for case in range(100):
  planes=[];nodes=[]
  for i in range(31):
   normal=[0,0,0]
   if case%2:
    values=[rng.uniform(-1,1) for _ in range(3)];length=math.sqrt(sum(v*v for v in values));normal=[round(v*ONE/length) for v in values]
   else:normal[rng.randrange(3)]=rng.choice([-ONE,ONE])
   planes.append((*normal,rng.randrange(-3*65536,3*65536)))
   children=[2*i+1,2*i+2] if i<15 else [rng.choice([FREE,SOLID]),rng.choice([FREE,SOLID])]
   nodes.append((i,*children))
  positions=[]
  for _ in range(100):positions.append(([rng.randrange(-5*65536,5*65536) for _ in range(3)],[rng.randrange(-5*65536,5*65536) for _ in range(3)],rng.randrange(32769),rng.randrange(65537)))
  check(nodes,planes,positions)
 check([(0,SOLID,FREE)],[(619925131,619925131,619925131,134217728)],[([-134217728]*3,[134217728]*3,262144,524288),([134217728]*3,[-134217728]*3,262144,524288)])
 # Cyclic query exceeds visit budget and leaves caller output unchanged.
 raw=packet([(0,0,FREE)],[(ONE,0,0,0)]);buf=(C.c_uint8*len(raw)).from_buffer_copy(raw);tree=Tree();assert op(buf,len(raw),C.byref(tree))==0
 a=(C.c_int32*3)(-65536,0,0);hit=Hit(7,8,9,10);before=bytes(hit)
 assert sw(C.byref(tree),a,a,0,0,C.byref(hit))==2 and bytes(hit)==before
 invalid=0
 for raw in [b'',packet([(3,SOLID,FREE)],[(ONE,0,0,0)]),packet([(0,123,FREE)],[(ONE,0,0,0)]),packet([(0,SOLID,FREE)],[(0,0,0,0)]),packet([(0,SOLID,FREE)],[(ONE,0,0,0)],0)]:
  buf=(C.c_uint8*len(raw)).from_buffer_copy(raw);tree=Tree();before=bytes(tree)
  assert op(buf,len(raw),C.byref(tree))==1 and bytes(tree)==before;invalid+=1
 # Invalid query output atomicity, coordinate/extents domain.
 tree,buf=check([(0,SOLID,FREE)],[(ONE,0,0,0)],[])
 for a,r,h in [([134217729,0,0],0,0),([0,0,0],262145,0),([0,0,0],0,524289)]:
  ca=(C.c_int32*3)(*a);hit=Hit(7,8,9,10);before=bytes(hit)
  assert sw(C.byref(tree),ca,ca,r,h,C.byref(hit))==1 and bytes(hit)==before;invalid+=1
 receipt=dict(status='PASS',queries=queries,blocked=blocked,conservative_false_positive_queries=conservative_extra,invalid_atomicity_cases=invalid,cycle_limit_atomicity='PASS',oracle='Python Fraction expanded-cell intersection, no false negatives',library_sha256=hashlib.sha256(args.library.read_bytes()).hexdigest(),scope='Synthetic bounded conservative source-BSP capsule query only; no physics or actual-source qualification')
 args.output.write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8');print(json.dumps(receipt,indent=2))
if __name__=='__main__':main()
