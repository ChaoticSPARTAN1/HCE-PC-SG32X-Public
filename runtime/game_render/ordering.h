#ifndef GAME_RENDER_ORDERING_H
#define GAME_RENDER_ORDERING_H

#include "scene.h"

/* Optional owner scratch, one entry per depth sample in this view. Keep it
   separate from the color and depth ranges. Entries for uncovered samples
   are unspecified. Progress hooks must leave the render buffers alone. */
int game_render_world(const WorldScene *scene, const ViewCamera *camera,
                      unsigned width, unsigned height, uint8_t *color, uint16_t *depth,
                      const RasterHooks *hooks, const WorldTextures *textures,
                      unsigned mode, const WorldBvh *bvh, uint16_t *owners, unsigned owner_count);

/* Optional band rendering for horizontal scanline splitting across [clip_y0, clip_y1).
   When scratch is NULL, static caches are used; supply a 4-byte-aligned buffer of at least
   game_render_scratch_bytes() bytes for concurrent reentrant rendering on a second core. */
int game_render_world_band(const WorldScene *scene, const ViewCamera *camera,
                           unsigned width, unsigned height, unsigned clip_y0, unsigned clip_y1,
                           uint8_t *color, uint16_t *depth,
                           const RasterHooks *hooks, const WorldTextures *textures,
                           unsigned mode, const WorldBvh *bvh, uint16_t *owners, unsigned owner_count);
unsigned game_render_scratch_bytes(void);
int game_render_world_band_scratch(const WorldScene *scene, const ViewCamera *camera,
                                   unsigned width, unsigned height, unsigned clip_y0, unsigned clip_y1,
                                   uint8_t *color, uint16_t *depth,
                                   const RasterHooks *hooks, const WorldTextures *textures,
                                   unsigned mode, const WorldBvh *bvh, uint16_t *owners, unsigned owner_count,
                                   void *scratch, unsigned scratch_bytes);

#define GAME_RENDER_DEFERRED_TRI_MAX 192u
#define GAME_RENDER_DEFERRED_SPILL_MAX 512u

typedef struct {
    int16_t x0, y0, x1, y1, x2, y2;
    uint16_t d0, d1, d2;
    uint16_t q0, q1, q2;      /* q >> 5 (32768 = 1048576), ignored when affine bit set */
    uint16_t chart_flags;     /* bits 0..10: offset>>8 (0..2047), bit 11: masked, bit 12: affine */
    uint16_t next;            /* next index in page bucket, 0xffffu = end */
} GameRenderDefTri;           /* 28 bytes */

typedef struct {
    GameRenderDefTri tris[GAME_RENDER_DEFERRED_TRI_MAX];       /* 7,168 B */
    uint16_t spill_faces[GAME_RENDER_DEFERRED_SPILL_MAX];      /* 1,024 B */
    uint8_t spill_pages[GAME_RENDER_DEFERRED_SPILL_MAX];       /* 512 B */
    uint16_t page_head[32];                                    /* 64 B (0xffffu = empty) */
    uint32_t page_mask;                                        /* 4 B */
    uint16_t tri_count;                                        /* 2 B */
    uint16_t spill_count;                                      /* 2 B */
    uint8_t overflow;                                          /* 1 B */
    uint8_t min_page;                                          /* 1 B */
    uint8_t max_page;                                          /* 1 B */
    uint8_t dominant_page;                                     /* 1 B */
} GameRenderDeferred;                                          /* 8,780 B */

_Static_assert(sizeof(GameRenderDefTri) == 28u, "GameRenderDefTri must be 28 bytes");
_Static_assert(sizeof(GameRenderDeferred) <= 10240u, "GameRenderDeferred must fit SDRAM budget");

/* Fast detail mode: promotes gentle-depth triangles (max_z <= 1.5*min_z) to
   affine sampling and uses 32-pixel perspective subspans on steep triangles.
   Low and High detail keep 0 (100% full 16-pixel perspective precision). */
void game_render_set_fast_mode(int fast);
void game_render_set_lod_bias(int bias);
void game_render_set_pvs_cluster(int32_t cluster);

/* Two-stage cooperative dual-SH-2 world renderer (SSF RV=1 safe).
   Stage 1 clears [clip_x0, clip_x1) x [clip_y0, clip_y1), renders flat +
   pinned_page faces using pinned_window (zero bank switches), and buckets
   surviving other-page faces into deferred. Stage 2 draws deferred faces
   matching pinned_page on top of the existing depth buffer using
   pinned_window (zero bank switches). */
int game_render_world_rect_stage1(const WorldScene *scene, const ViewCamera *camera,
                                  unsigned width, unsigned height,
                                  unsigned clip_x0, unsigned clip_x1,
                                  unsigned clip_y0, unsigned clip_y1,
                                  uint8_t *color, uint16_t *depth,
                                  const RasterHooks *hooks, const WorldTextures *textures,
                                  unsigned mode, const WorldBvh *bvh,
                                  uint8_t pinned_page, const uint8_t *pinned_window,
                                  void *scratch, unsigned scratch_bytes,
                                  GameRenderDeferred *deferred);
int game_render_world_rect_stage2(const WorldScene *scene, const ViewCamera *camera,
                                  unsigned width, unsigned height,
                                  unsigned clip_x0, unsigned clip_x1,
                                  unsigned clip_y0, unsigned clip_y1,
                                  uint8_t *color, uint16_t *depth,
                                  const RasterHooks *hooks, const WorldTextures *textures,
                                  unsigned mode, uint8_t pinned_page, const uint8_t *pinned_window,
                                  void *scratch, unsigned scratch_bytes,
                                  const GameRenderDeferred *deferred);
int game_render_world_band_stage1(const WorldScene *scene, const ViewCamera *camera,
                                  unsigned width, unsigned height, unsigned clip_y0, unsigned clip_y1,
                                  uint8_t *color, uint16_t *depth,
                                  const RasterHooks *hooks, const WorldTextures *textures,
                                  unsigned mode, const WorldBvh *bvh,
                                  uint8_t pinned_page, const uint8_t *pinned_window,
                                  void *scratch, unsigned scratch_bytes,
                                  GameRenderDeferred *deferred);
int game_render_world_band_stage2(const WorldScene *scene, const ViewCamera *camera,
                                  unsigned width, unsigned height, unsigned clip_y0, unsigned clip_y1,
                                  uint8_t *color, uint16_t *depth,
                                  const RasterHooks *hooks, const WorldTextures *textures,
                                  unsigned mode, uint8_t pinned_page, const uint8_t *pinned_window,
                                  void *scratch, unsigned scratch_bytes,
                                  const GameRenderDeferred *deferred);

#ifdef GAME_RENDER_ORDERING_INTERNAL
#include "scene-config.h"
#include "frustum_support.h"
#ifdef GAME_RENDER_DEPTH_TILES
#include "depth_tiles.h"
#endif
extern uint16_t *game_raster_owners;
extern uint16_t game_raster_face;
extern uint8_t game_raster_fast_mode;
extern uint8_t game_render_lod_bias;
extern int32_t game_render_pvs_cluster;

RasterStatus game_raster_triangle_pretested(RasterSurface *surface, const RasterVertex vertices[3],
                                            unsigned mode, uint8_t flat_color, const RasterTexture *texture,
                                            RasterStats *stats, const RasterHooks *hooks);

typedef struct {
    RenderFrustumSupport frustum;
    uint32_t stack[WORLD_BVH_DEPTH + 1];
    uint8_t planes[WORLD_BVH_DEPTH + 1];
    unsigned top, first, remaining, failed;
    const uint8_t *cones;
    const uint8_t *node_pvs;
    const uint8_t *meta;
    uint32_t vis_hi, vis_lo;
    uint32_t cam_u8[3];
    uint32_t splat_focal;
    uint8_t cam_fwd_sign[3];
    uint8_t node_service;
    uint8_t splat_max;
    uint8_t leaf_min_size;
    uint16_t leaf_size_scale;
#ifdef GAME_RENDER_DEPTH_TILES
    RenderDepthTiles depth_tiles;
    unsigned use_depth_tiles;
#endif
} GameNearCursor;

int game_bvh_near_begin(GameNearCursor *cursor, const WorldBvh *bvh, const ViewPrepared *view);
int game_bvh_near_begin_band(GameNearCursor *cursor, const WorldBvh *bvh, const ViewPrepared *view,
                             unsigned clip_y0, unsigned clip_y1);
int game_bvh_near_begin_rect(GameNearCursor *cursor, const WorldBvh *bvh, const ViewPrepared *view,
                             unsigned clip_x0, unsigned clip_x1,
                             unsigned clip_y0, unsigned clip_y1);
unsigned game_bvh_near_leaf(GameNearCursor *cursor, const WorldBvh *bvh, const ViewPrepared *view,
                            const RasterSurface *surface, const RasterHooks *hooks, unsigned *first_out);
unsigned game_bvh_near_face(GameNearCursor *cursor, const WorldBvh *bvh, const ViewPrepared *view,
                            const RasterSurface *surface, const RasterHooks *hooks);
#endif

#endif
