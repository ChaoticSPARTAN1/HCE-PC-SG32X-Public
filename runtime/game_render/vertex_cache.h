#ifndef GAME_RENDER_VERTEX_CACHE_H
#define GAME_RENDER_VERTEX_CACHE_H

#include <stdint.h>

#ifndef GAME_RENDER_VERTEX_CACHE_SLOTS
#define GAME_RENDER_VERTEX_CACHE_SLOTS 512u
#endif

_Static_assert(GAME_RENDER_VERTEX_CACHE_SLOTS &&
               !(GAME_RENDER_VERTEX_CACHE_SLOTS & (GAME_RENDER_VERTEX_CACHE_SLOTS - 1u)),
               "Vertex cache size must be a power of two");

typedef struct {
    uint32_t key;
    int32_t x, y, z;
} GameRenderVertex;

static inline GameRenderVertex *game_render_vertex_slot(GameRenderVertex *cache, uint32_t index)
{
    return &cache[index & (GAME_RENDER_VERTEX_CACHE_SLOTS - 1u)];
}

#endif
