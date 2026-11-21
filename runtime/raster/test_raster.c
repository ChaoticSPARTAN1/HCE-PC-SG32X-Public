#include "raster.h"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <limits.h>
#include <stdlib.h>

static uint8_t color[16*16+2];
static uint16_t depth[16*16+2];
static unsigned calls;
static void tick(void *context) {unsigned *count=context;(*count)++;}
static RasterSurface surface(unsigned w,unsigned h)
{
    RasterSurface s={color+1,depth+1,(uint16_t)w,(uint16_t)h,(uint16_t)w,0,0,(uint16_t)w,(uint16_t)h,w*h};
    memset(color,0xa5,sizeof(color));memset(depth,0xa5,sizeof(depth));return s;
}
static RasterVertex vertex(int x,int y,int u,int v,unsigned z)
{RasterVertex r={x*16,y*16,u*65536,v*65536,65536,(uint16_t)z};return r;}
static int64_t cross(const RasterVertex *a,const RasterVertex *b,int x,int y)
{return (int64_t)(b->x-a->x)*(y-a->y)-(int64_t)(b->y-a->y)*(x-a->x);}
static int reference(RasterVertex a,RasterVertex b,RasterVertex c,int x,int y)
{
    RasterVertex v[3],tmp;unsigned i;
    if(cross(&a,&b,c.x,c.y)==0)return 0;
    if(cross(&a,&b,c.x,c.y)<0){tmp=b;b=c;c=tmp;}
    v[0]=a;v[1]=b;v[2]=c;
    for(i=0;i<3;i++) {
        RasterVertex p=v[i],q=v[(i+1)%3];int64_t e=cross(&p,&q,x*16+8,y*16+8);
        int inclusive=q.y<p.y || (q.y==p.y && q.x>p.x);
        if(e<0 || (e==0 && !inclusive))return 0;
    }
    return 1;
}
static uint32_t seed=0x12345678;
static unsigned random_value(void) {seed=seed*1664525u+1013904223u;return seed;}
static uint8_t quality_color[64*64];
static uint16_t quality_depth[64*64];
static void quality(void)
{
    RasterSurface s={quality_color,quality_depth,64,64,64,0,0,64,64,4096};
    uint8_t texels[64];RasterTexture texture={texels,8,8,0,64};
    RasterVertex a[3]={vertex(0,0,0,0,100),vertex(64,0,8,0,100),vertex(0,64,0,8,100)};
    RasterVertex b[3]={vertex(64,0,8,0,100),vertex(64,64,8,8,100),vertex(0,64,0,8,100)};
    unsigned mode,i,errors[2]={0,0},maximum=0;
    a[1].q=16384;b[0].q=16384;b[1].q=16384;
    for(i=0;i<64;i++)texels[i]=(uint8_t)(i+1);
    for(mode=RASTER_AFFINE;mode<=RASTER_PERSPECTIVE_16;mode++) {
        assert(raster_clear(&s,0,0)==RASTER_OK);
        assert(raster_triangle(&s,a,mode,0,&texture,0,0)==RASTER_OK);
        assert(raster_triangle(&s,b,mode,0,&texture,0,0)==RASTER_OK);
        for(i=0;i<4096;i++) {
            double x=(i%64+0.5)/64,y=(i/64+0.5)/64;
            double weights[3],q=0,u=0,v=0;RasterVertex *tri;unsigned j,expected,actual;
            if(i%64+i/64<63){tri=a;weights[0]=1-x-y;weights[1]=x;weights[2]=y;}
            else {tri=b;weights[0]=1-y;weights[1]=x+y-1;weights[2]=1-x;}
            for(j=0;j<3;j++){q+=weights[j]*tri[j].q;u+=weights[j]*tri[j].q*(tri[j].u/65536.0);v+=weights[j]*tri[j].q*(tri[j].v/65536.0);}
            expected=1+(((unsigned)(v/q)&7)*8)+((unsigned)(u/q)&7);actual=s.color[i];
            assert(actual>=1 && actual<=64);
            if(actual!=expected)errors[mode-RASTER_AFFINE]++;
            if(mode==RASTER_PERSPECTIVE_16) {
                unsigned du=(unsigned)abs((int)((actual-1)%8)-(int)((expected-1)%8));
                unsigned dv=(unsigned)abs((int)((actual-1)/8)-(int)((expected-1)/8));
                if(du>maximum)maximum=du;
                if(dv>maximum)maximum=dv;
            }
        }
    }
    assert(errors[1]<errors[0] && maximum<=1);
    printf("QUALITY 64x64 q-ratio4: affine=%u/4096 mismatched texels; perspective16=%u/4096; maximum texel-coordinate error=%u\n",errors[0],errors[1],maximum);
}

int main(void)
{
    RasterSurface s=surface(4,4);RasterStats stats={0};RasterHooks hooks={tick,&calls};
    RasterVertex a[3]={vertex(0,0,0,0,100),vertex(4,0,4,0,100),vertex(0,4,0,4,100)};
    RasterVertex b[3]={vertex(4,0,4,0,100),vertex(4,4,4,4,100),vertex(0,4,0,4,100)};
    unsigned i,n;uint8_t first[256];uint8_t texels[16];RasterTexture texture={texels,4,4,0,16};
    assert(raster_clear(&s,0,&hooks)==RASTER_OK && calls==4);
    assert(raster_triangle(&s,a,RASTER_FLAT,3,0,&stats,&hooks)==RASTER_OK);
    assert(raster_triangle(&s,b,RASTER_FLAT,3,0,&stats,&hooks)==RASTER_OK);
    assert(stats.covered==16 && stats.written==16 && stats.depth_rejected==0);
    for(i=0;i<16;i++)assert(s.color[i]==3 && s.depth[i]==100);
    assert(color[0]==0xa5 && color[17]==0xa5 && depth[0]==0xa5a5 && depth[17]==0xa5a5);
    for(i=0;i<16;i++)texels[i]=(uint8_t)(i+1);
    raster_clear(&s,0,0);raster_triangle(&s,a,RASTER_AFFINE,0,&texture,0,0);raster_triangle(&s,b,RASTER_AFFINE,0,&texture,0,0);
    for(i=0;i<16;i++)assert(s.color[i]==i+1);
    memcpy(first,s.color,16);
    raster_clear(&s,0,0);raster_triangle(&s,a,RASTER_PERSPECTIVE_16,0,&texture,0,0);raster_triangle(&s,b,RASTER_PERSPECTIVE_16,0,&texture,0,0);
    assert(memcmp(first,s.color,16)==0);
    texture.masked=1;memset(texels,0,sizeof(texels));raster_clear(&s,9,0);
    memset(&stats,0,sizeof(stats));raster_triangle(&s,a,RASTER_AFFINE,0,&texture,&stats,0);
    assert(stats.masked==stats.covered && stats.written==0);
    for(i=0;i<16;i++)assert(s.depth[i]==65535 && s.color[i]==9);
    texture.masked=0;
    raster_clear(&s,0,0);raster_triangle(&s,a,RASTER_FLAT,3,0,0,0);
    for(i=0;i<3;i++)a[i].depth=200;
    memset(&stats,0,sizeof(stats));raster_triangle(&s,a,RASTER_FLAT,4,0,&stats,0);
    assert(stats.depth_rejected==stats.covered && stats.written==0);
    for(i=0;i<3;i++)a[i].depth=50;
    raster_triangle(&s,a,RASTER_FLAT,5,0,0,0);assert(s.color[0]==5);
    s.clip_x0=1;s.clip_y0=1;s.clip_x1=3;s.clip_y1=3;
    raster_clear(&s,7,0);assert(s.color[0]==5 && s.color[5]==7 && s.color[15]==0);
    s.clip_x1=5;assert(raster_clear(&s,0,0)==RASTER_INVALID);
    s=surface(8,8);raster_clear(&s,0,0);
    a[0].x=INT32_MIN;memcpy(first,s.color,64);
    assert(raster_triangle(&s,a,RASTER_FLAT,1,0,0,0)==RASTER_RANGE && memcmp(first,s.color,64)==0);
    a[0]=vertex(0,0,0,0,100);a[0].q=0;
    assert(raster_triangle(&s,a,RASTER_PERSPECTIVE_16,1,&texture,0,0)==RASTER_RANGE);
    for(n=0;n<2000;n++) {
        RasterVertex v[3];RasterStatus status;
        for(i=0;i<3;i++){v[i]=vertex(0,0,0,0,100);v[i].x=(int)(random_value()%385)-128;v[i].y=(int)(random_value()%385)-128;}
        raster_clear(&s,0,0);memset(&stats,0,sizeof(stats));
        status=raster_triangle(&s,v,RASTER_FLAT,1,0,&stats,&hooks);
        assert(status==RASTER_OK || status==RASTER_DEGENERATE);
        for(i=0;i<64;i++)assert(s.color[i]==reference(v[0],v[1],v[2],i%8,i/8));
        assert(color[0]==0xa5 && color[65]==0xa5 && depth[0]==0xa5a5 && depth[65]==0xa5a5);
    }
    for(i=0;i<16;i++)texels[i]=(uint8_t)(i+1);
    for(n=0;n<800;n++) {
        RasterVertex v[3];RasterStatus status;
        for(i=0;i<3;i++) {
            v[i].x=(int)(random_value()%16385)-8192;v[i].y=(int)(random_value()%16385)-8192;
            v[i].u=(int)(random_value()%33554433)-16777216;v[i].v=(int)(random_value()%33554433)-16777216;
            v[i].q=1024+(int)(random_value()%1000000);v[i].depth=(uint16_t)(1+random_value()%65534);
        }
        raster_clear(&s,0,0);status=raster_triangle(&s,v,n%3,1,&texture,0,0);
        assert(status==RASTER_OK || status==RASTER_RANGE || status==RASTER_DEGENERATE);
        for(i=0;i<64;i++) {
            if(status!=RASTER_OK)assert(s.color[i]==0);
            else assert((s.color[i]!=0)==reference(v[0],v[1],v[2],i%8,i/8));
        }
        assert(color[0]==0xa5 && color[65]==0xa5 && depth[0]==0xa5a5 && depth[65]==0xa5a5);
    }
    quality();
    {
        RasterSurface target={quality_color,quality_depth,64,64,64,0,0,64,64,4096};
        RasterVertex thin[3]={{0,0,0,0,1048576,100},{1024,1023,16777216,0,1048576,100},{1024,1024,0,16777216,1048576,100}};
        for(i=0;i<16;i++)texels[i]=(uint8_t)(i+1);
        texture.masked=RASTER_TEXTURE_CLAMP;
        raster_clear(&target,0,0);memset(&stats,0,sizeof(stats));
        assert(raster_triangle(&target,thin,RASTER_PERSPECTIVE_16,0,&texture,&stats,0)==RASTER_OK && stats.covered==64 && stats.written==64);
        for(i=0;i<4096;i++)assert(target.color[i]==(i%64==i/64 ? (i==0?9:13) : 0));
    }
    {
        unsigned mode;RasterSurface target=surface(4,4);RasterVertex a[3]={vertex(0,0,-4,-4,100),vertex(4,0,8,-4,100),vertex(0,4,-4,8,100)};
        RasterVertex b[3]={vertex(4,0,8,-4,100),vertex(4,4,8,8,100),vertex(0,4,-4,8,100)};
        for(i=0;i<16;i++)texels[i]=(uint8_t)(i+1);
        texture.masked=RASTER_TEXTURE_CLAMP;
        for(mode=RASTER_AFFINE;mode<=RASTER_PERSPECTIVE_16;mode++) {
            raster_clear(&target,0,0);assert(raster_triangle(&target,a,mode,0,&texture,0,0)==RASTER_OK);assert(raster_triangle(&target,b,mode,0,&texture,0,0)==RASTER_OK);
            for(i=0;i<16;i++){int x=(int)(i%4)*3-3,y=(int)(i/4)*3-3;if(x<0)x=0;if(x>3)x=3;if(y<0)y=0;if(y>3)y=3;assert(target.color[i]==texels[y*4+x]);}
        }
        for(i=0;i<3;i++)a[i].u=a[i].v=4*65536;
        raster_clear(&target,0,0);assert(raster_triangle(&target,a,RASTER_PERSPECTIVE_16,0,&texture,0,0)==RASTER_OK);assert(target.color[0]==16);
        memset(texels,0,sizeof(texels));raster_clear(&target,9,0);memset(&stats,0,sizeof(stats));
        assert(raster_triangle(&target,a,RASTER_AFFINE,0,&texture,&stats,0)==RASTER_OK && stats.written==stats.covered && !stats.masked && target.color[0]==0 && target.depth[0]==100);
        texture.masked=RASTER_TEXTURE_CLAMP|RASTER_TEXTURE_MASK_ZERO;memset(texels,0,sizeof(texels));raster_clear(&target,9,0);memset(&stats,0,sizeof(stats));
        assert(raster_triangle(&target,a,RASTER_AFFINE,0,&texture,&stats,0)==RASTER_OK && stats.masked==stats.covered && stats.written==0);
        for(i=0;i<16;i++)assert(target.color[i]==9 && target.depth[i]==65535);
        texture.masked=4;assert(raster_triangle(&target,a,RASTER_AFFINE,0,&texture,0,0)==RASTER_INVALID);
        assert(color[0]==0xa5 && color[17]==0xa5 && depth[0]==0xa5a5 && depth[17]==0xa5a5);
    }
    puts("PASS raster: shared edges, texture sampling, constant-q perspective, masks, depth, clipping, range guards, 2000 reference triangles");
    return 0;
}
