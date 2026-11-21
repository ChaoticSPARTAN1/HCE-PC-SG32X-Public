#ifndef GAME_SESSION_MENU_RING_H
#define GAME_SESSION_MENU_RING_H

#include <stdbool.h>
#include "raster.h"

typedef struct {
    uint32_t frames, step, ticks;
    uint16_t palette[16];
} GameMenuRing;

bool game_menu_ring_open(const uint8_t *data, uint32_t bytes, GameMenuRing *out, const RasterHooks *hooks);
void game_menu_ring_palette(const GameMenuRing *ring, volatile uint16_t *palette);
bool game_menu_ring_draw(const GameMenuRing *ring, const uint8_t *data, uint32_t tick,
                         volatile uint32_t *pixels, const RasterHooks *hooks);

#endif
