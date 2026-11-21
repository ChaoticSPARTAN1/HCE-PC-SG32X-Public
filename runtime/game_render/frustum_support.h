#ifndef GAME_RENDER_FRUSTUM_SUPPORT_H
#define GAME_RENDER_FRUSTUM_SUPPORT_H

#include "culling.h"

typedef struct {
    int32_t normal[3];
    int64_t threshold;
} RenderCullPlane;

typedef struct {
    RenderCullPlane planes[6];
} RenderFrustumSupport;

static inline uint32_t render_cull_magnitude(int32_t value)
{
    return value < 0 ? 0u - (uint32_t)value : (uint32_t)value;
}

static inline int render_frustum_support_prepare(const CullPrepared *view, const ViewCamera *camera,
                                                const CullAabb *root, RenderFrustumSupport *support)
{
    enum { WORLD_LIMIT = 1 << 28, COEFFICIENT_SHIFT = 20 };
    const int64_t q30 = INT64_C(1) << 30;
    uint32_t error = 0;
    for (unsigned axis = 0; axis < 3; ++axis) {
        int32_t origin = camera->position[axis];
        if (render_cull_magnitude(origin) > WORLD_LIMIT ||
            render_cull_magnitude(root->min[axis]) > WORLD_LIMIT ||
            render_cull_magnitude(root->max[axis]) > WORLD_LIMIT) return 0;
        uint32_t a = render_cull_magnitude(root->min[axis] - origin);
        uint32_t b = render_cull_magnitude(root->max[axis] - origin);
        error += a > b ? a : b;
    }
    for (unsigned axis = 0; axis < 3; ++axis) {
        support->planes[0].normal[axis] = view->basis[6 + axis];
        support->planes[1].normal[axis] = -view->basis[6 + axis];
    }
    support->planes[0].threshold = view->camera_dot[2] + ((int64_t)view->frustum.near_z - 1) * q30;
    support->planes[1].threshold = -view->camera_dot[2] - ((int64_t)view->frustum.far_z + 1) * q30;
    for (unsigned side = 0; side < 4; ++side) {
        unsigned row = side / 2;
        int32_t tangent = row ? view->frustum.tan_y : view->frustum.tan_x;
        int32_t scale = side & 1u ? -65536 : 65536;
        RenderCullPlane *plane = &support->planes[side + 2];
        int64_t origin = 0;
        for (unsigned axis = 0; axis < 3; ++axis) {
            int64_t coefficient = (int64_t)tangent * view->basis[6 + axis] +
                                  (int64_t)scale * view->basis[row * 3 + axis];
            plane->normal[axis] = (int32_t)(coefficient / (INT64_C(1) << COEFFICIENT_SHIFT));
            origin += (int64_t)plane->normal[axis] * camera->position[axis];
        }
        /* Each truncated coefficient contributes less than one unit times its
           maximum root-relative coordinate. The extra camera-space unit on
           both axes covers the rounding in view_transform. */
        int64_t round_margin = (int64_t)(tangent + 65536) * (q30 >> COEFFICIENT_SHIFT);
        plane->threshold = origin - error - round_margin;
    }
    return 1;
}

enum { RENDER_FRUSTUM_PLANES = 63, RENDER_FRUSTUM_OUTSIDE = 64 };

static inline unsigned render_frustum_support_mask(const RenderFrustumSupport *support, const CullAabb *box,
                                                    unsigned mask, int branch)
{
    for (unsigned i = 0; mask >> i; ++i) {
        unsigned bit = 1u << i;
        if (!(mask & bit)) continue;
        const RenderCullPlane *plane = &support->planes[i];
        const int32_t *n = plane->normal;
        int64_t high = (int64_t)n[0] * (n[0] < 0 ? box->min[0] : box->max[0]) +
                       (int64_t)n[1] * (n[1] < 0 ? box->min[1] : box->max[1]) +
                       (int64_t)n[2] * (n[2] < 0 ? box->min[2] : box->max[2]);
        if (high < plane->threshold) return RENDER_FRUSTUM_OUTSIDE;
        if (branch) {
            int64_t low = (int64_t)n[0] * (n[0] < 0 ? box->max[0] : box->min[0]) +
                          (int64_t)n[1] * (n[1] < 0 ? box->max[1] : box->min[1]) +
                          (int64_t)n[2] * (n[2] < 0 ? box->max[2] : box->min[2]);
            /* Every descendant box is contained in this one. Its maximum
               cannot fall below this minimum for the same plane. */
            if (low >= plane->threshold) mask &= ~bit;
        }
    }
    return mask;
}

static inline int render_frustum_support_outside(const RenderFrustumSupport *support, const CullAabb *box)
{
    return render_frustum_support_mask(support, box, RENDER_FRUSTUM_PLANES, 0) == RENDER_FRUSTUM_OUTSIDE;
}
#endif
