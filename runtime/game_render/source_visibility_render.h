#ifndef GAME_RENDER_SOURCE_VISIBILITY_RENDER_H
#define GAME_RENDER_SOURCE_VISIBILITY_RENDER_H

#include "scene.h"
#include "source_visibility.h"

/* Experimental source PVS filtering. An ambiguous eye region uses the full
   original candidate set. Rendering preserves source face and depth order. */
int world_render_with_source_visibility(const WorldScene *scene, const ViewCamera *camera,
    unsigned width, unsigned height, uint8_t *color, uint16_t *depth,
    WorldStats *stats, const RasterHooks *hooks, const WorldClock *clock,
    const WorldTextures *textures, unsigned mode, const WorldBvh *bvh,
    const GameRenderVisibility *visibility);

#endif
