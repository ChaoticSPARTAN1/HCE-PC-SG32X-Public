#include "culling.h"

#define CULL_TAG UINT32_C(0x43554c31)
#define ROT_ONE INT32_C(1073741824)
static uint64_t absolute(int64_t value)
{
 /* Used only for bounded matrix products/sums, never INT64_MIN. */
 return value<0 ? (uint64_t)(-value) : (uint64_t)value;
}
CullStatus cull_prepare(const ViewCamera *camera,const ViewFrustum *frustum,CullPrepared *out)
{
 CullPrepared prepared; unsigned row,other,i;
 if(!out)return CULL_INVALID;
 out->tag=0;
 if(!camera || !frustum || frustum->near_z<256 || frustum->far_z<=frustum->near_z ||
 frustum->tan_x<4096 || frustum->tan_x>1048576 ||
 frustum->tan_y<4096 || frustum->tan_y>1048576)return CULL_INVALID;
 for(row=0;row<3;row++) {
  int64_t length=0,offset=0;uint64_t sum=0;
  for(i=0;i<3;i++) {
   int32_t value=camera->basis[row*3+i];
   if(value < -ROT_ONE || value>ROT_ONE)return CULL_INVALID;
   sum+=absolute(value);length+=(int64_t)value*value;
   offset+=(int64_t)value*camera->position[i];
   prepared.basis[row*3+i]=value;
  }
  if(sum>INT32_MAX || absolute(length-((int64_t)1<<60))>((uint64_t)1<<34))return CULL_INVALID;
  for(other=0;other<row;other++) {
   int64_t dot=0;
   for(i=0;i<3;i++)dot+=(int64_t)camera->basis[row*3+i]*camera->basis[other*3+i];
   if(absolute(dot)>((uint64_t)1<<34))return CULL_INVALID;
  }
  prepared.camera_dot[row]=offset;
 }
 prepared.tag=CULL_TAG;prepared.frustum=*frustum;*out=prepared;return CULL_READY;
}
static int64_t floor_q30(int64_t value)
{
 int64_t q=value/ROT_ONE;
 return q-(value%ROT_ONE<0);
}
static int64_t ceil_q30(int64_t value)
{
 int64_t q=value/ROT_ONE;
 return q+(value%ROT_ONE>0);
}
CullResult cull_test_aabb(const CullPrepared *view,const CullAabb *bounds)
{
 int32_t lower[3],upper[3];unsigned pass,row,i;
 if(!view || !bounds || view->tag!=CULL_TAG)return CULL_MAYBE;
 for(i=0;i<3;i++)if(bounds->min[i]>bounds->max[i])return CULL_MAYBE;
 /* Depth first rejects rear/far nodes before computing horizontal/vertical
    intervals; then test each side pair as soon as its axis is available. */
 for(pass=0;pass<3;pass++) {
  int64_t low=0,high=0,reach;
  row=pass==0 ? 2 : pass-1;
  for(i=0;i<3;i++) {
   int32_t basis=view->basis[row*3+i];
   int32_t a=basis<0 ? bounds->max[i] : bounds->min[i];
   int32_t b=basis<0 ? bounds->min[i] : bounds->max[i];
   low+=(int64_t)a*basis;high+=(int64_t)b*basis;
  }
  low=floor_q30(low-view->camera_dot[row]);
  high=ceil_q30(high-view->camera_dot[row]);
  if(low<INT32_MIN || high>INT32_MAX)return CULL_MAYBE;
  lower[row]=(int32_t)low;upper[row]=(int32_t)high;
  if(row==2) {
   if(upper[2]<view->frustum.near_z || lower[2]>view->frustum.far_z)return CULL_OUTSIDE;
  } else {
   /* Positive tangents make upper Z the greatest possible side-plane term. */
   reach=(int64_t)upper[2]*(row==0 ? view->frustum.tan_x : view->frustum.tan_y);
   if(reach+(int64_t)upper[row]*65536<0 || reach-(int64_t)lower[row]*65536<0)return CULL_OUTSIDE;
  }
 }
 return CULL_MAYBE;
}
