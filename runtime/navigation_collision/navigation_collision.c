#include "navigation_collision.h"
#define ONE INT32_C(1073741824)
#define BOUND INT32_C(134217728)
#define TAG_NCB1 UINT32_C(0x4e434231)
#define TAG_NCB2 UINT32_C(0x4e434232)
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
static inline uint32_t u32_fast(const uint8_t *p)
{
#if defined(__sh__) && defined(__GNUC__) && __BYTE_ORDER__ == __ORDER_BIG_ENDIAN__
 uint32_t word;
 __builtin_memcpy(&word, __builtin_assume_aligned(p, 4), sizeof word);
 return word;
#else
 return ((uint32_t)p[0]<<24)|((uint32_t)p[1]<<16)|((uint32_t)p[2]<<8)|p[3];
#endif
}
static inline int32_t s32_fast(const uint8_t *p)
{uint32_t u=u32_fast(p);return u<=INT32_MAX ? (int32_t)u : -(int32_t)(~u)-1;}
static inline int is_valid_tag(uint32_t tag)
{return tag==TAG_NCB1 || tag==TAG_NCB2;}
static inline int is_free_leaf(uint32_t c)
{return (c&NAV_COLLISION_FREE)!=0u && c!=NAV_COLLISION_SOLID;}
static inline int child_valid(uint32_t c,uint32_t nodes,uint32_t leaf_count,int is_ncb2)
{
 if(c==NAV_COLLISION_SOLID || c<nodes)return 1;
 if(!is_ncb2)return c==NAV_COLLISION_FREE;
 return (c&NAV_COLLISION_FREE)!=0u && (c&~NAV_COLLISION_FREE)<leaf_count;
}


static inline unsigned cert_index_value(const uint8_t *p,unsigned index)
{
 const uint8_t *v=p+2*index;
 #if defined(__GNUC__) && __BYTE_ORDER__ == __ORDER_BIG_ENDIAN__
 uint16_t n;__builtin_memcpy(&n,__builtin_assume_aligned(v,2),2);return n;
 #else
 return ((unsigned)v[0]<<8)|v[1];
 #endif
}
static uint32_t capsule_crc(const uint8_t *p,uint32_t bytes,void (*poll)(void *),void *ctx)
{
 static const uint32_t nibble[16] __attribute__((section(".rodata.nav_certs_crc")))={0x00000000u,0x1db71064u,0x3b6e20c8u,0x26d930acu,0x76dc4190u,0x6b6b51f4u,0x4db26158u,0x5005713cu,0xedb88320u,0xf00f9344u,0xd6d6a3e8u,0xcb61b38cu,0x9b64c2b0u,0x86d3d2d4u,0xa00ae278u,0xbdbdf21cu};
 uint32_t crc=UINT32_MAX;
 while(bytes) {
  unsigned chunk=bytes>256?256:bytes;bytes-=chunk;
  while(chunk--){crc^=*p++;crc=(crc>>4)^nibble[crc&15u];crc=(crc>>4)^nibble[crc&15u];}
  if(poll)poll(ctx);
 }return ~crc;
}
static __attribute__((noinline,section(".text.nav_collision_open_certs"),optimize("Os")))
void open_certs(NavCollision *t,const uint8_t *data,unsigned total,void (*poll)(void *),void *ctx)
{
 const uint8_t *p=data+t->bytes;unsigned bytes=total-t->bytes;
 /* Normal cartridge packets are word-aligned. An unaligned legacy input
    keeps its conservative BSP traversal before any direct table loads. */
 if(((uintptr_t)p&3u) || bytes<20 || u32(p)!=UINT32_C(0x43455233))return;
 unsigned n=u32(p+4),shift=u32(p+16),edges=t->nodes,idx_bytes=(2*t->nodes+5u)&~3u;
 if(shift<16u || shift>30u || !n || n>65535 || 20+idx_bytes+n*20!=bytes || capsule_crc(data,t->bytes,poll,ctx)!=u32(p+8) ||
     capsule_crc(p+16,bytes-16,poll,ctx)!=u32(p+12))return;
 /* One range per original node. A populated range requires exactly one
    solid child, which fixes its cell and direction without an extra key. */
 const uint8_t *index=p+20,*base=index+idx_bytes,*row=base;unsigned next=0;
 if(cert_index_value(index,0) || cert_index_value(index,edges)!=n)return;
 for(unsigned e=0;e<edges;++e) {
  unsigned end=cert_index_value(index,e+1);
  if(end<next || end>n || end-next>8)return;
  if(end!=next) {
   const uint8_t *node=data+t->node_offset+e*12u;
   if((u32(node+4)==NAV_COLLISION_SOLID)==(u32(node+8)==NAV_COLLISION_SOLID))return;
  }
  next=end;if(!(e&63u)&&poll)poll(ctx);
 }
 for(unsigned i=0;i<n;++i,row+=20) {
  unsigned max=u32(row+12);uint64_t norm=0;
  for(unsigned j=0;j<3;j++) {
   int32_t v=s32(row+4*j);if(v< -ONE || v>ONE)return;norm+=(int64_t)v*v;
  }
  if(!norm || max>0x7fffffffu || norm>(uint64_t)max*max ||
    (int64_t)s32(row+16)*(1u<<shift)< -(INT64_C(1)<<60) ||
    (int64_t)s32(row+16)*(1u<<shift)>(INT64_C(1)<<60))return;
  if(!(i&31u)&&poll)poll(ctx);
 }
 /* A verified extension is included in the bounded public byte count.
    Legacy inputs retain the packet header's exact original byte count. */
 t->bytes=total;
}
static __attribute__((noinline,optimize("Os")))
int solid_separated(const NavCollision *t,unsigned edge,const int32_t *a,const int32_t *b,uint32_t r,uint32_t half)
{
 /* A linear halfspace separates the entire swept capsule when both spine
    centers exceed its radius- and height-expanded outward support bound. */
 uint32_t base_bytes=u32_fast(t->data+24);
 if(t->bytes==base_bytes)return 0;
 const uint8_t *header=t->data+base_bytes,*index=header+20;
 unsigned node=edge>>1,lo=cert_index_value(index,node),hi=cert_index_value(index,node+1);
 const uint8_t *p=index+((2*t->nodes+5u)&~3u)+20*lo;
 uint32_t cert_scale=1u<<u32_fast(header+16);
 for(;lo<hi;++lo,p+=20) {
  int32_t x=s32_fast(p),y=s32_fast(p+4),z=s32_fast(p+8);
  int64_t bound=(int64_t)s32_fast(p+16)*cert_scale+
      (int64_t)u32_fast(p+12)*r+(int64_t)(z<0?-z:z)*half;
  if((int64_t)x*a[0]+(int64_t)y*a[1]+(int64_t)z*a[2]>bound &&
     (int64_t)x*b[0]+(int64_t)y*b[1]+(int64_t)z*b[2]>bound)return 1;
 }
 return 0;
}
#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
__attribute__((optimize("Os")))
#endif
NavCollisionStatus nav_collision_open_serviced(const uint8_t *data,uint32_t bytes,NavCollision *out,void (*poll)(void *),void *ctx)
{
 NavCollision t;uint32_t i,magic,version,min_header;int is_ncb2;
 if(!data || !out || bytes<32)return NAV_COLLISION_INVALID;
 magic=u32(data);
 if(!is_valid_tag(magic))return NAV_COLLISION_INVALID;
 is_ncb2=(magic==TAG_NCB2);
 min_header=is_ncb2 ? 64u : 32u;
 if(bytes<min_header)return NAV_COLLISION_INVALID;
 uint32_t total=bytes;
 if(is_ncb2 && u32(data+24)<bytes && u32(data+24)>=min_header)bytes=u32(data+24);
 if(u32(data+24)!=bytes)return NAV_COLLISION_INVALID;
 version=u32(data+4);
 if(version!=1 && version!=2)return NAV_COLLISION_INVALID;
 t.data=data;t.bytes=bytes;t.nodes=u32(data+8);t.planes=u32(data+12);t.node_offset=u32(data+16);t.plane_offset=u32(data+20);t.margin=u32(data+28);t.tag=magic;
 if(!t.nodes || t.nodes>65535 || !t.planes || t.planes>65535 || t.margin<4 || t.margin>65536 ||
  t.node_offset<min_header || t.plane_offset<min_header || (t.node_offset&3) || (t.plane_offset&3) ||
  t.node_offset>bytes || t.nodes>(bytes-t.node_offset)/12 ||
  t.plane_offset>bytes || t.planes>(bytes-t.plane_offset)/16 ||
  !(t.node_offset+t.nodes*12<=t.plane_offset || t.plane_offset+t.planes*16<=t.node_offset))return NAV_COLLISION_INVALID;
 t.material_offset=0;
 t.leaf_count=0;
 t.leaf_cluster_offset=0;
 if(!is_ncb2) {
  if(version==2) {
   uint32_t material_offset=t.plane_offset+t.planes*16;
   if(t.node_offset+t.nodes*12>t.plane_offset || bytes-material_offset!=t.planes)return NAV_COLLISION_INVALID;
   t.material_offset=material_offset;
   for(i=0;i<t.planes;i++)if(data[material_offset+i]>=33 && data[material_offset+i]!=UINT8_MAX)return NAV_COLLISION_INVALID;
  }
 } else {
  uint32_t after_planes=t.plane_offset+t.planes*16u;
  uint32_t expected_leaf_offset=after_planes;
  uint32_t leaf_padded;
  t.leaf_count=u32(data+48);
  t.leaf_cluster_offset=u32(data+52);
  if(!t.leaf_count || t.leaf_count>UINT32_C(0x7fffffff) || (t.leaf_cluster_offset&3u)!=0u ||
   t.node_offset+t.nodes*12u>t.plane_offset)return NAV_COLLISION_INVALID;
  if(version==2) {
   if(after_planes>bytes || bytes-after_planes<t.planes)return NAV_COLLISION_INVALID;
   t.material_offset=after_planes;
   for(i=0;i<t.planes;i++)if(data[after_planes+i]>=33 && data[after_planes+i]!=UINT8_MAX)return NAV_COLLISION_INVALID;
   expected_leaf_offset=(after_planes+t.planes+3u)&~3u;
  }
  if(t.leaf_cluster_offset!=expected_leaf_offset || t.leaf_cluster_offset>bytes)return NAV_COLLISION_INVALID;
  if(t.leaf_count>(bytes-t.leaf_cluster_offset)/2u)return NAV_COLLISION_INVALID;
  leaf_padded=(t.leaf_count*2u+3u)&~3u;
  if(bytes-t.leaf_cluster_offset!=leaf_padded)return NAV_COLLISION_INVALID;
 }
 for(i=0;i<t.nodes;i++) {
  if(!(i&63u)&&poll)poll(ctx);
  const uint8_t *n=data+t.node_offset+i*12;
  if(u32(n)>=t.planes || !child_valid(u32(n+4),t.nodes,t.leaf_count,is_ncb2) || !child_valid(u32(n+8),t.nodes,t.leaf_count,is_ncb2))return NAV_COLLISION_INVALID;
 }
 for(i=0;i<t.planes;i++) {
  if(!(i&63u)&&poll)poll(ctx);
  const uint8_t *p=data+t.plane_offset+i*16;int64_t norm=0;unsigned j;int32_t d=s32(p+12);
  if(d < -BOUND || d>BOUND)return NAV_COLLISION_INVALID;
  for(j=0;j<3;j++){int32_t n=s32(p+j*4);if(n < -ONE || n>ONE)return NAV_COLLISION_INVALID;norm+=(int64_t)n*n;}
  norm-=INT64_C(1)<<60;
  if(norm < -(INT64_C(1)<<38) || norm>(INT64_C(1)<<38))return NAV_COLLISION_INVALID;
 }
 if(is_ncb2) {
  if(total>bytes)open_certs(&t,data,total,poll,ctx);
  *out=t;
 } else {
  out->data=t.data;out->bytes=t.bytes;out->nodes=t.nodes;out->planes=t.planes;
  out->node_offset=t.node_offset;out->plane_offset=t.plane_offset;out->margin=t.margin;
  out->tag=t.tag;out->material_offset=t.material_offset;
 }
 return NAV_COLLISION_OK;
}
NavCollisionStatus nav_collision_open(const uint8_t *data,uint32_t bytes,NavCollision *out)
{return nav_collision_open_serviced(data,bytes,out,0,0);}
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
 struct Entry {uint32_t child,lo,hi;int32_t plane;} stack[64];
 unsigned top=0,j;
 NavCollisionHit found={.fraction_q16=65536};
 if(!t || !start || !end || !hit || !is_valid_tag(t->tag) || !t->data || !t->nodes || t->nodes>65535 || radius>262144 || halfsegment>524288)return NAV_COLLISION_INVALID;
 for(j=0;j<3;j++)if(start[j]<-BOUND || start[j]>BOUND || end[j]<-BOUND || end[j]>BOUND)return NAV_COLLISION_INVALID;
 const uint8_t *nodes_base=t->data+t->node_offset;
 const uint8_t *planes_base=t->data+t->plane_offset;
#if defined(__sh__) && defined(__GNUC__) && __BYTE_ORDER__ == __ORDER_BIG_ENDIAN__
 if((((uintptr_t)nodes_base|(uintptr_t)planes_base)&3u)!=0u)return NAV_COLLISION_INVALID;
#endif
 const int32_t sx=start[0],sy=start[1],sz=start[2];
 const int32_t dx=end[0]-sx,dy=end[1]-sy,dz=end[2]-sz;
 const int same_point=(dx|dy|dz)==0;
 const int64_t base_support=(int64_t)(radius+t->margin)*ONE;
 const uint32_t budget=t->nodes*4u+64u;
 uint32_t child=0,lo=0,hi=65536u;
 int32_t entry_plane=0;
 for(;;) {
  if(++found.visited>budget)return NAV_COLLISION_LIMIT;
  if((child>>30)==1u) {
   if(!found.blocked || lo<found.fraction_q16) {
    if(radius && t->tag==TAG_NCB2 && solid_separated(t,child-UINT32_C(0x40000000),start,end,radius+t->margin,halfsegment))goto pop_next;
    found.blocked=1;found.fraction_q16=lo;found.initial_overlap=(lo==0);found.entry_plane=entry_plane;
    if(lo==0)break;
   }
   goto pop_next;
  }
  if((child&NAV_COLLISION_FREE)!=0u || (found.blocked && lo>=found.fraction_q16))goto pop_next;
  if(child>=t->nodes)return NAV_COLLISION_INVALID;
  const uint8_t *n=nodes_base+child*12u;
  uint32_t plane=u32_fast(n),back=u32_fast(n+4),front=u32_fast(n+8);
  if(plane>=t->planes)return NAV_COLLISION_INVALID;
  /* Carry the original solid branch ID through the existing traversal stack. */
  if(back==NAV_COLLISION_SOLID)back=UINT32_C(0x40000000)+(child*2u);
  if(front==NAV_COLLISION_SOLID)front=UINT32_C(0x40000001)+(child*2u);
  const uint8_t *p=planes_base+plane*16u;
  int32_t nx=s32_fast(p),ny=s32_fast(p+4),nz=s32_fast(p+8);
  int64_t a=(int64_t)nx*sx+(int64_t)ny*sy+(int64_t)nz*sz-(int64_t)s32_fast(p+12)*ONE;
  int64_t b=same_point ? a : a+(int64_t)nx*dx+(int64_t)ny*dy+(int64_t)nz*dz;
  int64_t support=base_support+(int64_t)halfsegment*(nz<0 ? -(int64_t)nz : nz);
  if(a>support && b>support) {
   if(is_free_leaf(front))goto pop_next;
   child=front;continue;
  }
  if(a<-support && b<-support) {
   if(is_free_leaf(back))goto pop_next;
   child=back;continue;
  }
  uint32_t eff_hi=(found.blocked && found.fraction_q16<=hi) ? found.fraction_q16-1u : hi;
  uint32_t blo=lo,bhi=eff_hi,flo=lo,fhi=eff_hi;
  int hit_back=(!is_free_leaf(back)) && interval(support-a,support-b,&blo,&bhi);
  int hit_front=(!is_free_leaf(front)) && interval(a+support,b+support,&flo,&fhi);
  if(hit_back && hit_front) {
   if(top>=64u)return NAV_COLLISION_LIMIT;
   if(a<0) {
    stack[top++]=(struct Entry){front,flo,fhi,flo>lo ? -(int32_t)(plane+1u) : entry_plane};
    hit_front=0;
   } else {
    stack[top++]=(struct Entry){back,blo,bhi,blo>lo ? (int32_t)(plane+1u) : entry_plane};
    hit_back=0;
   }
  }
  if(hit_back) {
   if(blo>lo)entry_plane=(int32_t)(plane+1u);
   child=back;lo=blo;hi=bhi;continue;
  }
  if(hit_front) {
   if(flo>lo)entry_plane=-(int32_t)(plane+1u);
   child=front;lo=flo;hi=fhi;continue;
  }
 pop_next:
  while(top) {
   struct Entry e=stack[--top];
   if(!found.blocked || e.lo<found.fraction_q16) {
    child=e.child;lo=e.lo;hi=e.hi;entry_plane=e.plane;
    goto next_node;
   }
  }
  break;
 next_node:;
 }
 *hit=found;return NAV_COLLISION_OK;
}

uint8_t nav_collision_material(const NavCollision *t,const NavCollisionHit *hit,int32_t normal_q30[3])
{
 if(!t || !is_valid_tag(t->tag) || !t->material_offset || !hit || !hit->blocked || !normal_q30)return UINT8_MAX;
 int32_t entry=hit->entry_plane;
 if(!entry || entry < -(int32_t)t->planes || entry > (int32_t)t->planes)return UINT8_MAX;
 uint32_t plane=(uint32_t)(entry>0 ? entry-1 : -entry-1);
 const uint8_t *p=t->data+t->plane_offset+plane*16;
 for(unsigned i=0;i<3;i++)normal_q30[i]=entry>0 ? s32(p+i*4) : -s32(p+i*4);
 return t->data[t->material_offset+plane];
}

static void fraction_pair(uint64_t numerator,uint64_t denominator,uint32_t *floor_q16,uint32_t *ceil_q16)
{
 uint32_t q=0;unsigned i;
 if(numerator>=denominator){*floor_q16=65536u;*ceil_q16=65536u;return;}
 for(i=0;i<16u;i++){numerator<<=1;q<<=1;if(numerator>=denominator){numerator-=denominator;q++;}}
 *floor_q16=q;*ceil_q16=q+(numerator!=0u);
}

bool nav_collision_los_clear(const NavCollision *t,const int32_t start[3],const int32_t end[3])
{
 struct Entry {uint32_t child,lo,hi;} stack[64];
 unsigned top=0,j;
 uint32_t visited=0,budget,child=0,lo=0,hi=65536u;
 if(!t || !start || !end || !is_valid_tag(t->tag) || !t->data || !t->nodes || t->nodes>65535u)return false;
 for(j=0;j<3u;j++)if(start[j]<-BOUND || start[j]>BOUND || end[j]<-BOUND || end[j]>BOUND)return false;
 const uint8_t *nodes_base=t->data+t->node_offset;
 const uint8_t *planes_base=t->data+t->plane_offset;
#if defined(__sh__) && defined(__GNUC__) && __BYTE_ORDER__ == __ORDER_BIG_ENDIAN__
 if((((uintptr_t)nodes_base|(uintptr_t)planes_base)&3u)!=0u)return false;
#endif
 const int32_t sx=start[0],sy=start[1],sz=start[2];
 const int32_t dx=end[0]-sx,dy=end[1]-sy,dz=end[2]-sz;
 const int same_point=(dx|dy|dz)==0;
 budget=t->nodes*4u+64u;
 for(;;) {
  if(++visited>budget)return false;
  if(child==NAV_COLLISION_SOLID)return false;
  if((child&NAV_COLLISION_FREE)!=0u) {
   if(!top)return true;
   struct Entry e=stack[--top];
   child=e.child;lo=e.lo;hi=e.hi;
   continue;
  }
  if(child>=t->nodes)return false;
  const uint8_t *n=nodes_base+child*12u;
  uint32_t plane=u32_fast(n),back=u32_fast(n+4),front=u32_fast(n+8);
  if(plane>=t->planes)return false;
  const uint8_t *p=planes_base+plane*16u;
  int32_t nx=s32_fast(p),ny=s32_fast(p+4),nz=s32_fast(p+8);
  int64_t a=(int64_t)nx*sx+(int64_t)ny*sy+(int64_t)nz*sz-(int64_t)s32_fast(p+12)*ONE;
  int64_t b=same_point ? a : a+(int64_t)nx*dx+(int64_t)ny*dy+(int64_t)nz*dz;
  if(a>=0 && b>0){child=front;continue;}
  if(a>0 && b>=0){child=front;continue;}
  if(a<=0 && b<0){child=back;continue;}
  if(a<0 && b<=0){child=back;continue;}
  uint32_t back_lo=lo,back_hi=hi,front_lo=lo,front_hi=hi;
  int hit_back=1,hit_front=1;
  if(a<0 && b>0) {
   uint64_t am=(uint64_t)(-a);uint32_t tf,tc;
   fraction_pair(am,am+(uint64_t)b,&tf,&tc);
   if(tc<back_hi)back_hi=tc;
   if(tf>front_lo)front_lo=tf;
   hit_back=back_lo<=back_hi;
   hit_front=front_lo<=front_hi;
  } else if(a>0 && b<0) {
   uint64_t am=(uint64_t)a;uint32_t tf,tc;
   fraction_pair(am,am+(uint64_t)(-b),&tf,&tc);
   if(tc<front_hi)front_hi=tc;
   if(tf>back_lo)back_lo=tf;
   hit_front=front_lo<=front_hi;
   hit_back=back_lo<=back_hi;
  }
  if((hit_back && back==NAV_COLLISION_SOLID) || (hit_front && front==NAV_COLLISION_SOLID))return false;
  if(is_free_leaf(back))hit_back=0;
  if(is_free_leaf(front))hit_front=0;
  if(hit_back && hit_front) {
   if(top>=64u)return false;
   if(a<0) {
    stack[top++]=(struct Entry){front,front_lo,front_hi};
    child=back;lo=back_lo;hi=back_hi;
   } else {
    stack[top++]=(struct Entry){back,back_lo,back_hi};
    child=front;lo=front_lo;hi=front_hi;
   }
  } else if(hit_back) {
   child=back;lo=back_lo;hi=back_hi;
  } else if(hit_front) {
   child=front;lo=front_lo;hi=front_hi;
  } else {
   if(!top)return true;
   struct Entry e=stack[--top];
   child=e.child;lo=e.lo;hi=e.hi;
  }
 }
}

int32_t nav_collision_cluster_at(const NavCollision *t,const int32_t point[3])
{
 if(!t || !point || t->tag!=TAG_NCB2 || !t->data || !t->nodes || t->nodes>65535u || !t->leaf_count)return -1;
 for(unsigned j=0;j<3u;j++)if(point[j]<-BOUND || point[j]>BOUND)return -1;
 const uint8_t *nodes_base=t->data+t->node_offset;
 const uint8_t *planes_base=t->data+t->plane_offset;
#if defined(__sh__) && defined(__GNUC__) && __BYTE_ORDER__ == __ORDER_BIG_ENDIAN__
 if((((uintptr_t)nodes_base|(uintptr_t)planes_base)&3u)!=0u)return -1;
#endif
 uint64_t ax=point[0]<0 ? (uint64_t)(-(int64_t)point[0]) : (uint64_t)point[0];
 uint64_t ay=point[1]<0 ? (uint64_t)(-(int64_t)point[1]) : (uint64_t)point[1];
 uint64_t az=point[2]<0 ? (uint64_t)(-(int64_t)point[2]) : (uint64_t)point[2];
 /* Normal rounded by <= 0.5 Q30 per axis; plane distance rounded by <= 0.5 Q16.
  * Reject points within this Q46 band to guarantee zero false PVS culls. */
 int64_t error=(int64_t)((ax+ay+az+1u)/2u+(UINT64_C(1)<<29));
 uint32_t current=0;
 uint32_t limit=t->nodes<256u ? t->nodes : 256u;
 for(uint32_t step=0;step<limit;step++) {
  const uint8_t *n=nodes_base+current*12u;
  uint32_t plane=u32_fast(n);
  if(plane>=t->planes)return -1;
  const uint8_t *p=planes_base+plane*16u;
  int64_t dist=(int64_t)s32_fast(p)*point[0]+(int64_t)s32_fast(p+4)*point[1]+
               (int64_t)s32_fast(p+8)*point[2]-(int64_t)s32_fast(p+12)*ONE;
  if(dist>=-error && dist<=error)return -1;
  current=u32_fast(n+(dist<0 ? 4u : 8u));
  if(current==NAV_COLLISION_SOLID)return -1;
  if((current&NAV_COLLISION_FREE)!=0u) {
   uint32_t leaf=current&~NAV_COLLISION_FREE;
   if(leaf>=t->leaf_count)return -1;
   const uint8_t *c=t->data+t->leaf_cluster_offset+leaf*2u;
   uint16_t cluster=(uint16_t)(((uint16_t)c[0]<<8)|c[1]);
   return cluster==UINT16_MAX ? -1 : (int32_t)cluster;
  }
  if(current>=t->nodes)return -1;
 }
 return -1;
}
