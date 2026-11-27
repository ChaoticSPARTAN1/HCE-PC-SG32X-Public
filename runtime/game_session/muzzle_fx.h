#ifndef GAME_MUZZLE_FX_H
#define GAME_MUZZLE_FX_H

#include <stdbool.h>
#include "raster.h"

enum { MUZZLE_FX_TICKS = 3 };

typedef struct {
    const uint8_t *data;
    const uint8_t *blend;
    unsigned count;
    uint8_t remap[16];
    uint8_t width, height, packed;
} MuzzleFx;

bool muzzle_fx_open(const uint8_t *data, uint32_t bytes, const uint16_t *palette, unsigned colors, MuzzleFx *out);
/* Draws the matching 1P muzzle flash overlay; for 1-tick weapons (e.g. Plasma Rifle),
   ages 1..MUZZLE_FX_TICKS-1 gracefully fall back with Bayer decay so flashes stay
   visible at 10-20 FPS, with pose/variant fallback when an exact key is absent. */
bool muzzle_fx_draw(const MuzzleFx *fx, unsigned weapon, unsigned pose, unsigned variant, unsigned age,
                    volatile uint8_t *color, unsigned width, unsigned height, unsigned stride, const RasterHooks *hooks);

#endif
