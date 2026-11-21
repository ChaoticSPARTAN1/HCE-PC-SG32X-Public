#ifndef WORLD_SCENE_H
#define WORLD_SCENE_H
#include "view.h"
#include "textures.h"
typedef struct {const uint8_t *data;uint32_t bytes,vertices,triangles,cameras,palette,vertex_offset,triangle_offset,camera_offset,palette_offset;int32_t near_z,far_z,tan_x;} WorldScene;
typedef struct WorldBvh WorldBvh;
typedef struct {uint32_t source_triangles,empty,projected,degenerate,unique;
                uint32_t clear_ticks,transform_ticks,clip_ticks,raster_ticks,transformed,textured,fallback;
                uint32_t cull_ticks,nodes_tested,nodes_rejected,candidates,culled,cache_hits,generation_wraps;RasterStats raster;} WorldStats;
typedef struct {uint32_t (*now)(void *);void *context;} WorldClock;
int world_open(const uint8_t *data,uint32_t bytes,WorldScene *scene);
uint16_t world_palette(const WorldScene *scene,unsigned index);
int world_camera(const WorldScene *scene,unsigned index,ViewCamera *out);
int world_render(const WorldScene *scene,const ViewCamera *snapshot,unsigned width,unsigned height,
                 uint8_t *color,uint16_t *depth,WorldStats *stats,const RasterHooks *hooks,const WorldClock *clock,
                 const WorldTextures *textures,unsigned mode,const WorldBvh *bvh);
#endif
