#include "depth_test.h"
#include "view.h"
#include <limits.h>
static uint32_t seed=0x12de391u;
static uint32_t next(void){seed=seed*1664525u+1013904223u;return seed;}
static uint32_t fraction(uint64_t n,uint64_t d)
{unsigned i;uint32_t q=0;if(n>=d)return 1u<<30;for(i=0;i<30;i++){n*=2;q*=2;if(n>=d){n-=d;q++;}}return q;}
int depth_target_validate(BenchTimer *timer,unsigned corrupt,DepthReport *report)
{
    ViewCamera camera={{0,0,0},{1073741824,0,0,0,1073741824,0,0,0,1073741824}};
    ViewViewport viewport={0,0,160,112};unsigned i;uint32_t hash=0,fast=depth_fast_count,fallback=depth_fallback_count;
    for(i=0;i<2048;i++){
        ViewFrustum frustum;ViewPrepared prepared;ViewVertex vertex={0};ViewProjectedVertex result;uint32_t q;uint16_t expected;
        frustum.near_z=256+(int32_t)(next()%100000u);
        frustum.far_z=frustum.near_z+1+(int32_t)(next()%(uint32_t)(INT32_MAX-frustum.near_z-1));
        frustum.tan_x=frustum.tan_y=65536;
        vertex.z=frustum.near_z+(int32_t)(next()%(uint32_t)(frustum.far_z-frustum.near_z+1));
        if(!(i&31))vertex.z=frustum.near_z;
        if((i&31)==1)vertex.z=frustum.far_z;
        if(view_prepare(&camera,&frustum,&viewport,&prepared)!=VIEW_OK || view_project_vertex(&prepared,&vertex,vertex.z,&result)!=VIEW_OK)return 0;
        q=fraction((uint64_t)frustum.far_z*(uint32_t)(vertex.z-frustum.near_z),(uint64_t)vertex.z*(uint32_t)(frustum.far_z-frustum.near_z));
        expected=(uint16_t)(((uint64_t)q*65534u+(1u<<29))>>30);if(corrupt && i==7)expected^=1;
        if(result.raster.depth!=expected)return 0;
        hash=hash*16777619u+expected;bench_timer_poll(timer);
    }
    for(i=0;i<24;i++)report->words[i]=0;
    report->words[0]=0x44505443u;report->words[1]=1;report->words[2]=2048;
    report->words[3]=depth_fast_count-fast;report->words[4]=depth_fallback_count-fallback;report->words[5]=hash;
    report->words[23]=report->words[0];for(i=1;i<23;i++)report->words[23]^=report->words[i];
    return report->words[3]+report->words[4]==2048;
}
