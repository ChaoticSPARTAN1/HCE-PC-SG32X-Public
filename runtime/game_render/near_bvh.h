/* Included by the integrated BVH unit to reuse its validated node layout. */
#include "group_depth.h"

extern uint8_t game_render_lod_bias;

/* Direct 4-byte-aligned big-endian AABB view on SH-2; portable copy on host. */
static inline const CullAabb *near_bvh_box_ptr(const uint8_t *p, CullAabb *scratch)
{
#if defined(__sh__) && defined(__GNUC__)
    (void)scratch;
    return (const CullAabb *)(const void *)__builtin_assume_aligned(p, 4);
#else
    bounds(p, scratch);
    return scratch;
#endif
}

/* Direct 4-byte-aligned big-endian u32 load on SH-2; portable fallback on host. */
static inline uint32_t near_bvh_u32(const uint8_t *p)
{
#if defined(__sh__) && defined(__GNUC__)
    uint32_t value;
    __builtin_memcpy(&value, __builtin_assume_aligned(p, 4), sizeof value);
    return value;
#else
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) |
           ((uint32_t)p[2] << 8) | (uint32_t)p[3];
#endif
}

#if defined(__sh__) && defined(__GNUC__)
#define NEAR_BVH_U32(p) (*(const uint32_t *)__builtin_assume_aligned((p), 4))
#else
#define NEAR_BVH_U32(p) near_bvh_u32(p)
#endif

/* Exact floor(v / 256) + 2^23 using unsigned shift (single shlr8 on SH-2, zero libgcc).
   Differences NEAR_BVH_U8(a) - NEAR_BVH_U8(b) equal exact floor(a/256) - floor(b/256). */
#define NEAR_BVH_U8(v) (((uint32_t)(int32_t)(v) + UINT32_C(0x80000000)) >> 8)
static inline uint32_t near_bvh_u8(int32_t v)
{
    return NEAR_BVH_U8(v);
}

static inline int near_bvh_pvs_visible(const uint8_t *node_pvs, unsigned node,
                                       uint32_t vis_hi, uint32_t vis_lo)
{
    const uint8_t *np = node_pvs + (node << 3);
    return ((near_bvh_u32(np) & vis_hi) | (near_bvh_u32(np + 4) & vis_lo)) != 0u;
}

/* Conservative Q7 normal-cone L2 tail: called only after the inline dot < -384 fast path.
   Returns 1 only if every point X in box and every unit normal N in the cone
   (axis C, half-angle a) satisfies dot(N, cam - X) < 0.
   Assumes |cam|, |box| <= WORLD_LIMIT (2^28), guaranteed by frustum prepare. */
#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
static __attribute__((noinline, optimize("O2")))
#else
static inline
#endif
int near_bvh_cone_l2_tail(uint32_t sin_a, int32_t dot, const CullAabb *box, const uint32_t cam_u8[3])
{
    /* Conservative L2 upper bound max_{X in box} |(cam - X) / 256|_2 using
       0.5 * (|x| + |y| + |z| + max(|x|, |y|, |z|)) >= sqrt(x^2 + y^2 + z^2).
       For each axis, max(|c - bmin|, |c - bmax|) == max(c - bmin, bmax - c)
       since bmin <= bmax. Add +1 per axis for floor(/256) truncation (+5 with
       ceil-half), +3 to sin_a for Q7 axis/sine quantization, and +384 for dot Q8. */
    uint32_t sum = 5u, amax = 0u;
    for (unsigned i = 0; i < 3u; ++i) {
        uint32_t cu = cam_u8[i];
        int32_t lo = (int32_t)(cu - near_bvh_u8(box->min[i]));
        int32_t hi = (int32_t)(near_bvh_u8(box->max[i]) - cu);
        uint32_t ad = (uint32_t)(lo > hi ? lo : hi);
        sum += ad;
        if (ad > amax) amax = ad;
    }
    uint32_t l2_hi = (sum + amax) >> 1;
    uint32_t thresh = l2_hi * (sin_a + 3u) + 384u;
    return (uint32_t)(0u - (uint32_t)dot) > thresh;
}

static inline int near_bvh_cone_culled_fast(const uint8_t *cn, const CullAabb *box, const uint32_t cam_u8[3])
{
    uint32_t sin_a = cn[3];
    if (sin_a >= 127u) return 0;
    int32_t a0 = (int8_t)cn[0];
    int32_t a1 = (int8_t)cn[1];
    int32_t a2 = (int8_t)cn[2];
    int32_t dot = a0 * (int32_t)(cam_u8[0] - near_bvh_u8(a0 > 0 ? box->min[0] : box->max[0])) +
                  a1 * (int32_t)(cam_u8[1] - near_bvh_u8(a1 > 0 ? box->min[1] : box->max[1])) +
                  a2 * (int32_t)(cam_u8[2] - near_bvh_u8(a2 > 0 ? box->min[2] : box->max[2]));
    if (dot >= -384) return 0;
    return near_bvh_cone_l2_tail(sin_a, dot, box, cam_u8);
}

/* Depth support can prioritize a large box whose nearest corner is far
   from the eye laterally. Distance only orders siblings. The same frustum,
   depth coverage and source-face tie tests decide what is drawn. */
#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
static inline __attribute__((optimize("Os")))
#else
static inline
#endif
uint32_t game_bvh_near_distance(const ViewCamera *camera, const CullAabb *box)
{
    int32_t x = camera->position[0], y = camera->position[1], z = camera->position[2];
    uint32_t dx = x < box->min[0] ? (uint32_t)(box->min[0] - x) : (x > box->max[0] ? (uint32_t)(x - box->max[0]) : 0u);
    uint32_t dy = y < box->min[1] ? (uint32_t)(box->min[1] - y) : (y > box->max[1] ? (uint32_t)(y - box->max[1]) : 0u);
    uint32_t dz = z < box->min[2] ? (uint32_t)(box->min[2] - z) : (z > box->max[2] ? (uint32_t)(z - box->max[2]) : 0u);
    return dx + dy + dz;
}

/* Cold fallback for legacy BVH2/BVH3 packets lacking split-axis metadata. */
#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
static __attribute__((noinline, optimize("Os")))
#else
static inline
#endif
int near_bvh_legacy_swap(const WorldBvh *bvh, const ViewCamera *camera, unsigned first, unsigned second)
{
    CullAabb left, right;
    bounds(bvh->data + 64 + first * BVH_NODE_BYTES, &left);
    bounds(bvh->data + 64 + second * BVH_NODE_BYTES, &right);
    return game_bvh_near_distance(camera, &right) < game_bvh_near_distance(camera, &left);
}

/* Conservative zoom-aware sub-pixel face size threshold for a returned leaf.
   Uses nearest-point AABB lower-bound L2 distance (dmax + (dsum - dmax)/4 <= L2)
   so large nearby leaves never cull close faces; sets 0 within 6 world units. */
#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
static __attribute__((noinline, optimize("O2")))
#else
static inline
#endif
void near_bvh_update_leaf_size(GameNearCursor *cursor, const CullAabb *box)
{
    unsigned scale = cursor->leaf_size_scale;
    if (!scale) return;
    const uint32_t *cam_u8 = cursor->cam_u8;
    uint32_t dsum = 0u, dmax = 0u;
    for (unsigned a = 0; a < 3u; ++a) {
        uint32_t cu = cam_u8[a];
        uint32_t b0 = near_bvh_u8(box->min[a]);
        uint32_t b1 = near_bvh_u8(box->max[a]);
        uint32_t ad = cu < b0 ? (b0 - cu) : (cu > b1 ? (cu - b1) : 0u);
        dsum += ad;
        if (ad > dmax) dmax = ad;
    }
    uint32_t d_lo = dmax + ((dsum - dmax) >> 2);
    if (d_lo < 1536u) {
        cursor->leaf_min_size = 0u;
        return;
    }
    if (d_lo > 65535u) d_lo = 65535u;
    uint32_t min_sz = (d_lo * scale) >> 16;
    cursor->leaf_min_size = (uint8_t)(min_sz > 254u ? 254u : min_sz);
}

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
__attribute__((optimize("Os")))
#endif
int game_bvh_near_begin_rect(GameNearCursor *cursor, const WorldBvh *bvh, const ViewPrepared *view,
                             unsigned clip_x0, unsigned clip_x1, unsigned clip_y0, unsigned clip_y1)
{
    if (!bvh || !view) return 0;
    CullAabb root;
    CullPrepared prepared;
    bounds(bvh->data + 64, &root);
    if (cull_prepare(&view->camera, &view->frustum, &prepared) != CULL_READY ||
        !render_frustum_support_prepare_rect(&prepared, &view->camera, &root,
                                             view->viewport.width, view->viewport.height,
                                             clip_x0, clip_x1, clip_y0, clip_y1, &cursor->frustum))
        return 0;

    cursor->stack[0] = 0;
    cursor->planes[0] = RENDER_FRUSTUM_PLANES | 0x40u;
    cursor->top = 1;
    cursor->remaining = 0;
    cursor->failed = 0;
    cursor->cones = 0;
    cursor->node_pvs = 0;
    cursor->meta = 0;
    cursor->node_service = 0;
    cursor->splat_max = 0u;
    cursor->leaf_min_size = 0u;
    cursor->leaf_size_scale = 0u;

    const uint8_t *data = bvh->data;
    if (data[3] == '3') {
        uint32_t cone_off = NEAR_BVH_U32(data + 36);
        if (cone_off) cursor->cones = data + cone_off;
        uint32_t meta_off = NEAR_BVH_U32(data + 56);
        if (meta_off && !(meta_off & 3u) && meta_off <= bvh->bytes &&
            bvh->nodes <= ((bvh->bytes - meta_off) >> 1)) {
            cursor->meta = data + meta_off;
            for (unsigned a = 0; a < 3u; ++a)
                cursor->cam_fwd_sign[a] = (uint8_t)(view->camera.basis[6 + a] < 0);
            uint32_t fmax = view->focal_x_q16 > view->focal_y_q16 ? view->focal_x_q16 : view->focal_y_q16;
            uint32_t sf = (fmax >> 20) + 1u;
            cursor->splat_focal = sf > 32767u ? 32767u : sf;
        }
        int32_t cluster = game_render_pvs_cluster;
        if (cluster >= 0) {
            uint32_t node_pvs_off = NEAR_BVH_U32(data + 40);
            uint32_t cluster_pvs_off = NEAR_BVH_U32(data + 44);
            uint32_t cluster_count = NEAR_BVH_U32(data + 48);
            if (node_pvs_off && cluster_pvs_off && (uint32_t)cluster < cluster_count) {
                const uint8_t *cp = data + cluster_pvs_off + ((uint32_t)cluster << 3);
                uint32_t vh = NEAR_BVH_U32(cp), vl = NEAR_BVH_U32(cp + 4);
                cursor->vis_hi = vh;
                cursor->vis_lo = vl;
                const uint8_t *np = data + node_pvs_off;
                cursor->node_pvs = np;
                if (((NEAR_BVH_U32(np) & vh) | (NEAR_BVH_U32(np + 4) & vl)) == 0u)
                    cursor->top = 0;
            }
        }
    }
    if (cursor->cones || cursor->meta || cursor->leaf_size_scale) {
        for (unsigned a = 0; a < 3u; ++a)
            cursor->cam_u8[a] = NEAR_BVH_U8(view->camera.position[a]);
    }
    return 1;
}

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
__attribute__((optimize("Os")))
#endif
int game_bvh_near_begin_band(GameNearCursor *cursor, const WorldBvh *bvh, const ViewPrepared *view,
                             unsigned clip_y0, unsigned clip_y1)
{
    return game_bvh_near_begin_rect(cursor, bvh, view, 0u, view ? view->viewport.width : 0u, clip_y0, clip_y1);
}

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
__attribute__((optimize("Os")))
#endif
int game_bvh_near_begin(GameNearCursor *cursor, const WorldBvh *bvh, const ViewPrepared *view)
{
    return game_bvh_near_begin_band(cursor, bvh, view, 0u, view ? view->viewport.height : 0u);
}

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
__attribute__((noinline, optimize("O2")))
#endif
unsigned game_bvh_near_leaf(GameNearCursor *cursor, const WorldBvh *bvh, const ViewPrepared *view,
                            const RasterSurface *surface, const RasterHooks *hooks, unsigned *first_out)
{
    if (!cursor->top || cursor->failed) return 0u;

    const uint8_t *cones = cursor->cones;
    const uint8_t *node_pvs = cursor->node_pvs;
    const uint8_t *meta = cursor->meta;
    const uint32_t *cam_u8 = cursor->cam_u8;
    int owners_active = game_raster_owners != 0;
    struct RenderDepthTiles *tiles = 0;
#ifdef GAME_RENDER_DEPTH_TILES
    if (cursor->use_depth_tiles) tiles = &cursor->depth_tiles;
#endif

    for (;;) {
        if (!cursor->top) return 0u;
        unsigned top = --cursor->top;
        unsigned node = cursor->stack[top];
        unsigned raw_planes = cursor->planes[top];
        unsigned planes = raw_planes & 63u;

        const uint8_t *raw = bvh->data + 64 + node * BVH_NODE_BYTES;
        CullAabb box_buf;
        const CullAabb *box = near_bvh_box_ptr(raw, &box_buf);
        if (!(cursor->node_service++ & 63u)) progress(hooks);
        unsigned second = bvh_index(raw + 24 + BVH_INDEX_BYTES);
        int is_branch = !(second & BVH_LEAF);
        if (planes) {
            planes = render_frustum_support_mask(&cursor->frustum, box, planes, is_branch);
            if (planes == RENDER_FRUSTUM_OUTSIDE) continue;
        }
        if (cones && near_bvh_cone_culled_fast(cones + (node << 2), box, cam_u8))
            continue;

        uint8_t meta_flags = 0u;
        int tested_depth = 0;
        if (meta) {
            meta_flags = meta[(node << 1) + 1u];
        }

        unsigned first = bvh_index(raw + 24);
        if (!is_branch) {
            unsigned count = second & (BVH_LEAF - 1u);
            if (!count) continue;
            if (!owners_active) near_bvh_update_leaf_size(cursor, box);
#ifdef GAME_RENDER_DEPTH_TILES
            if (tiles && !tiles->any_covered) {
                if (++tiles->leaves_drawn >= 8u)
                    tiles->any_covered = 1;
            }
#endif
            *first_out = first;
            return count;
        }

        unsigned next_occ = (raw_planes & 0x40u) ^ 0x40u;
        if (!tested_depth && (raw_planes & 0x40u)
#ifdef GAME_RENDER_DEPTH_TILES
            && (!tiles || tiles->any_covered)
#endif
            && game_group_depth_hidden_with_ties(view, surface, box, owners_active, tiles))
            continue;

        uint8_t child_planes = (uint8_t)(planes | next_occ);
        if (node_pvs) {
            uint32_t vis_hi = cursor->vis_hi, vis_lo = cursor->vis_lo;
            int vis_a = near_bvh_pvs_visible(node_pvs, first, vis_hi, vis_lo);
            int vis_b = near_bvh_pvs_visible(node_pvs, second, vis_hi, vis_lo);
            if (!vis_a && !vis_b) continue;
            if (!vis_a || !vis_b) {
                cursor->stack[cursor->top] = vis_a ? first : second;
                cursor->planes[cursor->top++] = child_planes;
                continue;
            }
        }
        if (cursor->top + 2 > WORLD_BVH_DEPTH + 1) {
            cursor->failed = 1;
            cursor->top = 0;
            return 0u;
        }
        int do_swap;
        if (meta) {
            unsigned axis = meta_flags & 3u;
            do_swap = axis < 3u && (cursor->cam_fwd_sign[axis] ^ ((meta_flags >> 2) & 1u));
        } else {
            do_swap = near_bvh_legacy_swap(bvh, &view->camera, first, second);
        }
        if (do_swap) {
            unsigned swap = first;
            first = second;
            second = swap;
        }
        cursor->stack[cursor->top] = second;
        cursor->planes[cursor->top++] = child_planes;
        cursor->stack[cursor->top] = first;
        cursor->planes[cursor->top++] = child_planes;
    }
}

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
__attribute__((optimize("Os")))
#endif
unsigned game_bvh_near_face(GameNearCursor *cursor, const WorldBvh *bvh, const ViewPrepared *view,
                            const RasterSurface *surface, const RasterHooks *hooks)
{
    if (!cursor->remaining) {
        unsigned first = 0;
        unsigned count = game_bvh_near_leaf(cursor, bvh, view, surface, hooks, &first);
        if (!count) return UINT32_MAX;
        cursor->first = first;
        cursor->remaining = count;
    }
    --cursor->remaining;
    return bvh_index(bvh->data + bvh->index_offset + cursor->first++ * BVH_INDEX_BYTES);
}
