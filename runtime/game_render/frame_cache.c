#include "frame_cache.h"

void game_render_frame_cache_invalidate(GameRenderFrameCache *cache)
{
    if (!cache) return;
    cache->entries[0].valid = 0;
    cache->entries[1].valid = 0;
    cache->pending[0].valid = 0;
    cache->pending[1].valid = 0;
}

int game_render_frame_cache_init(GameRenderFrameCache *cache, uint8_t *color,
                                uint16_t *depth, uint32_t capacity_pixels, unsigned views)
{
    if (!cache || !color || !depth || (views != 1 && views != 2) ||
        capacity_pixels < views || capacity_pixels > 160u * 112u) return 0;
    cache->color = color;
    cache->depth = depth;
    cache->pixels_per_view = capacity_pixels >> (views - 1u);
    cache->views = views;
    game_render_frame_cache_invalidate(cache);
    return 1;
}

static uint32_t count_pixels(const GameRenderFrameCache *cache, unsigned view, const GameRenderFrameKey *key)
{
    if (!cache || !cache->color || !cache->depth || cache->views < 1 || cache->views > 2 ||
        view >= cache->views || !key || !key->width || !key->height ||
        key->width > 160 || key->height > 112) return 0;
    uint32_t count = (uint32_t)key->width * key->height;
    return count <= cache->pixels_per_view ? count : 0;
}

int game_render_frame_key_equal(const GameRenderFrameKey *a, const GameRenderFrameKey *b)
{
    if (a->map_revision != b->map_revision || a->asset_revision != b->asset_revision ||
        a->width != b->width || a->height != b->height || a->profile != b->profile) return 0;
    for (unsigned i = 0; i < 3; i++) if (a->camera.position[i] != b->camera.position[i]) return 0;
    for (unsigned i = 0; i < 9; i++) if (a->camera.basis[i] != b->camera.basis[i]) return 0;
    return 1;
}

#if defined(__GNUC__)
static __attribute__((noinline)) void copy_pixels(uint8_t *color, uint16_t *depth, const uint8_t *source_color,
#else
static void copy_pixels(uint8_t *color, uint16_t *depth, const uint8_t *source_color,
#endif
                        const uint16_t *source_depth, uint32_t count, const RasterHooks *hooks)
{
#if defined(__GNUC__)
    int aligned = !(((uintptr_t)color | (uintptr_t)source_color |
                     (uintptr_t)depth | (uintptr_t)source_depth) & 3u);
#endif
    for (uint32_t start = 0; start < count; start += 256u) {
        uint32_t end = start + 256u < count ? start + 256u : count;
        uint32_t i = start;
#if defined(__GNUC__)
        if (aligned) {
            uint32_t end4 = start + ((end - start) & ~3u);
            for (; i < end4; i += 4u) {
                uint32_t cword, dword0, dword1;
                __builtin_memcpy(&cword, __builtin_assume_aligned(source_color + i, 4), 4);
                __builtin_memcpy(&dword0, __builtin_assume_aligned(source_depth + i, 4), 4);
                __builtin_memcpy(&dword1, __builtin_assume_aligned(source_depth + i + 2u, 4), 4);
                __builtin_memcpy(__builtin_assume_aligned(color + i, 4), &cword, 4);
                __builtin_memcpy(__builtin_assume_aligned(depth + i, 4), &dword0, 4);
                __builtin_memcpy(__builtin_assume_aligned(depth + i + 2u, 4), &dword1, 4);
            }
        }
#endif
        for (; i < end; i++) {
            color[i] = source_color[i];
            depth[i] = source_depth[i];
        }
        if (hooks && hooks->progress) hooks->progress(hooks->context);
    }
}

int game_render_frame_cache_restore(const GameRenderFrameCache *cache, unsigned view,
                                    const GameRenderFrameKey *key, uint8_t *color,
                                    uint16_t *depth, const RasterHooks *hooks)
{
    uint32_t count = count_pixels(cache, view, key);
    if (!count || !color || !depth || !cache->entries[view].valid ||
        !game_render_frame_key_equal(&cache->entries[view].key, key)) return 0;
    uint32_t offset = view * cache->pixels_per_view;
    copy_pixels(color, depth, cache->color + offset, cache->depth + offset, count, hooks);
    return 1;
}

int game_render_frame_cache_store_immediate(GameRenderFrameCache *cache, unsigned view,
                                            const GameRenderFrameKey *key, const uint8_t *color,
                                            const uint16_t *depth, const RasterHooks *hooks)
{
    uint32_t count = count_pixels(cache, view, key);
    if (!count || !color || !depth) return 0;
    uint32_t offset = view * cache->pixels_per_view;
    GameRenderFrameEntry *entry = &cache->entries[view];
    entry->valid = 0;
    copy_pixels(cache->color + offset, cache->depth + offset, color, depth, count, hooks);
    entry->key = *key;
    entry->valid = 1;
    cache->pending[view].key = *key;
    cache->pending[view].valid = 1;
    return 1;
}

int game_render_frame_cache_store(GameRenderFrameCache *cache, unsigned view,
                                  const GameRenderFrameKey *key, const uint8_t *color,
                                  const uint16_t *depth, const RasterHooks *hooks)
{
    uint32_t count = count_pixels(cache, view, key);
    if (!count || !color || !depth) return 0;
    GameRenderFrameEntry *pending = &cache->pending[view];
    if (!pending->valid || !game_render_frame_key_equal(&pending->key, key)) {
        pending->key = *key;
        pending->valid = 1;
        return 0;
    }
    return game_render_frame_cache_store_immediate(cache, view, key, color, depth, hooks);
}
