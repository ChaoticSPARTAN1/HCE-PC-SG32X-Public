"""Exact-integer corner oracle for the actual compiled culler; no source media needed."""
from pathlib import Path
import argparse,ctypes as C,itertools,math,random,struct
I32MIN=-(1<<31);I32MAX=(1<<31)-1;ROT=1<<30
class Camera(C.Structure):_fields_=[('position',C.c_int32*3),('basis',C.c_int32*9)]
class Frustum(C.Structure):_fields_=[('near_z',C.c_int32),('far_z',C.c_int32),('tan_x',C.c_int32),('tan_y',C.c_int32)]
class Bounds(C.Structure):_fields_=[('min',C.c_int32*3),('max',C.c_int32*3)]
class Prepared(C.Structure):_fields_=[('tag',C.c_uint32),('basis',C.c_int32*9),('camera_dot',C.c_int64*3),('frustum',Frustum)]
def rounded(n):return (n+ROT//2)//ROT if n>=0 else -((-n+ROT//2)//ROT)
def oracle(camera,frustum,bounds):
    corners=[]
    for corner in itertools.product(*[(bounds.min[i],bounds.max[i]) for i in range(3)]):
        corners.append([sum((corner[i]-camera.position[i])*camera.basis[row*3+i] for i in range(3)) for row in range(3)])
    low=[min(v[i] for v in corners)//ROT for i in range(3)]
    high=[-(-max(v[i] for v in corners)//ROT) for i in range(3)]
    n,f,tx,ty=frustum.near_z,frustum.far_z,frustum.tan_x,frustum.tan_y
    for axis in [2,0,1]:
        if low[axis]<I32MIN or high[axis]>I32MAX:return 0,corners
        maximum=([high[2]-n,f-low[2]] if axis==2 else
                 [high[2]*(tx if axis==0 else ty)+high[axis]*65536,
                  high[2]*(tx if axis==0 else ty)-low[axis]*65536])
        if min(maximum)<0:return 1,corners
    return 0,corners
def has_separating_plane(corners,frustum,scale):
    n,f,tx,ty=frustum.near_z*scale,frustum.far_z*scale,frustum.tan_x,frustum.tan_y
    distances=[[z-n,f-z,z*tx+x*65536,z*tx-x*65536,z*ty+y*65536,z*ty-y*65536] for x,y,z in corners]
    return any(max(row[plane] for row in distances)<0 for plane in range(6))
def basis(rng):
    yaw,pitch,roll=[rng.uniform(-math.pi,math.pi) for _ in range(3)]
    cy,sy,cp,sp,cr,sr=math.cos(yaw),math.sin(yaw),math.cos(pitch),math.sin(pitch),math.cos(roll),math.sin(roll)
    # Product of independently orthonormal rotations; quantize once to Q30.
    return [round(v*ROT) for v in (cr*cy-sr*sp*sy,-sr*cp,cr*sy+sr*sp*cy,
                                  sr*cy+cr*sp*sy,cr*cp,sr*sy-cr*sp*cy,
                                  -cp*sy,sp,cp*cy)]
def main():
    parser=argparse.ArgumentParser();parser.add_argument('--library',type=Path,required=True)
    parser.add_argument('--cases',type=int,default=50000);parser.add_argument('--bvh',type=Path)
    args=parser.parse_args();lib=C.CDLL(str(args.library.resolve()))
    lib.cull_prepare.argtypes=[C.POINTER(Camera),C.POINTER(Frustum),C.POINTER(Prepared)];lib.cull_prepare.restype=C.c_int
    lib.cull_test_aabb.argtypes=[C.POINTER(Prepared),C.POINTER(Bounds)];lib.cull_test_aabb.restype=C.c_int
    rng=random.Random(0x43554c31);outside=0;tested=0
    def check(camera,frustum,bounds):
        nonlocal outside,tested
        prepared=Prepared();assert lib.cull_prepare(C.byref(camera),C.byref(frustum),C.byref(prepared))==0
        observed=lib.cull_test_aabb(C.byref(prepared),C.byref(bounds));expected,corners=oracle(camera,frustum,bounds)
        assert observed==expected,(tested,observed,expected,list(camera.position),list(bounds.min),list(bounds.max))
        if observed:
            assert has_separating_plane(corners,frustum,ROT),(tested,'false cull exact corners')
            assert has_separating_plane([[rounded(v) for v in corner] for corner in corners],frustum,1),(tested,'false cull rounded corners')
            outside+=1
        tested+=1
    edge=[I32MIN,I32MIN+1,-ROT,-65536,-1,0,1,65536,ROT,I32MAX-1,I32MAX]
    for case in range(args.cases):
        position=[rng.choice(edge) if case%3==0 else rng.randint(-100000000,100000000) for _ in range(3)]
        rotation=basis(rng) if case%5 else [ROT,0,0,0,ROT,0,0,0,ROT]
        camera=Camera((C.c_int32*3)(*position),(C.c_int32*9)(*rotation))
        near=rng.choice([256,257,65535,65536,65537,1000000]);far=rng.randint(near+1,I32MAX)
        frustum=Frustum(near,far,rng.choice([4096,4097,65535,65536,1048575,1048576]),rng.randint(4096,1048576))
        low=[];high=[]
        for axis in range(3):
            if case%7==0:a,b=rng.choice(edge),rng.choice(edge)
            else:
                center=max(I32MIN,min(I32MAX,position[axis]+rng.randint(-20000000,20000000)))
                extent=rng.randint(0,1500000)
                a=max(I32MIN,center-extent);b=min(I32MAX,center+extent)
            low.append(min(a,b));high.append(max(a,b))
        check(camera,frustum,Bounds((C.c_int32*3)(*low),(C.c_int32*3)(*high)))
    source_nodes=0
    if args.bvh:
        data=args.bvh.read_bytes();header=struct.unpack_from('>16I',data)
        assert header[0]==0x42564831 and header[1]==1 and header[2]==len(data)
        count,offset=header[4],header[6];assert offset+count*32<=len(data)
        for index in range(count):
            values=struct.unpack_from('>6i',data,offset+index*32)
            for yaw in range(8):
                angle=yaw*math.pi/4;co=round(math.cos(angle)*ROT);si=round(math.sin(angle)*ROT)
                camera=Camera((C.c_int32*3)(0,0,0),(C.c_int32*9)(co,0,si,0,ROT,0,-si,0,co))
                check(camera,Frustum(65536,1000*65536,65536,49152),Bounds((C.c_int32*3)(*values[:3]),(C.c_int32*3)(*values[3:])))
            source_nodes+=1
    print(f'PASS exact-integer oracle: {tested} boxes, {outside} proven outside, {source_nodes} actual BVH nodes x8 orientations; zero false culls')
if __name__=='__main__':main()
