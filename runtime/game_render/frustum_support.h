#ifndef GAME_RENDER_FRUSTUM_SUPPORT_H
#define GAME_RENDER_FRUSTUM_SUPPORT_H

#include "culling.h"

typedef struct {
    int32_t normal[3];
    int64_t threshold;
    int32_t fast_normal[3];
    int32_t fast_out_thresh;
    int32_t fast_in_thresh;
} RenderCullPlane;

typedef struct {
    RenderCullPlane planes[6];
} RenderFrustumSupport;

static inline uint32_t render_cull_magnitude(int32_t value)
{
    return value < 0 ? 0u - (uint32_t)value : (uint32_t)value;
}

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
#define RENDER_FRUSTUM_COLD static __attribute__((noinline, optimize("Os"), unused))
#else
#define RENDER_FRUSTUM_COLD static inline
#endif

RENDER_FRUSTUM_COLD void render_frustum_prepare_fast_plane(RenderCullPlane *plane)
{
    /* Fast 32-bit dot product: floor(normal / 2^14) dotted with floor(box / 2^16).
       For |box| <= WORLD_LIMIT (2^28), |box >> 16| <= 4096 and |normal >> 14| <= 131072,
       so |sum(fast_normal[a] * (coord >> 16))| <= 3 * 2^29 < INT32_MAX. */
    const int64_t q30 = INT64_C(1) << 30;
    int64_t max_err = 0;
    int64_t min_err = 0;
    for (unsigned axis = 0; axis < 3; ++axis) {
        int32_t n = plane->normal[axis];
        int32_t n_s = n >= 0 ? (int32_t)((uint32_t)n >> 14) :
                               -(int32_t)(((uint32_t)(-(int64_t)n) + 16383u) >> 14);
        int64_t n_lo = (int64_t)n - (int64_t)n_s * 16384;
        plane->fast_normal[axis] = n_s;
        if (n_s > 0) max_err += (int64_t)n_s * 65535 * 16384;
        else if (n_s < 0) min_err += (int64_t)n_s * 65535 * 16384;
        max_err += n_lo * (INT64_C(4096) * 65536 + 65535);
        min_err -= n_lo * (INT64_C(4096) * 65536);
    }
    int64_t t_out = plane->threshold - max_err;
    int64_t t_in = plane->threshold - min_err;
    int64_t q_out = t_out >= 0 ? (t_out >> 30) : -(((-t_out) + (q30 - 1)) >> 30);
    int64_t q_in = t_in >= 0 ? ((t_in + (q30 - 1)) >> 30) : -((-t_in) >> 30);
    plane->fast_out_thresh = q_out < INT32_MIN ? INT32_MIN : (q_out > INT32_MAX ? INT32_MAX : (int32_t)q_out);
    plane->fast_in_thresh = q_in < INT32_MIN ? INT32_MIN : (q_in > INT32_MAX ? INT32_MAX : (int32_t)q_in);
}

RENDER_FRUSTUM_COLD int render_frustum_support_prepare_rect(const CullPrepared *view, const ViewCamera *camera,
                                                            const CullAabb *root, unsigned width, unsigned height,
                                                            unsigned clip_x0, unsigned clip_x1,
                                                            unsigned clip_y0, unsigned clip_y1,
                                                            RenderFrustumSupport *support)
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
        unsigned row = side >> 1;
        int32_t tangent = row ? view->frustum.tan_y : view->frustum.tan_x;
        unsigned dim = row ? height : width;
        unsigned c0 = row ? clip_y0 : clip_x0;
        unsigned c1 = row ? clip_y1 : clip_x1;
        if (dim > 1u && c0 < c1 && c1 <= dim) {
            /* Expand active clip edge by 1 pixel conservatively. */
            int lo_side = (side == 0u || side == 3u);
            if (lo_side ? (c0 > 1u) : (c1 + 1u < dim)) {
                int32_t num = lo_side ? (int32_t)dim - 2 * (int32_t)(c0 - 1u)
                                      : 2 * (int32_t)(c1 + 1u) - (int32_t)dim;
                int32_t prod = tangent * num;
                tangent = num >= 0 ? (prod + (int32_t)dim - 1) / (int32_t)dim
                                   : prod / (int32_t)dim;
            }
        }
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
        int64_t abs_tan = tangent < 0 ? -(int64_t)tangent : (int64_t)tangent;
        int64_t round_margin = (abs_tan + 65536) * (q30 >> COEFFICIENT_SHIFT);
        plane->threshold = origin - error - round_margin;
    }
    for (unsigned i = 0; i < 6; ++i) render_frustum_prepare_fast_plane(&support->planes[i]);
    return 1;
}

static inline int render_frustum_support_prepare_band(const CullPrepared *view, const ViewCamera *camera,
                                                      const CullAabb *root, unsigned height,
                                                      unsigned clip_y0, unsigned clip_y1,
                                                      RenderFrustumSupport *support)
{
    return render_frustum_support_prepare_rect(view, camera, root, 1u, height, 0u, 1u, clip_y0, clip_y1, support);
}

static inline int render_frustum_support_prepare(const CullPrepared *view, const ViewCamera *camera,
                                                const CullAabb *root, RenderFrustumSupport *support)
{
    return render_frustum_support_prepare_band(view, camera, root, 1u, 0u, 1u, support);
}

enum { RENDER_FRUSTUM_PLANES = 63, RENDER_FRUSTUM_OUTSIDE = 64 };

static inline int32_t render_frustum_shr16(int32_t v)
{
    return (int32_t)(((uint32_t)v + UINT32_C(0x80000000)) >> 16) - 32768;
}

RENDER_FRUSTUM_COLD int render_frustum_plane_exact(const RenderCullPlane *plane, const CullAabb *box, int inside)
{
    const int32_t *n = plane->normal;
    const int32_t *a = inside ? box->max : box->min;
    const int32_t *b = inside ? box->min : box->max;
    int64_t dot = (int64_t)n[0] * (n[0] < 0 ? a[0] : b[0]) +
                  (int64_t)n[1] * (n[1] < 0 ? a[1] : b[1]) +
                  (int64_t)n[2] * (n[2] < 0 ? a[2] : b[2]);
    return inside ? (dot >= plane->threshold) : (dot < plane->threshold);
}

static inline unsigned render_frustum_support_mask(const RenderFrustumSupport *support, const CullAabb *box,
                                                    unsigned mask, int branch)
{
    if (!mask) return 0;
    int32_t min0 = render_frustum_shr16(box->min[0]), max0 = render_frustum_shr16(box->max[0]);
    int32_t min1 = render_frustum_shr16(box->min[1]), max1 = render_frustum_shr16(box->max[1]);
    int32_t min2 = render_frustum_shr16(box->min[2]), max2 = render_frustum_shr16(box->max[2]);
    const RenderCullPlane *plane = support->planes;
    for (unsigned bit = 1u; bit <= mask; ++plane, bit <<= 1) {
        if (!(mask & bit)) continue;
        const int32_t *fn = plane->fast_normal;
        int32_t fhi = fn[0] * (fn[0] < 0 ? min0 : max0) +
                      fn[1] * (fn[1] < 0 ? min1 : max1) +
                      fn[2] * (fn[2] < 0 ? min2 : max2);
        int32_t in_t = plane->fast_in_thresh;
        if (fhi < in_t) {
            if (fhi < plane->fast_out_thresh || render_frustum_plane_exact(plane, box, 0))
                return RENDER_FRUSTUM_OUTSIDE;
        }
        if (branch) {
            int32_t flo = fn[0] * (fn[0] < 0 ? max0 : min0) +
                          fn[1] * (fn[1] < 0 ? max1 : min1) +
                          fn[2] * (fn[2] < 0 ? max2 : min2);
            if (flo >= in_t ||
                (flo >= plane->fast_out_thresh && render_frustum_plane_exact(plane, box, 1)))
                mask &= ~bit;
        }
    }
    return mask;
}

static inline int render_frustum_support_outside(const RenderFrustumSupport *support, const CullAabb *box)
{
    return render_frustum_support_mask(support, box, RENDER_FRUSTUM_PLANES, 0) == RENDER_FRUSTUM_OUTSIDE;
}
#endif
