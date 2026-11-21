#ifndef GAME_ADDITIVE_PALETTE_H
#define GAME_ADDITIVE_PALETTE_H

#include <stdbool.h>
#include <stdint.h>

enum { GAME_ADDITIVE_PALETTE_COLORS = 16, GAME_ADDITIVE_MAX_PIXELS = 160 * 112 };

/* Select frame-local indices while preserving the rendered pixels and the
   tracker outputs for those pixels. Other overlays supply their protected
   indices. The caller applies palette words at presentation time. */
bool game_additive_palette_slots(const uint8_t *pixels, unsigned pixel_count,
                                 const uint8_t tracker[16 * 256],
                                 const uint8_t *protected, unsigned protected_count,
                                 uint8_t *slots, unsigned slot_count);

#endif
