#include "frame_cache.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

enum { WIDTH = 80, HEIGHT = 28, PIXELS = WIDTH * HEIGHT };
static uint8_t storage_color[2 * PIXELS], output_color[PIXELS], original_color[2][PIXELS];
static uint16_t storage_depth[2 * PIXELS], output_depth[PIXELS], original_depth[2][PIXELS];

static void exact_restore(const GameRenderFrameCache *cache, unsigned view, const GameRenderFrameKey *key)
{
    memset(output_color, 0x55, sizeof(output_color));
    memset(output_depth, 0x55, sizeof(output_depth));
    assert(game_render_frame_cache_restore(cache, view, key, output_color, output_depth, NULL));
    assert(!memcmp(original_color[view], output_color, sizeof(output_color)));
    assert(!memcmp(original_depth[view], output_depth, sizeof(output_depth)));
}

static void clean_miss(const GameRenderFrameCache *cache, unsigned view, const GameRenderFrameKey *key)
{
    memset(output_color, 0x55, sizeof(output_color));
    memset(output_depth, 0x55, sizeof(output_depth));
    assert(!game_render_frame_cache_restore(cache, view, key, output_color, output_depth, NULL));
    for (unsigned i = 0; i < PIXELS; i++) {
        assert(output_color[i] == 0x55);
        assert(output_depth[i] == 0x5555);
    }
}

int main(void)
{
    GameRenderFrameCache cache;
    GameRenderFrameKey keys[2] = {{.width = WIDTH, .height = HEIGHT, .profile = 1, .map_revision = 1,
                                  .asset_revision = 1},
                                 {.width = WIDTH, .height = HEIGHT, .profile = 1, .map_revision = 1,
                                  .asset_revision = 1}};
    keys[1].camera.position[0] = 65536;
    assert(game_render_frame_cache_init(&cache, storage_color, storage_depth, 2 * PIXELS, 2));
    for (unsigned view = 0; view < 2; view++) {
        clean_miss(&cache, view, &keys[view]);
        for (unsigned i = 0; i < PIXELS; i++) {
            original_color[view][i] = (uint8_t)(view * 67 + i);
            original_depth[view][i] = (uint16_t)(view * 211 + i * 33);
        }
        assert(game_render_frame_cache_store(&cache, view, &keys[view], original_color[view],
                                             original_depth[view], NULL));
    }
    exact_restore(&cache, 1, &keys[1]);
    exact_restore(&cache, 0, &keys[0]);
    clean_miss(&cache, 0, &keys[1]);
    clean_miss(&cache, 1, &keys[0]);
    GameRenderFrameKey changed = keys[0];
    changed.camera.position[2]++;
    clean_miss(&cache, 0, &changed);
    changed = keys[0];
    changed.camera.basis[8]++;
    clean_miss(&cache, 0, &changed);
    changed = keys[0];
    changed.map_revision++;
    clean_miss(&cache, 0, &changed);
    changed = keys[0];
    changed.asset_revision++;
    clean_miss(&cache, 0, &changed);
    changed = keys[0];
    changed.profile++;
    clean_miss(&cache, 0, &changed);
    changed = keys[0];
    changed.width *= 2;
    clean_miss(&cache, 0, &changed);
    assert(!game_render_frame_cache_store(&cache, 0, &changed, original_color[0], original_depth[0], NULL));
    exact_restore(&cache, 0, &keys[0]);
    game_render_frame_cache_invalidate(&cache);
    clean_miss(&cache, 0, &keys[0]);
    clean_miss(&cache, 1, &keys[1]);
    assert(game_render_frame_cache_init(&cache, storage_color, storage_depth, 2 * PIXELS, 1));
    clean_miss(&cache, 1, &keys[1]);
    puts("PASS split color/depth restoration, camera/profile/map/asset misses, capacity and invalidation");
    return 0;
}
