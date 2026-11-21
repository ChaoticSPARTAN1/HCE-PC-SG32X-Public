/* Included by the integrated BVH unit to reuse its validated node layout. */
#include "group_depth.h"

/* Depth support can prioritize a large box whose nearest corner is far
   from the eye laterally. Distance only orders siblings. The same frustum,
   depth coverage and source-face tie tests decide what is drawn. */
static uint64_t game_bvh_near_distance(const ViewCamera *camera, const CullAabb *box)
{
    int32_t x = camera->position[0], y = camera->position[1], z = camera->position[2];
    int32_t dx = x < box->min[0] ? box->min[0] - x : (x > box->max[0] ? x - box->max[0] : 0);
    int32_t dy = y < box->min[1] ? box->min[1] - y : (y > box->max[1] ? y - box->max[1] : 0);
    int32_t dz = z < box->min[2] ? box->min[2] - z : (z > box->max[2] ? z - box->max[2] : 0);
    return (uint64_t)((int64_t)dx * dx + (int64_t)dy * dy + (int64_t)dz * dz);
}

int game_bvh_near_begin(GameNearCursor *cursor, const WorldBvh *bvh, const ViewPrepared *view)
{
    if (!bvh) return 0;
    CullAabb root;
    CullPrepared prepared;
    bounds(bvh->data + 64, &root);
    if (cull_prepare(&view->camera, &view->frustum, &prepared) != CULL_READY ||
        !render_frustum_support_prepare(&prepared, &view->camera, &root, &cursor->frustum))
        return 0;

    cursor->stack[0] = 0;
    cursor->top = 1;
    cursor->remaining = 0;
    cursor->failed = 0;
    return 1;
}

unsigned game_bvh_near_face(GameNearCursor *cursor, const WorldBvh *bvh, const ViewPrepared *view,
                            const RasterSurface *surface, const RasterHooks *hooks)
{
    for (;;) {
        if (cursor->remaining) {
            --cursor->remaining;
            return bvh_index(bvh->data + bvh->index_offset + cursor->first++ * BVH_INDEX_BYTES);
        }
        if (!cursor->top) return UINT32_MAX;
        unsigned node = cursor->stack[--cursor->top];
        const uint8_t *raw = bvh->data + 64 + node * BVH_NODE_BYTES;
        CullAabb box;
        bounds(raw, &box);
        progress(hooks);
        if (render_frustum_support_outside(&cursor->frustum, &box)) continue;
        struct RenderDepthTiles *tiles = 0;
#ifdef GAME_RENDER_DEPTH_TILES
        if (cursor->use_depth_tiles) tiles = &cursor->depth_tiles;
#endif
        if (game_group_depth_hidden_with_ties(view, surface, &box, 1, tiles)) continue;

        unsigned first = bvh_index(raw + 24);
        unsigned second = bvh_index(raw + 24 + BVH_INDEX_BYTES);
        if (second & BVH_LEAF) {
            cursor->first = first;
            cursor->remaining = second & (BVH_LEAF - 1u);
            continue;
        }
        if (cursor->top + 2 > WORLD_BVH_DEPTH + 1) {
            cursor->failed = 1;
            return UINT32_MAX;
        }
        CullAabb left, right;
        bounds(bvh->data + 64 + first * BVH_NODE_BYTES, &left);
        bounds(bvh->data + 64 + second * BVH_NODE_BYTES, &right);
        if (game_bvh_near_distance(&view->camera, &right) <
            game_bvh_near_distance(&view->camera, &left)) {
            unsigned swap = first;
            first = second;
            second = swap;
        }
        cursor->stack[cursor->top++] = second;
        cursor->stack[cursor->top++] = first;
    }
}
