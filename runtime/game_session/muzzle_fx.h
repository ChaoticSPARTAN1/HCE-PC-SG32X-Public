#ifndef GAME_MUZZLE_FX_H
#define GAME_MUZZLE_FX_H

#include <stdbool.h>
#include "raster.h"

enum { MUZZLE_FX_TICKS = 3 };

typedef struct {
    const uint8_t *data;
    unsigned count;
    uint8_t remap[16];
} MuzzleFx;

bool muzzle_fx_open(const uint8_t *data, uint32_t bytes, const uint16_t *palette, unsigned colors, MuzzleFx *out);
bool muzzle_fx_draw(const MuzzleFx *fx, unsigned weapon, unsigned pose, unsigned variant, unsigned age,
                    volatile uint8_t *color, unsigned width, unsigned height, unsigned stride, const RasterHooks *hooks);

#endif
