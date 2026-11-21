#ifndef GAME_RENDER_PROJECTION_CACHE_H
#define GAME_RENDER_PROJECTION_CACHE_H

#include "view.h"

#define GAME_RENDER_PROJECTION_SLOTS 256u

typedef struct {
    int32_t x, y, z;
    uint16_t screen_x, screen_y, depth;
} GameRenderProjection;

typedef struct {
    GameRenderProjection entries[GAME_RENDER_PROJECTION_SLOTS];
#ifdef GAME_RENDER_DEPTH_QUANTIZATION
    uint32_t depth_bias;
#endif
} GameRenderProjectionCache;

static inline unsigned game_render_projection_index(const ViewVertex *vertex)
{
    uint32_t x = (uint32_t)vertex->x, y = (uint32_t)vertex->y, z = (uint32_t)vertex->z;
    uint32_t key = (x ^ ((y >> 7) | (y << 25)) ^ ((z >> 13) | (z << 19))) * UINT32_C(2654435761);
    return key >> 24;
}

/* Call only for a cached triangle inside the viewport and one depth band. */
int game_render_cached_depth_covered(const RasterSurface *surface, const RasterVertex vertices[3]);

/* The caller clears entry.z before rendering a new prepared view. */
ViewStatus game_render_project_triangle(const ViewPrepared *view, const ViewVertex vertices[3],
    ViewProjectedTriangle *out, uint32_t capacity, uint32_t *count, GameRenderProjectionCache *cache);

/* The scene path has already validated the view and rejected common outside planes. */
unsigned game_render_outcode(const ViewPrepared *view, const ViewVertex *vertex);
ViewStatus game_render_project_classified(const ViewPrepared *view, const ViewVertex vertices[3],
    ViewProjectedTriangle *out, uint32_t capacity, uint32_t *count, GameRenderProjectionCache *cache, unsigned any);

#endif
