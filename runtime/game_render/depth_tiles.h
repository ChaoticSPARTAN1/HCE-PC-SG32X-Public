#ifndef GAME_RENDER_DEPTH_TILES_H
#define GAME_RENDER_DEPTH_TILES_H

#include "raster.h"

enum { RENDER_DEPTH_TILE = 8, RENDER_DEPTH_TILE_COLUMNS = 20, RENDER_DEPTH_TILE_ROWS = 14 };

typedef struct RenderDepthTiles {
    uint16_t bound[RENDER_DEPTH_TILE_ROWS][RENDER_DEPTH_TILE_COLUMNS];
    uint8_t any_covered;
    uint8_t covered_tiles;
    uint8_t leaves_drawn;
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
    tiles->any_covered = 0;
    tiles->covered_tiles = 0;
    tiles->leaves_drawn = 0;
}

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
static __attribute__((noinline, optimize("O2"), unused)) int render_depth_rect_covered(const RasterSurface *surface,
#elif defined(__GNUC__)
static __attribute__((noinline, unused)) int render_depth_rect_covered(const RasterSurface *surface,
#else
static inline int render_depth_rect_covered(const RasterSurface *surface,
#endif
                                            int x0, int y0, int x1, int y1, unsigned threshold)
{
    if (x0 >= x1 || y0 >= y1) return 1;
    int stride = surface->stride;
    const uint16_t *row = surface->depth + y0 * stride + x0;
    int w = x1 - x0;
    int h = y1 - y0;
    int pairs = (int)((unsigned)w >> 1);
    int odd = w & 1;
    do {
        const uint16_t *p = row;
        for (int n = pairs; n > 0; --n, p += 2) {
            if (p[0] > threshold || p[1] > threshold) return 0;
        }
        if (odd && *p > threshold) return 0;
        row += stride;
    } while (--h > 0);
    return 1;
}

/* Call with a validated, nonempty rectangle inside the surface. */
#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
static __attribute__((noinline, optimize("O2"), unused)) int render_depth_tiles_covered(RenderDepthTiles *tiles, const RasterSurface *surface,
#else
static inline int render_depth_tiles_covered(RenderDepthTiles *tiles, const RasterSurface *surface,
#endif
                                             int x0, int y0, int x1, int y1, unsigned threshold)
{
    int fine = (surface->width <= 80u && surface->height <= 56u);
    int step = 8, max_x = RENDER_DEPTH_TILE_COLUMNS * 8, max_y = RENDER_DEPTH_TILE_ROWS * 8;
    if (fine) {
        step = 4;
        max_x = RENDER_DEPTH_TILE_COLUMNS * 4;
        max_y = RENDER_DEPTH_TILE_ROWS * 4;
    }
    int mask = step - 1;
    int step2 = step + step;
    /* Four corners cover every pixel of any <= 2x2 box; check them first. */
    const uint16_t *d = surface->depth;
    int stride = surface->stride;
    const uint16_t *row_top = d + y0 * stride;
    const uint16_t *row_bot = d + (y1 - 1) * stride;
    if (row_top[x0] > threshold || row_top[x1 - 1] > threshold ||
        row_bot[x0] > threshold || row_bot[x1 - 1] > threshold) return 0;
    if (x1 - x0 <= 2 && y1 - y0 <= 2) return 1;
    if (d[((y0 + y1) >> 1) * stride + ((x0 + x1) >> 1)] > threshold) return 0;

    if (!tiles || x1 - x0 < step2 || y1 - y0 < step2 || x1 > max_x || y1 > max_y)
        return render_depth_rect_covered(surface, x0, y0, x1, y1, threshold);
    /* Try the normal scan's first samples before walking tiles. Uncovered
       rectangles often fail here, where there would be no bounds to reuse. */
    if (!render_depth_rect_covered(surface, x0, y0, x0 + step2, y0 + 1, threshold)) return 0;

    int left = (x0 + mask) & ~mask, right = x1 & ~mask;
    int top = (y0 + mask) & ~mask, bottom = y1 & ~mask;
    if (!render_depth_rect_covered(surface, x0, y0, x1, top, threshold) ||
        !render_depth_rect_covered(surface, x0, top, left, bottom, threshold) ||
        !render_depth_rect_covered(surface, right, top, x1, bottom, threshold) ||
        !render_depth_rect_covered(surface, x0, bottom, x1, y1, threshold)) return 0;

    int tx0 = (int)((unsigned)left >> 2);
    int ty = (int)((unsigned)top >> 2);
    if (!fine) {
        tx0 >>= 1;
        ty >>= 1;
    }
    for (int y = top; y < bottom; y += step, ++ty) {
        uint16_t *bounds = tiles->bound[ty];
        for (int x = left, tx = tx0; x < right; x += step, ++tx) {
            if (bounds[tx] <= threshold) continue;
            if (!render_depth_rect_covered(surface, x, y, x + step, y + step, threshold))
                return 0;
            if (bounds[tx] == UINT16_MAX && threshold < UINT16_MAX && tiles->covered_tiles < 255u)
                ++tiles->covered_tiles;
            bounds[tx] = (uint16_t)threshold;
            if (threshold < UINT16_MAX) tiles->any_covered = 1;
        }
    }
    return 1;
}

#endif
