#ifndef GAME_RENDER_ORDERING_H
#define GAME_RENDER_ORDERING_H

#include "scene.h"

/* Optional owner scratch, one entry per depth sample in this view. Keep it
   separate from the color and depth ranges. Entries for uncovered samples
   are unspecified. Progress hooks must leave the render buffers alone. */
int game_render_world(const WorldScene *scene, const ViewCamera *camera,
                      unsigned width, unsigned height, uint8_t *color, uint16_t *depth,
                      const RasterHooks *hooks, const WorldTextures *textures,
                      unsigned mode, const WorldBvh *bvh, uint16_t *owners, unsigned owner_count);

#ifdef GAME_RENDER_ORDERING_INTERNAL
#include "scene-config.h"
#include "frustum_support.h"
#ifdef GAME_RENDER_DEPTH_TILES
#include "depth_tiles.h"
#endif
extern uint16_t *game_raster_owners;
extern uint16_t game_raster_face;

typedef struct {
    RenderFrustumSupport frustum;
    uint32_t stack[WORLD_BVH_DEPTH + 1];
    unsigned top, first, remaining, failed;
#ifdef GAME_RENDER_DEPTH_TILES
    RenderDepthTiles depth_tiles;
    unsigned use_depth_tiles;
#endif
} GameNearCursor;

int game_bvh_near_begin(GameNearCursor *cursor, const WorldBvh *bvh, const ViewPrepared *view);
unsigned game_bvh_near_face(GameNearCursor *cursor, const WorldBvh *bvh, const ViewPrepared *view,
                            const RasterSurface *surface, const RasterHooks *hooks);
#endif

#endif
