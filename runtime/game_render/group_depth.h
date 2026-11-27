#ifndef GAME_RENDER_GROUP_DEPTH_H
#define GAME_RENDER_GROUP_DEPTH_H

#include "culling.h"
#ifdef GAME_RENDER_RECIP_LUT
#include "recip_lut.h"
#else
#include "divide.h"
#endif
#ifdef GAME_RENDER_DEPTH_TILES
#include "depth_tiles.h"
#endif

struct RenderDepthTiles;

#define GAME_RENDER_GROUP_LIMIT (INT32_C(1) << 28)
/* Six clipped planes use Q32 fractions and Q24 intermediate vertices.
   Expand their transformed bounds for interpolation, plane snapping and
   Q16 rounding at the supported maximum frustum tangent of sixteen. */
#define GAME_RENDER_CLIP_MARGIN 128

#if defined(GAME_RENDER_GROUP_CONSUMER)
int game_group_depth_hidden_with_ties(const ViewPrepared *view, const RasterSurface *surface,
                                                    const CullAabb *box, int preserve_ties,
                                                    struct RenderDepthTiles *tiles);
#else
#if defined(GAME_RENDER_GROUP_PROVIDER) && defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
#define GAME_RENDER_GROUP_HELPER static __attribute__((noinline, optimize("O2")))
#else
#define GAME_RENDER_GROUP_HELPER static inline
#endif

typedef struct {
    int32_t dmin[3];
    int32_t dmax[3];
    int32_t margin;
} GameGroupBoxScaled;

typedef struct {
    uint32_t z0, z1;
    uint32_t r_hi0, r_lo1;
    uint8_t shift0, shift1;
} GameGroupRecips;

typedef struct {
    int32_t tan_q16;
    uint32_t focal_q16;
    uint16_t dim;
    uint16_t clip0;
    uint16_t clip1;
} GameGroupAxis;

/* Fast 32-bit conservative camera-space support pair along one orthonormal row.
   Basis is floor-shifted by 20 (|b_s| <= 1024, sum(|b_s|) <= 1777) and world
   deltas (|d| <= 2^29) by 10 (|d_s| <= 524288), so |sum| <= 9.32e8 < INT32_MAX/2.
   All shifts are unsigned to avoid libgcc shift helpers on SH-2. */
GAME_RENDER_GROUP_HELPER void game_group_support_pair(const int32_t *normal, const GameGroupBoxScaled *sb,
                                                      int32_t out[2])
{
    int32_t lo = 0, hi = 0;
    for (unsigned a = 0; a < 3u; ++a) {
        int32_t n = (int32_t)(((uint32_t)normal[a] + UINT32_C(0x80000000)) >> 20) - 2048;
        int32_t a0 = sb->dmin[a], a1 = sb->dmax[a];
        if (n < 0) {
            int32_t t = a0;
            a0 = a1;
            a1 = t;
        }
        lo += n * a0;
        hi += n * a1;
    }
    out[0] = lo - sb->margin;
    out[1] = hi + sb->margin;
}

static inline int32_t game_group_mul_q16(int32_t z, int32_t tan_q16)
{
    uint64_t p = (uint64_t)(uint32_t)z * (uint32_t)tan_q16;
    uint32_t hi = (uint32_t)(p >> 32);
    if (hi >= 32768u) return INT32_MAX - 1;
    return (int32_t)((hi << 16) | ((uint32_t)p >> 16));
}

#ifdef GAME_RENDER_RECIP_LUT
GAME_RENDER_GROUP_HELPER unsigned game_group_norm32(uint32_t value, uint32_t *norm_out)
{
    return game_render_norm32(value, norm_out);
}

static inline uint32_t game_group_shl32(uint32_t v, unsigned s)
{
    if (s & 16u) v <<= 16;
    if (s & 8u)  v <<= 8;
    if (s & 4u)  v <<= 4;
    if (s & 2u)  v <<= 2;
    if (s & 1u)  v <<= 1;
    return v;
}

GAME_RENDER_GROUP_HELPER uint32_t game_group_scale_recip(uint32_t mag, uint32_t k32, unsigned shift)
{
    uint64_t p = (uint64_t)mag * k32;
    uint32_t q;
    unsigned sh;
    if (shift < 16u) {
        q = (uint32_t)(p >> 32);
        sh = 15u - shift;
    } else {
        q = ((uint32_t)(p >> 32) << 8) | ((uint32_t)p >> 24);
        sh = 23u - shift;
    }
    if (sh & 8u) q >>= 8;
    if (sh & 4u) q >>= 4;
    if (sh & 2u) q >>= 2;
    if (sh & 1u) q >>= 1;
    return q;
}

/* Conservative upper bound on (v / z) * (focal_q16 / 2^16) in Q4 pixels:
   positive v divides by near z0 (r_hi0, rounded up); non-positive v divides
   by far z1 (r_lo1, magnitude rounded down) so the signed result bounds from above. */
GAME_RENDER_GROUP_HELPER int game_group_proj_upper(int32_t v, uint32_t focal_q16, GameGroupRecips *rec)
{
    uint32_t mag, recip;
    unsigned shift;
    int positive = v > 0;
    if (positive) {
        mag = (uint32_t)v;
        recip = rec->r_hi0;
        shift = rec->shift0;
    } else {
        if (!rec->r_lo1) {
            uint32_t z1_norm = 0;
            rec->shift1 = (uint8_t)game_group_norm32(rec->z1, &z1_norm);
            unsigned k1 = (z1_norm << 1) >> 24;
            rec->r_lo1 = k1 < 255u ? (uint32_t)game_render_recip256[k1 + 1u] : 32768u;
        }
        mag = (uint32_t)(-v);
        recip = rec->r_lo1;
        shift = rec->shift1;
    }
    uint64_t fk = (uint64_t)focal_q16 * recip + (positive ? 65535u : 0u);
    uint32_t k32 = ((uint32_t)(fk >> 32) << 16) | ((uint32_t)fk >> 16);
    uint32_t q = game_group_scale_recip(mag, k32, shift);
    if (positive) return (int)(q + 2u);
    return q ? -(int)(q - 1u) : 0;
}
#else
static inline int32_t game_group_projection(int32_t coordinate, int32_t depth, uint32_t focal)
{
    int64_t ratio = divide_positive((int64_t)coordinate * 1048576, depth);
    int64_t scaled = ratio * focal;
    int64_t half = INT64_C(1) << 35;
    return (int32_t)(scaled < 0 ? -((-scaled + half) >> 36) : (scaled + half) >> 36);
}
#endif

/* Project one camera-space interval [c[0], c[1]] to clipped pixel bounds [out[0], out[1]).
   Returns 0 if the interval lies completely outside the frustum or clip rect (hidden). */
GAME_RENDER_GROUP_HELPER int game_group_project_axis(const int32_t c[2], const GameGroupAxis *ax,
                                                     GameGroupRecips *rec, int out[2])
{
    int32_t c0 = c[0], c1 = c[1];
    int32_t outer = game_group_mul_q16((int32_t)rec->z1, ax->tan_q16) + 1;
    if (c0 > outer || c1 < -outer) return 0;
    int32_t t = game_group_mul_q16((int32_t)rec->z0, ax->tan_q16);
    int half = (int)ax->dim * 8;
#ifdef GAME_RENDER_RECIP_LUT
    int q0 = c0 < -t ? 0 : half - game_group_proj_upper(-c0, ax->focal_q16, rec);
    int q1 = c1 > t ? half * 2 : half + game_group_proj_upper(c1, ax->focal_q16, rec);
#else
    int q0 = c0 < -t ? 0 : half + game_group_projection(c0, c0 < 0 ? (int32_t)rec->z0 : (int32_t)rec->z1, ax->focal_q16);
    int q1 = c1 > t ? half * 2 : half + game_group_projection(c1, c1 > 0 ? (int32_t)rec->z0 : (int32_t)rec->z1, ax->focal_q16);
#endif
    /* Inclusive pixel-center bounds with +/-1/16 px safety margin:
       pixel p (center p*16+8) lies in [q0-1, q1+1] iff (q0+6)/16 <= p < (q1+9)/16. */
    int p0 = q0 + 6 < 0 ? 0 : (q0 + 6) >> 4;
    int p1 = q1 + 9 <= 0 ? 0 : (q1 + 9) >> 4;
    if (p0 < (int)ax->clip0) p0 = (int)ax->clip0;
    if (p1 > (int)ax->clip1) p1 = (int)ax->clip1;
    if (p0 >= p1) return 0;
    out[0] = p0;
    out[1] = p1;
    return 1;
}

typedef struct {
    int px[2];
    int py[2];
    int32_t z[2];
    unsigned threshold;
} GameGroupProj;

/* Project box conservatively to clipped pixel bounds and near-corner depth threshold.
   Returns -1 if box cannot be culled (near-straddling or out-of-range),
           +1 if box is completely outside frustum or clip rect (hidden),
            0 if projected into *out for full depth testing. */
GAME_RENDER_GROUP_HELPER int game_group_project_box(const ViewPrepared *view, const RasterSurface *surface,
                                                    const CullAabb *box, int preserve_ties,
                                                    GameGroupProj *out)
{
    const uint32_t limit = (uint32_t)GAME_RENDER_GROUP_LIMIT;
    const uint32_t span = limit * 2u;
    GameGroupBoxScaled sb;
    sb.margin = GAME_RENDER_CLIP_MARGIN + 1781;
    int32_t z_lo = 0, z_hi = 0;
    for (unsigned a = 0; a < 3u; ++a) {
        int32_t lo_w = box->min[a], hi_w = box->max[a], cam_w = view->camera.position[a];
        if ((uint32_t)lo_w + limit > span || (uint32_t)hi_w + limit > span ||
            (uint32_t)cam_w + limit > span) return -1;
        int32_t d0 = (int32_t)(((uint32_t)(lo_w - cam_w) + UINT32_C(0x80000000)) >> 10) - 2097152;
        int32_t d1 = (int32_t)(((uint32_t)(hi_w - cam_w) + UINT32_C(0x80000000)) >> 10) - 2097152;
        sb.dmin[a] = d0;
        sb.dmax[a] = d1;
        int32_t a0 = d0 < 0 ? -d0 : d0;
        int32_t a1 = d1 < 0 ? -d1 : d1;
        sb.margin += a0 > a1 ? a0 : a1;
        int32_t nz = (int32_t)(((uint32_t)view->camera.basis[6 + a] + UINT32_C(0x80000000)) >> 20) - 2048;
        if (nz < 0) {
            z_lo += nz * d1;
            z_hi += nz * d0;
        } else {
            z_lo += nz * d0;
            z_hi += nz * d1;
        }
    }

    int32_t z0 = z_lo - sb.margin;
    if (z0 < view->frustum.near_z) return -1;
    if (z0 > view->frustum.far_z) return 1;
    int32_t z1 = z_hi + sb.margin;
    if (z1 > view->frustum.far_z) z1 = view->frustum.far_z;
    if (z1 < z0) return 1;

    GameGroupRecips rec;
    rec.z0 = (uint32_t)z0;
    rec.z1 = (uint32_t)z1;
    rec.r_lo1 = 0;
    rec.shift1 = 0;
    uint32_t denom = (uint32_t)(view->frustum.far_z - view->frustum.near_z);
    uint32_t rem = (uint32_t)(view->frustum.far_z - z0);
#ifdef GAME_RENDER_RECIP_LUT
    uint32_t z0_norm = 0;
    unsigned shift0 = game_group_norm32(rec.z0, &z0_norm);
    rec.shift0 = (uint8_t)shift0;
    rec.r_hi0 = (uint32_t)game_render_recip256[(z0_norm << 1) >> 24] + 1u;
    /* Upper-bound the exact hyperbolic depth complement 65534*(near/z0)*((far-z0)/(far-near)).
       Reserve two units for fast LUT projection error and two for raster gradient error
       over the supported 160 by 112 viewport. Source order preserves ties. */
    uint32_t near_s = game_group_shl32((uint32_t)view->frustum.near_z, shift0);
    uint64_t comp_p = (uint64_t)near_s * rec.r_hi0 + UINT32_C(0x7fffffff);
    unsigned comp_raw = ((uint32_t)(comp_p >> 32) << 1) | ((uint32_t)comp_p >> 31);
    uint32_t d_norm = 0;
    unsigned d_sh = game_group_norm32(denom, &d_norm);
    uint32_t r_hi_d = (uint32_t)game_render_recip256[(d_norm << 1) >> 24] + 1u;
    uint32_t rem_s = game_group_shl32(rem, d_sh);
    uint64_t rat_p = (uint64_t)rem_s * r_hi_d + UINT32_C(0x7fffffff);
    uint32_t rat_q16 = ((uint32_t)(rat_p >> 32) << 1) | ((uint32_t)rat_p >> 31);
    if (rat_q16 > 65536u) rat_q16 = 65536u;
    uint64_t c_p = (uint64_t)comp_raw * rat_q16 + 65535u;
    unsigned complement = ((uint32_t)(c_p >> 32) << 16) | ((uint32_t)c_p >> 16);
#else
    rec.shift0 = 0;
    rec.r_hi0 = 0;
    unsigned rat_q16 = (unsigned)divide_positive(((int64_t)rem << 16) + denom - 1, (int32_t)denom);
    if (rat_q16 > 65536u) rat_q16 = 65536u;
    unsigned comp_raw = (unsigned)divide_positive((int64_t)view->frustum.near_z * 65534 + z0 - 1, z0);
    unsigned complement = (unsigned)(((uint64_t)comp_raw * rat_q16 + 65535u) >> 16);
#endif
    unsigned threshold = complement + 4u >= 65534u ? 0u : 65534u - complement - 4u;
    if (preserve_ties) {
        if (!threshold) return -1;
        --threshold;
    }

    int32_t cxy[4];
    game_group_support_pair(&view->camera.basis[0], &sb, cxy);
    game_group_support_pair(&view->camera.basis[3], &sb, cxy + 2);
    int32_t ty = cxy[2];
    cxy[2] = -cxy[3];
    cxy[3] = -ty;
    out->z[0] = z0;
    out->z[1] = z1;
    out->threshold = threshold;

    GameGroupAxis ax_x = { view->frustum.tan_x, view->focal_x_q16, surface->width, surface->clip_x0, surface->clip_x1 };
    if (!game_group_project_axis(cxy, &ax_x, &rec, out->px)) return 1;

    GameGroupAxis ax_y = { view->frustum.tan_y, view->focal_y_q16, surface->height, surface->clip_y0, surface->clip_y1 };
    if (!game_group_project_axis(cxy + 2, &ax_y, &rec, out->py)) return 1;

    return 0;
}

#if defined(GAME_RENDER_GROUP_PROVIDER) && defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
static __attribute__((noinline, optimize("O2"), unused))
#else
static inline
#endif
int game_group_depth_test_or_splat(const ViewPrepared *view, const RasterSurface *surface,
                                   const CullAabb *box, struct RenderDepthTiles *tiles,
                                   uint8_t splat_color, int max_splat)
{
    GameGroupProj p;
    int state = game_group_project_box(view, surface, box, 0, &p);
    if (state) return state > 0;
    int w = p.px[1] - p.px[0];
    int h = p.py[1] - p.py[0];
    int stride = surface->stride;
    if (w <= max_splat && h <= max_splat) {
        /* Exact hyperbolic depth at z0 matching project_geometry_exact so distant splats
           never erase closer sprites or vehicles in front of them. */
        uint32_t denom = (uint32_t)(view->frustum.far_z - view->frustum.near_z);
        uint32_t rem = (uint32_t)(view->frustum.far_z - p.z[0]);
        uint64_t r_num = (((uint64_t)(rem >> 2) << 32) | (uint32_t)(rem << 30)) + (denom >> 1);
#ifdef GAME_RENDER_RECIP_LUT
        uint32_t rat_q30 = (uint32_t)game_render_div_i64_u32((int64_t)r_num, denom);
        uint64_t u_p = (uint64_t)65534u * rat_q30;
        uint32_t u_q10 = ((uint32_t)(u_p >> 32) << 12) | ((uint32_t)u_p >> 20);
        uint32_t comp_q10 = (uint32_t)game_render_div_i64_u32(
            (int64_t)((uint64_t)u_q10 * (uint32_t)view->frustum.near_z), (uint32_t)p.z[0]);
#else
        uint32_t rat_q30 = (uint32_t)divide_positive((int64_t)r_num, (int32_t)denom);
        uint64_t u_p = (uint64_t)65534u * rat_q30;
        uint32_t u_q10 = ((uint32_t)(u_p >> 32) << 12) | ((uint32_t)u_p >> 20);
        uint32_t comp_q10 = (uint32_t)divide_positive(
            (int64_t)((uint64_t)u_q10 * (uint32_t)view->frustum.near_z), p.z[0]);
#endif
        unsigned comp_s = (comp_q10 + 512u) >> 10;
        uint16_t d_box = comp_s >= 65534u ? 0u : (uint16_t)(65534u - comp_s);
        int offset = p.py[0] * stride + p.px[0];
        uint16_t *drow = surface->depth + offset;
        uint8_t *crow = surface->color + offset;
        for (int py = h; py > 0; --py, drow += stride, crow += stride) {
            uint16_t *dp = drow;
            uint8_t *cp = crow;
            for (int px = w; px > 0; --px, ++dp, ++cp) {
                if (d_box < *dp) {
                    *dp = d_box;
                    *cp = splat_color;
                }
            }
        }
        return 1;
    }
#ifdef GAME_RENDER_DEPTH_TILES
    if (!tiles || tiles->any_covered)
        return render_depth_tiles_covered(tiles, surface, p.px[0], p.py[0], p.px[1], p.py[1], p.threshold);
    return 0;
#else
    (void)tiles;
    for (int y = p.py[0]; y < p.py[1]; ++y) {
        const uint16_t *depth = surface->depth + y * stride;
        for (int x = p.px[0]; x < p.px[1]; ++x)
            if (depth[x] > p.threshold) return 0;
    }
    return 1;
#endif
}
#undef GAME_RENDER_GROUP_HELPER

#if defined(GAME_RENDER_GROUP_PROVIDER)
#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
#define GAME_RENDER_GROUP_SCOPE __attribute__((optimize("O2")))
#else
#define GAME_RENDER_GROUP_SCOPE
#endif
#else
#define GAME_RENDER_GROUP_SCOPE static inline
#endif
GAME_RENDER_GROUP_SCOPE int game_group_depth_hidden_with_ties(const ViewPrepared *view, const RasterSurface *surface,
                                                    const CullAabb *box, int preserve_ties,
                                                    struct RenderDepthTiles *tiles)
{
    GameGroupProj p;
    int state = game_group_project_box(view, surface, box, preserve_ties, &p);
    if (state) return state > 0;
#ifdef GAME_RENDER_DEPTH_TILES
    return render_depth_tiles_covered(tiles, surface, p.px[0], p.py[0], p.px[1], p.py[1], p.threshold);
#else
    (void)tiles;
    for (int y = p.py[0]; y < p.py[1]; ++y) {
        const uint16_t *depth = surface->depth + y * surface->stride;
        for (int x = p.px[0]; x < p.px[1]; ++x)
            if (depth[x] > p.threshold) return 0;
    }
    return 1;
#endif
}

#undef GAME_RENDER_GROUP_SCOPE
#endif

static inline int game_group_depth_hidden(const ViewPrepared *view, const RasterSurface *surface,
                                          const CullAabb *box)
{
    return game_group_depth_hidden_with_ties(view, surface, box, 0, 0);
}

#endif
