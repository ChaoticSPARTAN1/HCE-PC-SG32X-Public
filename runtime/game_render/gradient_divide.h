#ifndef GAME_RENDER_GRADIENT_DIVIDE_H
#define GAME_RENDER_GRADIENT_DIVIDE_H

#include <stdint.h>
#if defined(GAME_RENDER_GRADIENT_RECIP)
#include "recip_lut.h"
#elif defined(GAME_RENDER_GRADIENT_DIVU)
#include "divide.h"
#endif

#if defined(GAME_RENDER_GRADIENT_RECIP)
typedef GameRenderRecip32 RenderDivisor;

static inline RenderDivisor render_divisor(uint32_t denominator)
{
    return game_render_recip32_fast(denominator);
}

static inline int64_t render_gradient_divide(int64_t numerator, RenderDivisor divisor)
{
    return game_render_recip32_div_fast(numerator, divisor);
}
#elif defined(GAME_RENDER_GRADIENT_DIVU)
/* Triangle areas are positive int32 values. Keep the exact device fallback. */
typedef int32_t RenderDivisor;

static inline RenderDivisor render_divisor(uint32_t denominator)
{
    return (int32_t)denominator;
}

static inline int64_t render_gradient_divide(int64_t numerator, RenderDivisor area)
{
    return divide_positive(numerator, area);
}
#else
typedef struct {
    uint32_t denominator;
    uint32_t reciprocal;
    unsigned shift;
} RenderDivisor;

static inline RenderDivisor render_divisor(uint32_t denominator)
{
    uint32_t normalized = denominator;
    unsigned shift = 0;
    if (normalized < (UINT32_C(1) << 15)) { normalized <<= 16; shift += 16; }
    if (normalized < (UINT32_C(1) << 23)) { normalized <<= 8; shift += 8; }
    if (normalized < (UINT32_C(1) << 27)) { normalized <<= 4; shift += 4; }
    if (normalized < (UINT32_C(1) << 29)) { normalized <<= 2; shift += 2; }
    if (normalized < (UINT32_C(1) << 30)) { normalized <<= 1; shift++; }
    uint32_t reciprocal;
    reciprocal = (uint32_t)((UINT64_C(1) << 61) / normalized);
    RenderDivisor value = { denominator, reciprocal, shift };
    return value;
}

/* The caller supplies a positive area at most INT32_MAX. The normalized
   reciprocal rounds down. Within the fast domain the omitted contribution
   is below two quotient units. The remainder corrects it exactly. */
static inline int64_t render_gradient_divide(int64_t numerator, RenderDivisor divisor)
{
    const int negative = numerator < 0;
    const uint64_t magnitude = negative ? 0 - (uint64_t)numerator : (uint64_t)numerator;
    if (magnitude >= ((uint64_t)divisor.denominator << 31))
        return numerator / divisor.denominator;
    const uint64_t scaled = magnitude << divisor.shift;
    const uint64_t hi = (uint64_t)(uint32_t)(scaled >> 32) * divisor.reciprocal;
    const uint64_t lo = (uint64_t)(uint32_t)scaled * divisor.reciprocal;
    uint32_t quotient = (uint32_t)((hi + (lo >> 32)) >> 29);
    uint64_t remainder = magnitude - (uint64_t)quotient * divisor.denominator;
    if (remainder >= divisor.denominator) {
        quotient++;
        remainder -= divisor.denominator;
        if (remainder >= divisor.denominator) quotient++;
    }
    return negative ? -(int64_t)quotient : quotient;
}
#endif

#endif
