#ifndef GAME_RENDER_VERTEX_CACHE_H
#define GAME_RENDER_VERTEX_CACHE_H

#include <stdint.h>

#ifndef GAME_RENDER_VERTEX_CACHE_SLOTS
#define GAME_RENDER_VERTEX_CACHE_SLOTS 128u
#endif

_Static_assert(GAME_RENDER_VERTEX_CACHE_SLOTS &&
               !(GAME_RENDER_VERTEX_CACHE_SLOTS & (GAME_RENDER_VERTEX_CACHE_SLOTS - 1u)),
               "Vertex cache size must be a power of two");

typedef struct {
    uint32_t key;        /* bits 7..31: (position + 1), bit 6: projected_ok, bits 0..5: outcode */
    union {
        struct { int32_t x, y, z; };
        int32_t pos[3];
    };
    int16_t sx, sy;      /* projected Q4 screen_x, screen_y (valid iff key & 64u) */
    uint16_t depth;      /* projected 16-bit depth (valid iff key & 64u) */
    uint16_t pad;
} GameRenderVertex;

_Static_assert(sizeof(GameRenderVertex) == 24u, "GameRenderVertex must be 24 bytes");

static inline GameRenderVertex *game_render_vertex_slot(GameRenderVertex *cache, uint32_t index)
{
    return &cache[index & (GAME_RENDER_VERTEX_CACHE_SLOTS - 1u)];
}

#endif
