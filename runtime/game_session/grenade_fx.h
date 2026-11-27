#ifndef GAME_SESSION_GRENADE_FX_H
#define GAME_SESSION_GRENADE_FX_H

#include <stdbool.h>
#include "match.h"
#include "world_weapon_fx.h"

enum { FX_FRAG_FLASH, FX_FRAG_SMOKE, FX_PLASMA_BLAST, FX_PLASMA_ARMING, FX_GRENADE_LAYERS,
       FX_PRIMARY_MOUNTED_LAYERS = 16, FX_SECONDARY_MOUNTED_LAYERS = 3,
       FX_HANDHELD_IMPACT_LAYERS = 3, FX_HANDHELD_IMPACT_BASE = FX_PRIMARY_MOUNTED_LAYERS + FX_SECONDARY_MOUNTED_LAYERS,
       FX_MOUNTED_LAYERS = FX_HANDHELD_IMPACT_BASE + FX_HANDHELD_IMPACT_LAYERS,
       FX_SCORPION_CANNON_LAYER = 2,
       FX_SHIELD_NOISE_SIDE = 16, FX_SHIELD_NOISE_BYTES = 256 };
typedef struct {
    const uint8_t *pixels;
    uint32_t size_q16;
    uint8_t frames, ticks, third_person, additive;
} GrenadeFxLayer;
typedef struct {
    GrenadeFxLayer layers[FX_GRENADE_LAYERS];
    uint8_t remap[16];
    GrenadeFxLayer mounted[FX_MOUNTED_LAYERS];
    uint8_t mounted_remap[16];
    uint8_t secondary_remap[16], handheld_remap[16];
    MatchTracerRule tracer_rules[MATCH_TRACER_KINDS];
    const uint8_t *tracer_pixels[MATCH_TRACER_KINDS];
    uint8_t tracer_remap[16];
    const uint8_t *blend[4];
    const uint8_t *shield_noise;
} GrenadeFx;
typedef GrenadeFx GameGrenadeFx;

bool game_fx_remap(const uint8_t *source, const uint16_t *palette, unsigned colors, uint8_t remap[16]);
bool grenade_fx_open(const uint8_t *data, uint32_t bytes, const uint16_t *palette, unsigned colors, GrenadeFx *out);
const uint8_t *game_grenade_fx_shield_noise(const GrenadeFx *fx);
bool grenade_fx_draw(const GrenadeFx *fx, unsigned layer, uint32_t age, const int32_t position[3],
                      const ViewPrepared *view, uint8_t *color, const uint16_t *depth, const RasterHooks *hooks);
bool mounted_fx_draw(const GrenadeFx *fx, unsigned layer, uint32_t age, const int32_t position[3],
                     const ViewPrepared *view, uint8_t *color, const uint16_t *depth,
                     const RasterHooks *hooks, bool own_view);
bool game_tracer_draw(const GrenadeFx *fx, const MatchTracer *trail, uint32_t tick, const ViewPrepared *view,
                      uint8_t *color, const uint16_t *depth);

#endif
