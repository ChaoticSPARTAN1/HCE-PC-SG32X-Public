#ifndef GAME_RENDER_DEPTH_QUANTIZATION_H
#define GAME_RENDER_DEPTH_QUANTIZATION_H

#include <stdint.h>
#include "divide.h"

static inline uint32_t game_render_depth_bias(int32_t near_z, int32_t far_z)
{
    if (near_z != 256 || far_z < 768) return 0;
    return (uint32_t)divide_positive(INT64_C(1) << 38, far_z - 256);
}

static inline int game_render_quantized_depth(uint32_t bias, int32_t z, uint16_t *depth)
{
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
}

#endif
