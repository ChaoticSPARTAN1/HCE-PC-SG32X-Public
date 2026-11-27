#ifndef GAME_RENDER_DEPTH_QUANTIZATION_H
#define GAME_RENDER_DEPTH_QUANTIZATION_H

#include <stdint.h>
#ifdef GAME_RENDER_RECIP_LUT
#include "recip_lut.h"
#else
#include "divide.h"
#endif

static inline uint32_t game_render_depth_bias(int32_t near_z, int32_t far_z)
{
    if (near_z != 256 || far_z < 768) return 0;
#ifdef GAME_RENDER_RECIP_LUT
    return (uint32_t)game_render_div_i64_u32(INT64_C(1) << 38, (uint32_t)(far_z - 256));
#else
    return (uint32_t)divide_positive(INT64_C(1) << 38, far_z - 256);
#endif
}

#ifdef GAME_RENDER_RECIP_LUT
static inline int game_render_quantized_depth_recip(uint32_t bias, GameRenderRecip32 inv_z, uint16_t *depth)
{
    const uint32_t one = UINT32_C(1) << 30;
    if (!bias) return 0;
    int64_t dividend = ((int64_t)(one + bias) << 8) - 1;
    uint32_t upper = (uint32_t)game_render_recip32_div(dividend, inv_z) + 1u - bias;
    uint64_t weighted = (uint64_t)(one - upper) * 65534u + one / 2;
    if (upper && ((uint32_t)weighted & (one - 1u)) >= one - 65534u) return 0;
    *depth = (uint16_t)(weighted >> 30);
    return 1;
}
#endif

static inline int game_render_quantized_depth(uint32_t bias, int32_t z, uint16_t *depth)
{
#ifdef GAME_RENDER_RECIP_LUT
    return game_render_quantized_depth_recip(bias, game_render_recip32((uint32_t)z), depth);
#else
    const uint32_t one = UINT32_C(1) << 30;
    if (!bias) return 0;

    /* Let B = 2^30 * near / (far - near). The exact complement before
       rounding is (2^30 + B) * near / z - B. Replacing B by its floor
       increases that value by less than one for near <= z <= far. */
    int64_t dividend = ((int64_t)(one + bias) << 8) - 1;
    uint32_t upper = (uint32_t)divide_positive(dividend, z) + 1u - bias;
    uint64_t weighted = (uint64_t)(one - upper) * 65534u + one / 2;

    /* Both possible Q30 complements must round to the same 16-bit depth. */
    if (upper && ((uint32_t)weighted & (one - 1u)) >= one - 65534u) return 0;
    *depth = (uint16_t)(weighted >> 30);
    return 1;
#endif
}

#endif
