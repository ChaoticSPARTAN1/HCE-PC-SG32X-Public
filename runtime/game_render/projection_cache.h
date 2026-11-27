#ifndef GAME_RENDER_PROJECTION_CACHE_H
#define GAME_RENDER_PROJECTION_CACHE_H

#include "view.h"

#ifndef GAME_RENDER_PROJECTION_SLOTS
#define GAME_RENDER_PROJECTION_SLOTS 16u
#endif

_Static_assert(GAME_RENDER_PROJECTION_SLOTS &&
               !(GAME_RENDER_PROJECTION_SLOTS & (GAME_RENDER_PROJECTION_SLOTS - 1u)),
               "Projection cache size must be a power of two");

typedef struct {
    int32_t x, y, z;
    int16_t screen_x, screen_y;
    uint16_t depth;
    uint16_t pad;
} GameRenderProjection;

typedef struct {
    GameRenderProjection entries[GAME_RENDER_PROJECTION_SLOTS];
#ifdef GAME_RENDER_DEPTH_QUANTIZATION
    uint32_t depth_bias;
#endif
} GameRenderProjectionCache;

typedef struct {
    RasterVertex vertices[3];
} GameRenderRasterTriangle;

static inline unsigned game_render_projection_index(const ViewVertex *vertex)
{
    uint32_t x = (uint32_t)vertex->x, y = (uint32_t)vertex->y, z = (uint32_t)vertex->z;
    uint32_t key = (x ^ ((y >> 16) | (y << 16)) ^ (z << 8)) * UINT32_C(2654435761);
    return (key >> 24) & (GAME_RENDER_PROJECTION_SLOTS - 1u);
}

/* Call only for a cached triangle inside the viewport and one depth band. */
int game_render_cached_depth_covered(const RasterSurface *surface, const RasterVertex vertices[3]);

/* Fast world-to-camera transform for scene vertices without attribute copies. */
ViewStatus game_render_transform_xyz(const ViewPrepared *view, int32_t wx, int32_t wy, int32_t wz, int32_t out[3]);

/* In-place world-to-camera transform + 6-bit frustum outcode (0..63), or -1 on range error. */
int game_render_transform_and_outcode(const ViewPrepared *view, int32_t xyz[3]);

#ifdef GAME_RENDER_VERTEX_CACHE_H
/* Fused world-to-camera transform, 6-bit outcode, and guard-band projection into cache slot. */
ViewStatus game_render_xform_proj(const ViewPrepared *view, const int32_t world_xyz[3],
                                  GameRenderVertex *slot, uint32_t tag_shifted);
#endif

/* The caller clears entry.z before rendering a new prepared view. */
ViewStatus game_render_project_triangle(const ViewPrepared *view, const ViewVertex vertices[3],
    ViewProjectedTriangle *out, uint32_t capacity, uint32_t *count, GameRenderProjectionCache *cache);

/* The scene path has already validated the view and rejected common outside planes. */
unsigned game_render_outcode(const ViewPrepared *view, const ViewVertex *vertex);
ViewStatus game_render_project_classified(const ViewPrepared *view, const ViewVertex vertices[3],
    ViewProjectedTriangle *out, uint32_t capacity, uint32_t *count, GameRenderProjectionCache *cache, unsigned any);
ViewStatus game_render_project_classified_raster(const ViewPrepared *view, const ViewVertex vertices[3],
    GameRenderRasterTriangle *out, uint32_t capacity, uint32_t *count, GameRenderProjectionCache *cache, unsigned any);

#endif
