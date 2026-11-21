#include "navigation_collision.h"
#define ONE INT32_C(1073741824)
#define BOUND INT32_C(134217728)
#define TAG UINT32_C(0x4e434231)
static uint32_t u32(const uint8_t *p)
{
#if defined(__GNUC__) && __BYTE_ORDER__ == __ORDER_BIG_ENDIAN__
 if (((uintptr_t)p & 3u) == 0u) {
  uint32_t word;
  __builtin_memcpy(&word, __builtin_assume_aligned(p, 4), sizeof word);
  return word;
 }
#endif
 return ((uint32_t)p[0]<<24)|((uint32_t)p[1]<<16)|((uint32_t)p[2]<<8)|p[3];}
static int32_t s32(const uint8_t *p)
{uint32_t u=u32(p);return u<=INT32_MAX ? (int32_t)u : -(int32_t)(~u)-1;}
static int child_valid(uint32_t c,uint32_t nodes)
{return c==NAV_COLLISION_FREE || c==NAV_COLLISION_SOLID || c<nodes;}
NavCollisionStatus nav_collision_open(const uint8_t *data,uint32_t bytes,NavCollision *out)
{
 NavCollision t;uint32_t i;
 if(!data || !out || bytes<32 || u32(data)!=TAG || u32(data+4)!=1 || u32(data+24)!=bytes)return NAV_COLLISION_INVALID;
 t.data=data;t.bytes=bytes;t.nodes=u32(data+8);t.planes=u32(data+12);t.node_offset=u32(data+16);t.plane_offset=u32(data+20);t.margin=u32(data+28);t.tag=TAG;
 if(!t.nodes || t.nodes>65535 || !t.planes || t.planes>65535 || t.margin<4 || t.margin>65536 ||
  t.node_offset<32 || t.plane_offset<32 || (t.node_offset&3) || (t.plane_offset&3) ||
  t.node_offset>bytes || t.nodes>(bytes-t.node_offset)/12 ||
  t.plane_offset>bytes || t.planes>(bytes-t.plane_offset)/16 ||
  !(t.node_offset+t.nodes*12<=t.plane_offset || t.plane_offset+t.planes*16<=t.node_offset))return NAV_COLLISION_INVALID;
 for(i=0;i<t.nodes;i++) {
  const uint8_t *n=data+t.node_offset+i*12;
  if(u32(n)>=t.planes || !child_valid(u32(n+4),t.nodes) || !child_valid(u32(n+8),t.nodes))return NAV_COLLISION_INVALID;
 }
 for(i=0;i<t.planes;i++) {
  const uint8_t *p=data+t.plane_offset+i*16;int64_t norm=0;unsigned j;int32_t d=s32(p+12);
  if(d < -BOUND || d>BOUND)return NAV_COLLISION_INVALID;
  for(j=0;j<3;j++){int32_t n=s32(p+j*4);if(n < -ONE || n>ONE)return NAV_COLLISION_INVALID;norm+=(int64_t)n*n;}
  norm-=INT64_C(1)<<60;
  if(norm < -(INT64_C(1)<<38) || norm>(INT64_C(1)<<38))return NAV_COLLISION_INVALID;
 }
 *out=t;return NAV_COLLISION_OK;
}
/* numerator <= denominator. Fraction computation avoids wide division helpers. */
static uint32_t fraction(uint64_t numerator,uint64_t denominator,int ceil_result)
{
 uint32_t q=0;unsigned i;
 if(numerator>=denominator)return 65536;
 for(i=0;i<16;i++){numerator*=2;q*=2;if(numerator>=denominator){numerator-=denominator;q++;}}
 return q+(ceil_result && numerator!=0);
}
static int interval(int64_t a,int64_t b,uint32_t *lo,uint32_t *hi)
{
 uint32_t bound;
 if(a>=0 && b>=0)return 1;
 if(a<0 && b<0)return 0;
 if(a<0){bound=fraction((uint64_t)(-a),(uint64_t)(b-a),0);if(bound>*lo)*lo=bound;}
 else {bound=fraction((uint64_t)a,(uint64_t)(a-b),1);if(bound<*hi)*hi=bound;}
 return *lo<=*hi;
}
NavCollisionStatus nav_collision_sweep(const NavCollision *t,const int32_t start[3],
 const int32_t end[3],uint32_t radius,uint32_t halfsegment,NavCollisionHit *hit)
{
 struct Entry {uint32_t child,lo,hi;} stack[64];unsigned top=0,j;
 NavCollisionHit found={0,65536,0,0};uint32_t budget;
 if(!t || !start || !end || !hit || t->tag!=TAG || !t->data || !t->nodes || t->nodes>65535 || radius>262144 || halfsegment>524288)return NAV_COLLISION_INVALID;
 for(j=0;j<3;j++)if(start[j]<-BOUND || start[j]>BOUND || end[j]<-BOUND || end[j]>BOUND)return NAV_COLLISION_INVALID;
 budget=t->nodes*4+64;stack[top++]=(struct Entry){0,0,65536};
 while(top) {
  struct Entry e=stack[--top];const uint8_t *n,*p;int64_t a=0,b=0,support;int32_t nz;
  uint32_t plane,back,front,lo,hi;
  if(++found.visited>budget)return NAV_COLLISION_LIMIT;
  if(found.blocked && e.lo>=found.fraction_q16)continue;
  if(e.child==NAV_COLLISION_FREE)continue;
  if(e.child==NAV_COLLISION_SOLID){found.blocked=1;found.fraction_q16=e.lo;found.initial_overlap=e.lo==0;continue;}
  if(e.child>=t->nodes)return NAV_COLLISION_INVALID;
  n=t->data+t->node_offset+e.child*12;plane=u32(n);back=u32(n+4);front=u32(n+8);
  if(plane>=t->planes || !child_valid(back,t->nodes) || !child_valid(front,t->nodes))return NAV_COLLISION_INVALID;
  p=t->data+t->plane_offset+plane*16;nz=s32(p+8);
  int32_t nx=s32(p),ny=s32(p+4);
  int64_t offset=(int64_t)s32(p+12)*ONE;
  int64_t xy=(int64_t)nx*start[0]+(int64_t)ny*start[1]-offset;
  a=xy+(int64_t)nz*start[2];
  b=((int64_t)nx*end[0]+(int64_t)ny*end[1]-offset)+(int64_t)nz*end[2];
  support=(int64_t)(radius+t->margin)*ONE+(int64_t)halfsegment*(nz<0 ? -(int64_t)nz : nz);
  lo=e.lo;hi=e.hi;
  if(interval(support-a,support-b,&lo,&hi)) {
   if(top>=64)return NAV_COLLISION_LIMIT;
   stack[top++]=(struct Entry){back,lo,hi};
  }
  lo=e.lo;hi=e.hi;
  if(interval(a+support,b+support,&lo,&hi)) {
   if(top>=64)return NAV_COLLISION_LIMIT;
   stack[top++]=(struct Entry){front,lo,hi};
  }
 }
 *hit=found;return NAV_COLLISION_OK;
}
