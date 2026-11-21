#ifndef GAME_SESSION_GRENADE_FX_H
#define GAME_SESSION_GRENADE_FX_H

#include <stdbool.h>
#include "match.h"
#include "view.h"

enum { FX_FRAG_FLASH, FX_FRAG_SMOKE, FX_PLASMA_BLAST, FX_PLASMA_ARMING, FX_GRENADE_LAYERS,
       FX_PRIMARY_MOUNTED_LAYERS = 16, FX_SECONDARY_MOUNTED_LAYERS = 3,
       FX_HANDHELD_IMPACT_LAYERS = 3, FX_HANDHELD_IMPACT_BASE = FX_PRIMARY_MOUNTED_LAYERS + FX_SECONDARY_MOUNTED_LAYERS,
       FX_MOUNTED_LAYERS = FX_HANDHELD_IMPACT_BASE + FX_HANDHELD_IMPACT_LAYERS };
typedef struct {
    const uint8_t *pixels;
    uint32_t size_q16;
    uint8_t frames, ticks, third_person;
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
} GrenadeFx;

extern const uint8_t game_fx_coverage[16];
bool game_fx_remap(const uint8_t *source, const uint16_t *palette, unsigned colors, uint8_t remap[16]);
bool grenade_fx_open(const uint8_t *data, uint32_t bytes, const uint16_t *palette, unsigned colors, GrenadeFx *out);
bool grenade_fx_draw(const GrenadeFx *fx, unsigned layer, uint32_t age, const int32_t position[3],
                      const ViewPrepared *view, uint8_t *color, const uint16_t *depth, const RasterHooks *hooks);
bool mounted_fx_draw(const GrenadeFx *fx, unsigned layer, uint32_t age, const int32_t position[3],
                     const ViewPrepared *view, uint8_t *color, const uint16_t *depth,
                     const RasterHooks *hooks, bool own_view);
bool game_tracer_draw(const GrenadeFx *fx, const MatchTracer *trail, uint32_t tick, const ViewPrepared *view,
                      uint8_t *color, const uint16_t *depth);

#endif
