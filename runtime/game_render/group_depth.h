#ifndef GAME_RENDER_GROUP_DEPTH_H
#define GAME_RENDER_GROUP_DEPTH_H

#include "culling.h"
#include "divide.h"
#ifdef GAME_RENDER_DEPTH_TILES
#include "depth_tiles.h"
#endif

struct RenderDepthTiles;

#define GAME_RENDER_GROUP_LIMIT (INT32_C(1) << 28)
/* Six clipped planes use Q32 fractions and Q24 intermediate vertices.
   Expand their transformed bounds for interpolation, plane snapping and
   Q16 rounding at the supported maximum frustum tangent of sixteen. */
#define GAME_RENDER_CLIP_MARGIN 128

static inline int32_t game_group_projection(int32_t coordinate, int32_t depth, uint32_t focal)
{
    int64_t ratio = divide_positive((int64_t)coordinate * 1048576, depth);
    int64_t scaled = ratio * focal;
    int64_t half = INT64_C(1) << 35;
    return (int32_t)(scaled < 0 ? -((-scaled + half) >> 36) : (scaled + half) >> 36);
}

static inline int32_t game_group_support(const ViewCamera *camera, const CullAabb *box,
                                         unsigned row, int maximum)
{
    const int32_t *normal = camera->basis + row * 3;
    int64_t dot = 0;
    for (unsigned axis = 0; axis < 3; ++axis) {
        int32_t point = ((normal[axis] < 0) != maximum) ? box->max[axis] : box->min[axis];
        dot += (int64_t)normal[axis] * (point - camera->position[axis]);
    }
    int64_t half = INT64_C(1) << 29;
    return (int32_t)(dot < 0 ? -((-dot + half) >> 30) : (dot + half) >> 30);
}

static inline int game_group_depth_hidden_with_ties(const ViewPrepared *view, const RasterSurface *surface,
                                                    const CullAabb *box, int preserve_ties,
                                                    struct RenderDepthTiles *tiles)
{
    int32_t z0 = game_group_support(&view->camera, box, 2, 0) - GAME_RENDER_CLIP_MARGIN;
    if (z0 < view->frustum.near_z) return 0;
    int32_t z1 = game_group_support(&view->camera, box, 2, 1) + GAME_RENDER_CLIP_MARGIN;
    if (z1 > view->frustum.far_z || z1 > (int64_t)z0 * 512) return 0;
    /* Bound the visible portion of a box that crosses a side plane. */
    int64_t tx = (int64_t)z0 * view->frustum.tan_x >> 16;
    int32_t x0 = game_group_support(&view->camera, box, 0, 0) - GAME_RENDER_CLIP_MARGIN;
    int32_t x1 = game_group_support(&view->camera, box, 0, 1) + GAME_RENDER_CLIP_MARGIN;
    int64_t ty = (int64_t)z0 * view->frustum.tan_y >> 16;
    int32_t y0 = game_group_support(&view->camera, box, 1, 0) - GAME_RENDER_CLIP_MARGIN;
    int32_t y1 = game_group_support(&view->camera, box, 1, 1) + GAME_RENDER_CLIP_MARGIN;
    int64_t outer_x = (int64_t)z1 * view->frustum.tan_x >> 16;
    int64_t outer_y = (int64_t)z1 * view->frustum.tan_y >> 16;
    if (x0 > outer_x || x1 < -outer_x || y0 > outer_y || y1 < -outer_y) return 0;
    int left = x0 < -tx ? 0 : (surface->width * 8 + game_group_projection(x0, x0 < 0 ? z0 : z1, view->focal_x_q16)) >> 4;
    int right = x1 > tx ? surface->width : (surface->width * 8 + game_group_projection(x1, x1 > 0 ? z0 : z1, view->focal_x_q16) + 15) >> 4;
    int top = y1 > ty ? 0 : (surface->height * 8 - game_group_projection(y1, y1 > 0 ? z0 : z1, view->focal_y_q16)) >> 4;
    int bottom = y0 < -ty ? surface->height : (surface->height * 8 - game_group_projection(y0, y0 < 0 ? z0 : z1, view->focal_y_q16) + 15) >> 4;
    if (left < 0 || top < 0 || right > surface->width || bottom > surface->height) return 0;
    if (left >= right || top >= bottom) return 1;

    /* 1-near/z bounds the exact depth ratio from below. Round toward the eye
       and reserve one unit for projection and two for raster gradient error
       over the supported 160 by 112 viewport. Source order preserves ties. */
    unsigned complement = (unsigned)divide_positive((int64_t)view->frustum.near_z * 65534 + z0 - 1, z0);
    unsigned threshold = complement + 3u >= 65534u ? 0u : 65534u - complement - 3u;
    if (preserve_ties) {
        if (!threshold) return 0;
        --threshold;
    }
#ifdef GAME_RENDER_DEPTH_TILES
    if (tiles) return render_depth_tiles_covered(tiles, surface, left, top, right, bottom, threshold);
#else
    (void)tiles;
#endif
    for (int y = top; y < bottom; ++y) {
        const uint16_t *depth = surface->depth + y * surface->stride;
        for (int x = left; x < right; ++x)
            if (depth[x] > threshold) return 0;
    }
    return 1;
}

static inline int game_group_depth_hidden(const ViewPrepared *view, const RasterSurface *surface,
                                          const CullAabb *box)
{
    return game_group_depth_hidden_with_ties(view, surface, box, 0, 0);
}

#endif
