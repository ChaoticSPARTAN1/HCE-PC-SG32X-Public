#ifndef GAME_SESSION_SKY_H
#define GAME_SESSION_SKY_H

#include <stdbool.h>
#include "view.h"

typedef struct {
    const uint8_t *colors, *pixels;
    uint16_t first_color, color_count;
} GameSky;

bool game_sky_open(const uint8_t *data, uint32_t bytes, unsigned world_colors, GameSky *out);
void game_sky_palette(const GameSky *sky, volatile uint16_t *palette);
void game_sky_draw(const GameSky *sky, const ViewCamera *camera, unsigned width, unsigned height,
                   int32_t tan_x, uint8_t *color, const uint16_t *depth, const RasterHooks *hooks);

#endif
