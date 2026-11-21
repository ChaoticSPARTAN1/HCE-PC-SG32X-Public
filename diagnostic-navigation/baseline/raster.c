#include "raster.h"

typedef struct { int64_t start,dx,dy; } Gradient;
typedef struct {uint32_t rejected,masked,written;} SpanStats;
static void progress(const RasterHooks *hooks)
{ if(hooks && hooks->progress) hooks->progress(hooks->context); }
static int32_t floor16(int32_t n) { return n>=0 ? n/16 : -((15-n)/16); }
static int32_t ceil16(int32_t n) { return n>=0 ? (n+15)/16 : -((-n)/16); }
static int32_t edge(const RasterVertex *a,const RasterVertex *b,int32_t x,int32_t y)
{ return (b->x-a->x)*(y-a->y)-(b->y-a->y)*(x-a->x); }
static int top_left(const RasterVertex *a,const RasterVertex *b)
{ int32_t dy=b->y-a->y,dx=b->x-a->x;return dy<0 || (dy==0 && dx>0); }
static int power_two(unsigned n) { return n && n<=256 && !(n&(n-1)); }
static uint16_t sample_depth(int32_t z)
{return z<0 ? 0 : (z>16776704 ? 65534 : (uint16_t)((uint32_t)z>>8));}

static void flat_span(RasterSurface *s,unsigned offset,unsigned count,int32_t z,int32_t dz,uint8_t color,SpanStats *stats)
{
    uint8_t *out=s->color+offset;uint16_t *depth=s->depth+offset;
    uint32_t written=0,rejected=0;
    if(!dz) {
        uint16_t sample=sample_depth(z);
        while(count--) {if(sample<*depth){*out=color;*depth=sample;written++;}else rejected++;out++;depth++;}
    } else {
        while(count--) {uint16_t sample=sample_depth(z);if(sample<*depth){*out=color;*depth=sample;written++;}else rejected++;out++;depth++;z+=dz;}
    }
    stats->written+=written;stats->rejected+=rejected;
}
static void texture_span(RasterSurface *s,unsigned offset,unsigned count,int32_t u,int32_t v,int32_t du,int32_t dv,
                         int32_t z,int32_t dz,const RasterTexture *texture,SpanStats *stats)
{
    uint8_t *out=s->color+offset;uint16_t *depth=s->depth+offset;
    const uint8_t *texels=texture->pixels;unsigned width=texture->width,umask=width-1,vmask=texture->height-1;
    uint32_t written=0,rejected=0,masked=0;
    while(count--) {
        uint16_t sample=sample_depth(z);
        if(sample<*depth) {
            uint8_t color=texels[(((uint32_t)v>>16)&vmask)*width+(((uint32_t)u>>16)&umask)];
            if((texture->masked&RASTER_TEXTURE_MASK_ZERO) && !color)masked++;
            else {*out=color;*depth=sample;written++;}
        } else rejected++;
        out++;depth++;u+=du;v+=dv;z+=dz;
    }
    stats->written+=written;stats->rejected+=rejected;stats->masked+=masked;
}
static void clamp_span(RasterSurface *s,unsigned offset,unsigned count,int32_t u,int32_t v,int32_t du,int32_t dv,
                       int32_t z,int32_t dz,const RasterTexture *texture,SpanStats *stats)
{
    uint8_t *out=s->color+offset;uint16_t *depth=s->depth+offset;
    unsigned width=texture->width,height=texture->height;uint32_t written=0,rejected=0,masked=0;
    while(count--) {
        uint16_t sample=sample_depth(z);
        if(sample<*depth) {
            int32_t x=u/65536,y=v/65536;uint8_t color;
            if(x<0)x=0;else if((uint32_t)x>=width)x=(int32_t)width-1;
            if(y<0)y=0;else if((uint32_t)y>=height)y=(int32_t)height-1;
            color=texture->pixels[(unsigned)y*width+(unsigned)x];
            if((texture->masked&RASTER_TEXTURE_MASK_ZERO) && !color)masked++;
            else {*out=color;*depth=sample;written++;}
        } else rejected++;
        out++;depth++;u+=du;v+=dv;z+=dz;
    }
    stats->written+=written;stats->rejected+=rejected;stats->masked+=masked;
}
static void sampled_span(RasterSurface *s,unsigned offset,unsigned count,int32_t u,int32_t v,int32_t du,int32_t dv,
                         int32_t z,int32_t dz,const RasterTexture *texture,SpanStats *stats)
{
    if(texture->masked&RASTER_TEXTURE_CLAMP)clamp_span(s,offset,count,u,v,du,dv,z,dz,texture,stats);
    else texture_span(s,offset,count,u,v,du,dv,z,dz,texture,stats);
}

RasterStatus raster_surface_valid(const RasterSurface *s)
{
    if(!s || !s->color || !s->depth || !s->width || !s->height || s->width>320 || s->height>224 ||
       s->stride<s->width || s->stride>320 || s->clip_x0>s->clip_x1 || s->clip_y0>s->clip_y1 ||
       s->clip_x1>s->width || s->clip_y1>s->height ||
       (uint32_t)(s->height-1)*s->stride+s->width>s->capacity_pixels) return RASTER_INVALID;
    return RASTER_OK;
}

RasterStatus raster_clear(RasterSurface *s,uint8_t color,const RasterHooks *hooks)
{
    unsigned y,x;
    if(raster_surface_valid(s)!=RASTER_OK) return RASTER_INVALID;
    for(y=s->clip_y0;y<s->clip_y1;y++) {
        unsigned row=y*s->stride;
        for(x=s->clip_x0;x<s->clip_x1;x++) {s->color[row+x]=color;s->depth[row+x]=65535;}
        progress(hooks);
    }
    return RASTER_OK;
}

static int gradient(Gradient *g,const RasterVertex *a,const RasterVertex *b,const RasterVertex *c,
                    int32_t av,int32_t bv,int32_t cv,int32_t area,
                    int x0,int y0,int x1,int y1)
{
    int64_t dx=16*((int64_t)(bv-av)*(c->y-a->y)-(int64_t)(cv-av)*(b->y-a->y))/area;
    int64_t dy=16*((int64_t)(b->x-a->x)*(cv-av)-(int64_t)(c->x-a->x)*(bv-av))/area;
    int64_t start=av+(dx*(x0*16+8-a->x)+dy*(y0*16+8-a->y))/16;
    int64_t corners[4];unsigned i;
    int narrow=dx>=INT32_MIN && dx<=INT32_MAX && dy>=INT32_MIN && dy<=INT32_MAX;
    corners[0]=start;corners[1]=start+dx*(x1-x0);corners[2]=start+dy*(y1-y0);
    corners[3]=corners[1]+dy*(y1-y0);
    for(i=0;i<4;i++)if(corners[i]<INT32_MIN || corners[i]>INT32_MAX)narrow=0;
    g->start=start;g->dx=dx;g->dy=dy;return narrow;
}
static int fits32(int64_t n) {return n>=INT32_MIN && n<=INT32_MAX;}
static int wide_valid(const Gradient g[4],unsigned attributes,unsigned mode,const int32_t edges[3],const int32_t dx[3],
                      const int32_t dy[3],int width,int height,const RasterHooks *hooks)
{
    int y;unsigned i;int32_t row[3]={edges[0],edges[1],edges[2]};
    for(y=0;y<height;y++) {
        int left=0,right=width;int32_t le[3]={row[0],row[1],row[2]},re[3];int64_t value[4]={0,0,0,0};
        while(left<right && (le[0]|le[1]|le[2])<0){for(i=0;i<3;i++)le[i]+=dx[i];left++;}
        for(i=0;i<3;i++)re[i]=row[i]+dx[i]*(right-1);
        while(right>left && (re[0]|re[1]|re[2])<0){for(i=0;i<3;i++)re[i]-=dx[i];right--;}
        if(left<right) {
            unsigned count=(unsigned)(right-left),used;
            for(i=0;i<4;i++)if(i<attributes || i==3) {
                int64_t step=count>1 ? g[i].dx : 0;
                value[i]=g[i].start+g[i].dy*y+g[i].dx*left;
                if(!fits32(value[i]) || !fits32(step) || !fits32(value[i]+step*count))return 0;
            }
            if(mode==RASTER_PERSPECTIVE_16)for(used=0;used<count;used+=16) {
                unsigned length=count-used<16 ? count-used : 16;int64_t q0=value[2]+g[2].dx*used,q1=value[2]+g[2].dx*(used+length-1);
                if(q0<=0 || q1<=0)return 0;
                for(i=0;i<2;i++) {
                    int64_t a=(value[i]+g[i].dx*used)*65536/q0,b=(value[i]+g[i].dx*(used+length-1))*65536/q1;
                    if(!fits32(a) || !fits32(b) || !fits32(b-a))return 0;
                }
            }
        }
        for(i=0;i<3;i++)row[i]+=dy[i];
        progress(hooks);
    }
    return 1;
}

RasterStatus raster_triangle(RasterSurface *s,const RasterVertex input[3],unsigned mode,
                            uint8_t flat_color,const RasterTexture *texture,RasterStats *stats,
                            const RasterHooks *hooks)
{
    RasterVertex v[3],swap;
    int32_t area,e[3],ex[3],ey[3];
    int32_t attrs[3][3];Gradient g[4];
    int x0,x1,y0,y1,y,wide=0;unsigned i,a;
    uint32_t covered=0,rejected=0,masked=0,written=0;
    if(stats) stats->submitted++;
    if(raster_surface_valid(s)!=RASTER_OK || !input || mode>RASTER_PERSPECTIVE_16 ||
       (mode!=RASTER_FLAT && (!texture || !texture->pixels || !power_two(texture->width) || !power_two(texture->height) ||
                             (uint32_t)texture->width*texture->height>texture->capacity_pixels || (texture->masked&~3u)))) {
        if(stats) stats->rejected++;
        return RASTER_INVALID;
    }
    for(i=0;i<3;i++) {
        v[i]=input[i];
        if(v[i].x < -8192 || v[i].x>8192 || v[i].y < -8192 || v[i].y>8192 ||
           v[i].u < -16777216 || v[i].u>16777216 || v[i].v < -16777216 || v[i].v>16777216 ||
           v[i].depth==65535 || (mode==RASTER_PERSPECTIVE_16 && (v[i].q<1024 || v[i].q>1048576))) {
            if(stats)stats->rejected++;
            return RASTER_RANGE;
        }
    }
    progress(hooks);
    area=edge(&v[0],&v[1],v[2].x,v[2].y);
    if(!area) {if(stats) stats->degenerate++;return RASTER_DEGENERATE;}
    if(area<0) {swap=v[1];v[1]=v[2];v[2]=swap;area=-area;}
    x0=x1=v[0].x;y0=y1=v[0].y;
    for(i=1;i<3;i++) {if(v[i].x<x0)x0=v[i].x;if(v[i].x>x1)x1=v[i].x;if(v[i].y<y0)y0=v[i].y;if(v[i].y>y1)y1=v[i].y;}
    x0=floor16(x0);x1=ceil16(x1);y0=floor16(y0);y1=ceil16(y1);
    if(x0<s->clip_x0)x0=s->clip_x0;
    if(y0<s->clip_y0)y0=s->clip_y0;
    if(x1>s->clip_x1)x1=s->clip_x1;
    if(y1>s->clip_y1)y1=s->clip_y1;
    if(x0>=x1 || y0>=y1) return RASTER_OK;
    for(i=0;i<3;i++) {
        const RasterVertex *b=&v[(i+1)%3];
        e[i]=edge(&v[i],b,x0*16+8,y0*16+8)-(top_left(&v[i],b)?0:1);
        ex[i]=-(b->y-v[i].y)*16;ey[i]=(b->x-v[i].x)*16;
        attrs[0][i]=mode==RASTER_PERSPECTIVE_16 ? (int32_t)((int64_t)v[i].u*v[i].q/65536) : v[i].u;
        attrs[1][i]=mode==RASTER_PERSPECTIVE_16 ? (int32_t)((int64_t)v[i].v*v[i].q/65536) : v[i].v;
        attrs[2][i]=v[i].q;
    }
    a=mode==RASTER_FLAT ? 0 : (mode==RASTER_AFFINE ? 2 : 3);
    for(i=0;i<a;i++) {
        if(!gradient(&g[i],&v[0],&v[1],&v[2],attrs[i][0],attrs[i][1],attrs[i][2],area,x0,y0,x1,y1))wide=1;
        progress(hooks);
    }
    if(!gradient(&g[3],&v[0],&v[1],&v[2],(int32_t)v[0].depth*256,(int32_t)v[1].depth*256,
                 (int32_t)v[2].depth*256,area,x0,y0,x1,y1))wide=1;
    if(wide && !wide_valid(g,a,mode,e,ex,ey,x1-x0,y1-y0,hooks)){if(stats)stats->rejected++;return RASTER_RANGE;}
    progress(hooks);
    for(y=y0;y<y1;y++) {
        int left=x0,right=x1;int32_t le[3]={e[0],e[1],e[2]},re[3];
        int32_t value[4]={0,0,0,0},step[4]={0,0,0,0};unsigned offset,count;SpanStats span={0,0,0};
        while(left<right && (le[0]|le[1]|le[2])<0) {for(i=0;i<3;i++)le[i]+=ex[i];left++;}
        for(i=0;i<3;i++)re[i]=e[i]+ex[i]*(right-x0-1);
        while(right>left && (re[0]|re[1]|re[2])<0) {for(i=0;i<3;i++)re[i]-=ex[i];right--;}
        count=(unsigned)(right-left);offset=(unsigned)y*s->stride+(unsigned)left;covered+=count;
        if(count)for(i=0;i<4;i++)if(i<a || i==3){value[i]=(int32_t)(g[i].start+g[i].dx*(left-x0));step[i]=count>1 ? (int32_t)g[i].dx : 0;}
        if(mode==RASTER_FLAT)flat_span(s,offset,count,value[3],step[3],flat_color,&span);
        else if(mode==RASTER_AFFINE)sampled_span(s,offset,count,value[0],value[1],step[0],step[1],value[3],step[3],texture,&span);
        else {
            while(count) {
                unsigned length;int32_t q_end,pu,pv,eu,ev,du,dv;
                if(sample_depth(value[3])>=s->depth[offset]) {
                    span.rejected++;offset++;count--;
                    for(i=0;i<3;i++)value[i]+=step[i];
                    value[3]+=step[3];continue;
                }
                length=count<16 ? count : 16;
                q_end=(int32_t)((int64_t)value[2]+(int64_t)step[2]*(length-1));
                if(value[2]<=0 || q_end<=0) {if(stats)stats->rejected++;return RASTER_RANGE;}
                pu=(int32_t)((int64_t)value[0]*65536/value[2]);
                pv=(int32_t)((int64_t)value[1]*65536/value[2]);
                eu=(int32_t)(((int64_t)value[0]+(int64_t)step[0]*(length-1))*65536/q_end);
                ev=(int32_t)(((int64_t)value[1]+(int64_t)step[1]*(length-1))*65536/q_end);
                du=length>1 ? (eu-pu)/(int32_t)(length-1) : 0;
                dv=length>1 ? (ev-pv)/(int32_t)(length-1) : 0;
                sampled_span(s,offset,length,pu,pv,du,dv,value[3],step[3],texture,&span);
                offset+=length;count-=length;
                for(i=0;i<3;i++)value[i]=(int32_t)((int64_t)value[i]+(int64_t)step[i]*length);
                value[3]=(int32_t)((int64_t)value[3]+(int64_t)step[3]*length);
                progress(hooks);
            }
        }
        rejected+=span.rejected;masked+=span.masked;written+=span.written;
        for(i=0;i<3;i++)e[i]+=ey[i];
        for(i=0;i<a;i++)g[i].start+=g[i].dy;
        g[3].start+=g[3].dy;progress(hooks);
    }
    if(stats) {stats->drawn++;stats->tested+=(uint32_t)(x1-x0)*(uint32_t)(y1-y0);stats->covered+=covered;
              stats->depth_rejected+=rejected;stats->masked+=masked;stats->written+=written;}
    return RASTER_OK;
}
