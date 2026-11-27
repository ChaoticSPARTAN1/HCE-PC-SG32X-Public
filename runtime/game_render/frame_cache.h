#ifndef GAME_RENDER_FRAME_CACHE_H
#define GAME_RENDER_FRAME_CACHE_H

#include "view.h"

typedef struct {
    ViewCamera camera;
    uint32_t map_revision, asset_revision;
    uint16_t width, height;
    uint8_t profile;
} GameRenderFrameKey;

typedef struct {
    GameRenderFrameKey key;
    uint8_t valid;
} GameRenderFrameEntry;

typedef struct {
    uint8_t *color;
    uint16_t *depth;
    uint32_t pixels_per_view;
    unsigned views;
    GameRenderFrameEntry entries[2];
    GameRenderFrameEntry pending[2];
} GameRenderFrameCache;

/* Storage belongs to the caller and must be disjoint from the writable
   render buffers. Each view gets an equal partition of the supplied arrays. */
int game_render_frame_cache_init(GameRenderFrameCache *cache, uint8_t *color,
                                 uint16_t *depth, uint32_t capacity_pixels, unsigned views);
void game_render_frame_cache_invalidate(GameRenderFrameCache *cache);

int game_render_frame_key_equal(const GameRenderFrameKey *a, const GameRenderFrameKey *b);

/* Cache just the opaque world before drawing actors, weapons, or the HUD.
   Change map_revision or asset_revision before replacing source data or the
   material state, and invalidate on revision wrap. Use a distinct profile for
   different render settings. Use these functions outside the render hook.
   game_render_frame_cache_store admits a pose on its second presentation so
   moving frames skip copying into cache. */
int game_render_frame_cache_restore(const GameRenderFrameCache *cache, unsigned view,
                                    const GameRenderFrameKey *key, uint8_t *color,
                                    uint16_t *depth, const RasterHooks *hooks);
int game_render_frame_cache_store(GameRenderFrameCache *cache, unsigned view,
                                  const GameRenderFrameKey *key, const uint8_t *color,
                                  const uint16_t *depth, const RasterHooks *hooks);
int game_render_frame_cache_store_immediate(GameRenderFrameCache *cache, unsigned view,
                                            const GameRenderFrameKey *key, const uint8_t *color,
                                            const uint16_t *depth, const RasterHooks *hooks);

#endif
