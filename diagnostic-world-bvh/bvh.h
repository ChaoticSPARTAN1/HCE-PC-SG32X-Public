#ifndef WORLD_BVH_H
#define WORLD_BVH_H
#include "scene.h"
struct WorldBvh {const uint8_t *data;uint32_t bytes,nodes,faces,index_offset,depth;};
typedef struct {uint32_t tested,rejected,candidates;} WorldCullStats;
int world_bvh_open(const uint8_t *data,uint32_t bytes,const WorldScene *scene,WorldBvh *out,const RasterHooks *hooks);
int world_bvh_select(const WorldBvh *bvh,const ViewPrepared *view,WorldCullStats *stats,const RasterHooks *hooks);
int world_bvh_selected(unsigned face);
#endif
