#ifndef GAME_SESSION_WORLD_WEAPON_FX_H
#define GAME_SESSION_WORLD_WEAPON_FX_H

#include <stdbool.h>
#include <stddef.h>
#include "view.h"

enum { WORLD_WEAPON_FX_SIDE = 16, WORLD_WEAPON_FX_FRAME_BYTES = 256 };
extern const uint8_t game_fx_coverage[16];

/* Sample up to four adjacent frames. Age is the unsigned tick difference. */
static inline const uint8_t *world_weapon_fx_frame(const uint8_t *pixels, unsigned frames,
                                                   unsigned ticks, uint32_t age)
{
    if (!pixels || !frames || frames > 4 || age >= ticks || ticks > UINT8_MAX) return NULL;
    return pixels + age * frames / ticks * WORLD_WEAPON_FX_FRAME_BYTES;
}

/* The pixels are one 16x16 frame of packed color and coverage nibbles. Color
   and depth start at the viewport origin and use viewport.width as row stride.
   Supply a 16-entry replacement palette or a 16-by-256 blend table indexed
   by source index, then background index. Rendering leaves depth unchanged.
   When pixels or palette tables are banked, hooks must leave that bank mapped. */
bool world_weapon_fx_draw(const uint8_t *pixels, uint32_t extent_q16, const int32_t position[3],
                          const ViewPrepared *view, uint8_t *color, const uint16_t *depth,
                          const uint8_t *remap, const uint8_t *blend, const RasterHooks *hooks);

/* Fast, depth-tested, zero-64-bit-division world FX primitives using map palette indices.
   Color and depth start at the viewport origin with viewport.width row stride.
   Rendering tests against depth without modifying it. */
bool world_weapon_fx_draw_orb(const int32_t position[3], uint32_t radius_q16,
                              uint8_t core_color, uint8_t halo_color,
                              const int32_t tail_position[3], uint8_t tail_color,
                              const ViewPrepared *view, uint8_t *color, const uint16_t *depth);

bool world_weapon_fx_draw_rocket(const int32_t position[3], const int32_t tail_position[3],
                                 uint32_t radius_q16, uint8_t core_color,
                                 uint8_t exhaust_color, uint8_t smoke_color,
                                 const ViewPrepared *view, uint8_t *color, const uint16_t *depth);

bool world_weapon_fx_draw_blood_droplets(const int32_t position[3], uint32_t age, uint32_t seed,
                                         uint8_t bright_crimson, uint8_t dark_crimson,
                                         const ViewPrepared *view, uint8_t *color, const uint16_t *depth);

bool world_weapon_fx_draw_scorch(const int32_t position[3], uint32_t radius_q16, uint32_t age,
                                 uint32_t duration, uint8_t dark_color, uint8_t ember_color,
                                 const ViewPrepared *view, uint8_t *color, const uint16_t *depth);

bool world_weapon_fx_draw_impact_sparks(const int32_t position[3], uint32_t age, uint32_t seed,
                                        uint8_t bright_color, uint8_t rim_color, uint8_t mark_color,
                                        const ViewPrepared *view, uint8_t *color, const uint16_t *depth);

/* Small, crisp, depth-tested Needler crystal shard (max extent <= 3 px at 80x56). */
bool world_weapon_fx_draw_needle(const int32_t position[3], const int32_t tail_position[3],
                                 uint8_t core_color, uint8_t needle_color,
                                 const ViewPrepared *view, uint8_t *color, const uint16_t *depth);

/* Vivid expanding neon-pink crystal shockwave + pink-white flash for 7-needle supercombine. */
bool world_weapon_fx_draw_supercombine(const int32_t position[3], uint32_t age, uint32_t duration,
                                       uint8_t flash_color, uint8_t pink_color,
                                       const ViewPrepared *view, uint8_t *color, const uint16_t *depth);

/* Multi-layered 1P Plasma Pistol overcharge glow centered between the front claws:
   pulsing white core + SHN1-modulated swirling plasma corona + 4-6 crackling tendrils. */
void world_weapon_fx_draw_1p_charge_orb(volatile uint8_t *color, unsigned stride,
                                        unsigned width, unsigned height,
                                        int origin_x, int origin_y,
                                        unsigned weapon_width, unsigned weapon_height,
                                        unsigned charge_pct, unsigned tick,
                                        uint8_t core_color, uint8_t plasma_color,
                                        const uint8_t *noise_16x16);

/* Rising wispy 1P overheat vapor plumes from weapon-specific cooling vents
   (Plasma Rifle dual opened vents + hot cavity, Plasma Pistol front/mid vents, Fuel Rod vents).
   Supports full overheated plumes (overheated=true) and light pre-vent wisps at heat_pct >= 70.
   Plumes cool smoothly from hot_color (white) -> vapor_color (cyan/green) -> dim_color. */
void world_weapon_fx_draw_1p_overheat_vent(volatile uint8_t *color, unsigned stride,
                                           unsigned width, unsigned height,
                                           int origin_x, int origin_y,
                                           unsigned weapon_width, unsigned weapon_height,
                                           unsigned weapon_id, unsigned tick,
                                           unsigned heat_pct, bool overheated,
                                           uint8_t hot_color, uint8_t vapor_color, uint8_t dim_color,
                                           const uint8_t *noise_16x16);

/* Anchored 1P Flamethrower nozzle flame jet so flames always originate cleanly from the nozzle tip. */
void world_weapon_fx_draw_1p_flame_jet(volatile uint8_t *color, unsigned stride,
                                       unsigned wh_packed, int origin_x, int origin_y,
                                       unsigned wwh_packed, unsigned anim, uint32_t colors_rgb);

#endif
