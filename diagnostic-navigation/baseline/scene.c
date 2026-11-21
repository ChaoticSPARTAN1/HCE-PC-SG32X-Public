#include "scene.h"
#include "bvh.h"
#include "scene-config.h"
static int32_t positions[WORLD_VERTEX_COUNT][3];
static uint8_t generations[WORLD_VERTEX_COUNT],generation;
static ViewProjectedTriangle projected[VIEW_TRIANGLE_CAPACITY];
static uint32_t word(const uint8_t *p)
{
#ifdef __sh__
    return *(const uint32_t *)p;
#else
    return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3];
#endif
}
static int32_t signed_word(const uint8_t *p)
{uint32_t v=word(p);return v<=INT32_MAX ? (int32_t)v : -1-(int32_t)(UINT32_MAX-v);}
static void progress(const RasterHooks *hooks)
{if(hooks && hooks->progress)hooks->progress(hooks->context);}
static uint32_t now(const WorldClock *clock)
{return clock && clock->now ? clock->now(clock->context) : 0;}
int world_open(const uint8_t *data,uint32_t bytes,WorldScene *scene)
{
    WorldScene s;unsigned i,j;
    if(!data || !scene || bytes<64 || ((uintptr_t)data&3) || word(data)!=0x574c4435 || word(data+4)!=1 || word(data+8)!=bytes)return 0;
    s.data=data;s.bytes=bytes;s.vertices=word(data+12);s.triangles=word(data+16);s.cameras=word(data+20);s.palette=word(data+24);
    s.vertex_offset=word(data+28);s.triangle_offset=word(data+32);s.camera_offset=word(data+36);s.palette_offset=word(data+40);
    s.near_z=signed_word(data+44);s.far_z=signed_word(data+48);s.tan_x=signed_word(data+52);
    if(s.vertices!=WORLD_VERTEX_COUNT || s.triangles!=WORLD_TRIANGLE_COUNT || s.cameras!=2 || !s.palette || s.palette>252 ||
       s.vertex_offset!=64 || s.triangle_offset!=64+s.vertices*28 || s.camera_offset!=s.triangle_offset+s.triangles*16 ||
       s.palette_offset!=s.camera_offset+s.cameras*48 || s.palette_offset+s.palette*2!=bytes)return 0;
    for(i=0;i<s.triangles;i++) {
        const uint8_t *t=data+s.triangle_offset+i*16;
        for(j=0;j<3;j++)if(word(t+j*4)>=s.vertices)return 0;
        if(word(t+12)>=s.palette)return 0;
    }
    *scene=s;return 1;
}
uint16_t world_palette(const WorldScene *s,unsigned index)
{const uint8_t *p=s->data+s->palette_offset+index*2;return (uint16_t)(p[0]*256u+p[1]);}
int world_camera(const WorldScene *s,unsigned index,ViewCamera *out)
{
    ViewCamera camera;const uint8_t *raw;unsigned i;
    if(!s || !out || index>=s->cameras)return 0;
    raw=s->data+s->camera_offset+index*48;
    for(i=0;i<3;i++)camera.position[i]=signed_word(raw+i*4);
    for(i=0;i<9;i++)camera.basis[i]=signed_word(raw+12+i*4);
    *out=camera;return 1;
}
int world_render(const WorldScene *s,const ViewCamera *snapshot,unsigned width,unsigned height,uint8_t *color,uint16_t *depth,
                 WorldStats *stats,const RasterHooks *hooks,const WorldClock *clock,const WorldTextures *textures,unsigned mode,const WorldBvh *bvh)
{
    if(!s || !color || !depth || !stats || !width || width>160 || !height || height>112 || !snapshot || mode>WORLD_BAKED ||
       (mode && !textures) || (textures && textures->faces!=s->triangles))return 1;
    ViewPrepared view;ViewCamera camera;ViewFrustum frustum={s->near_z,s->far_z,s->tan_x,0};
    ViewViewport viewport={0,0,(uint16_t)width,(uint16_t)height};unsigned i,j,k;
    RasterSurface surface={color,depth,(uint16_t)width,(uint16_t)height,(uint16_t)width,0,0,(uint16_t)width,(uint16_t)height,width*height};
    const uint8_t *raw;uint32_t started;
    camera=*snapshot;
    frustum.tan_y=(int32_t)((uint32_t)s->tan_x*height/width);
    if(view_prepare(&camera,&frustum,&viewport,&view)!=VIEW_OK)return 2;
    started=now(clock);if(raster_clear(&surface,255,hooks)!=RASTER_OK)return 2;stats->clear_ticks+=now(clock)-started;
    if(bvh) {
        WorldCullStats cull={0};started=now(clock);
        if(!world_bvh_select(bvh,&view,&cull,hooks))return 5;
        stats->cull_ticks+=now(clock)-started;stats->nodes_tested+=cull.tested;stats->nodes_rejected+=cull.rejected;stats->candidates+=cull.candidates;
        generation++;
        if(!generation){for(i=0;i<WORLD_VERTEX_COUNT;i++){generations[i]=0;if(!(i&255))progress(hooks);}generation=1;stats->generation_wraps++;}
    } else {
      started=now(clock);
      for(i=0;i<s->vertices;i++) {
        ViewVertex input={0},out;
        raw=s->data+s->vertex_offset+i*28;
        input.x=signed_word(raw);input.y=signed_word(raw+4);input.z=signed_word(raw+8);
        if(view_transform(&view,&input,&out)!=VIEW_OK)return 3;
        positions[i][0]=out.x;positions[i][1]=out.y;positions[i][2]=out.z;
        if(!(i&7))progress(hooks);
      }
      stats->transformed+=s->vertices;stats->transform_ticks+=now(clock)-started;
    }
    for(i=0;i<s->triangles;i++) {
        ViewVertex vertices[3];uint32_t count;ViewStatus status;RasterTexture texture;uint8_t flat;int chart=0;
        stats->source_triangles++;
        if(bvh && !world_bvh_selected(i)){stats->empty++;stats->culled++;if(!(i&31))progress(hooks);continue;}
        raw=s->data+s->triangle_offset+i*16;
        flat=(uint8_t)word(raw+12);
        if(textures){chart=world_texture_face(textures,i,mode,&texture,&flat);if(chart<0)return 4;}
        started=now(clock);
        for(j=0;j<3;j++) {
            unsigned index=word(raw+j*4);const uint8_t *v=s->data+s->vertex_offset+index*28;
            if(bvh) {
                if(generations[index]!=generation) {
                    ViewVertex input={0},out;input.x=signed_word(v);input.y=signed_word(v+4);input.z=signed_word(v+8);
                    if(view_transform(&view,&input,&out)!=VIEW_OK)return 3;
                    positions[index][0]=out.x;positions[index][1]=out.y;positions[index][2]=out.z;generations[index]=generation;stats->transformed++;
                } else stats->cache_hits++;
            }
            vertices[j].x=positions[index][0];vertices[j].y=positions[index][1];vertices[j].z=positions[index][2];
            for(k=0;k<4;k++)vertices[j].attributes[k]=signed_word(v+12+k*4);
            if(chart){vertices[j].attributes[0]=j==1 ? (int32_t)texture.width*65536 : 0;vertices[j].attributes[1]=j==2 ? (int32_t)texture.height*65536 : 0;}
        }
        if(bvh)stats->transform_ticks+=now(clock)-started;
        started=now(clock);status=view_project_triangle(&view,vertices,projected,VIEW_TRIANGLE_CAPACITY,&count);stats->clip_ticks+=now(clock)-started;
        if(status==VIEW_EMPTY){stats->empty++;progress(hooks);continue;}
        if(status!=VIEW_OK)return 0x100u+status;
        stats->projected+=count;
        if(chart)stats->textured++;else if(mode)stats->fallback++;
        started=now(clock);
        for(j=0;j<count;j++) {
            RasterVertex triangle[3];RasterStatus result;
            for(k=0;k<3;k++){triangle[k]=projected[j].vertices[k].raster;if(!chart)triangle[k].u=triangle[k].v=0;}
            result=raster_triangle(&surface,triangle,chart?RASTER_PERSPECTIVE_16:RASTER_FLAT,flat,chart?&texture:0,&stats->raster,hooks);
            if(result==RASTER_DEGENERATE)stats->degenerate++;
            else if(result!=RASTER_OK)return 0x200u+result;
        }
        stats->raster_ticks+=now(clock)-started;
        progress(hooks);
    }
    for(i=0;i<width*height;i++){if(depth[i]!=65535)stats->unique++;if(!(i&255))progress(hooks);}
    return 0;
}
