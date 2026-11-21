#ifndef GAME_RENDER_DEPTH_TILES_H
#define GAME_RENDER_DEPTH_TILES_H

#include "raster.h"

enum { RENDER_DEPTH_TILE = 8, RENDER_DEPTH_TILE_COLUMNS = 20, RENDER_DEPTH_TILE_ROWS = 14 };

typedef struct RenderDepthTiles {
    uint16_t bound[RENDER_DEPTH_TILE_ROWS][RENDER_DEPTH_TILE_COLUMNS];
} RenderDepthTiles;

static inline int render_depth_tiles_eligible(const RasterSurface *surface)
{
    if (!surface->color || !surface->depth || !surface->width || !surface->height ||
        surface->stride != surface->width || surface->width > RENDER_DEPTH_TILE_COLUMNS * RENDER_DEPTH_TILE ||
        surface->height > RENDER_DEPTH_TILE_ROWS * RENDER_DEPTH_TILE ||
        surface->capacity_pixels != (uint32_t)surface->width * surface->height) return 0;
    uintptr_t color = (uintptr_t)surface->color, depth = (uintptr_t)surface->depth;
    return color <= depth ? depth - color >= surface->capacity_pixels :
                            color - depth >= surface->capacity_pixels * sizeof *surface->depth;
}

/* Begin each view after clearing depth. The bounds remain valid while the
   same surface is in use and every depth write leaves or lowers its sample. */
static inline void render_depth_tiles_reset(RenderDepthTiles *tiles)
{
    for (unsigned y = 0; y < RENDER_DEPTH_TILE_ROWS; ++y)
        for (unsigned x = 0; x < RENDER_DEPTH_TILE_COLUMNS; ++x)
            tiles->bound[y][x] = UINT16_MAX;
}

static inline int render_depth_rect_covered(const RasterSurface *surface,
                                            int x0, int y0, int x1, int y1, unsigned threshold)
{
    if (x0 == x1) return 1;
    for (int y = y0; y < y1; ++y) {
        const uint16_t *depth = surface->depth + y * surface->stride;
        for (int x = x0; x < x1; ++x)
            if (depth[x] > threshold) return 0;
    }
    return 1;
}

/* Call with a validated, nonempty rectangle inside the surface. */
static inline int render_depth_tiles_covered(RenderDepthTiles *tiles, const RasterSurface *surface,
                                             int x0, int y0, int x1, int y1, unsigned threshold)
{
    enum { STEP = RENDER_DEPTH_TILE, MASK = STEP - 1 };
    if (!tiles || x1 - x0 < STEP * 2 || y1 - y0 < STEP * 2 ||
        x1 > RENDER_DEPTH_TILE_COLUMNS * STEP || y1 > RENDER_DEPTH_TILE_ROWS * STEP)
        return render_depth_rect_covered(surface, x0, y0, x1, y1, threshold);
    /* Try the normal scan's first samples before walking tiles. Uncovered
       rectangles often fail here, where there would be no bounds to reuse. */
    if (!render_depth_rect_covered(surface, x0, y0, x0 + STEP * 2, y0 + 1, threshold)) return 0;

    int left = (x0 + MASK) & ~MASK, right = x1 & ~MASK;
    int top = (y0 + MASK) & ~MASK, bottom = y1 & ~MASK;
    if (!render_depth_rect_covered(surface, x0, y0, x1, top, threshold) ||
        !render_depth_rect_covered(surface, x0, top, left, bottom, threshold) ||
        !render_depth_rect_covered(surface, right, top, x1, bottom, threshold) ||
        !render_depth_rect_covered(surface, x0, bottom, x1, y1, threshold)) return 0;

    for (int y = top; y < bottom; y += STEP) {
        uint16_t *bounds = tiles->bound[y / STEP];
        for (int x = left; x < right; x += STEP) {
            if (bounds[x / STEP] <= threshold) continue;
            if (!render_depth_rect_covered(surface, x, y, x + STEP, y + STEP, threshold))
                return 0;
            bounds[x / STEP] = (uint16_t)threshold;
        }
    }
    return 1;
}

#endif
