#ifndef GAME_RENDER_GRADIENT_DIVIDE_H
#define GAME_RENDER_GRADIENT_DIVIDE_H

#include <stdint.h>
#ifdef GAME_RENDER_GRADIENT_DIVU
#include "divide.h"
#endif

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
#ifdef GAME_RENDER_GRADIENT_DIVU
    /* The normalized area needs the signed divider only below the overflow boundary. */
    reciprocal = normalized == (UINT32_C(1) << 30) ? UINT32_C(1) << 31 :
        (uint32_t)divide_positive(INT64_C(1) << 61, (int32_t)normalized);
#else
    reciprocal = (uint32_t)((UINT64_C(1) << 61) / normalized);
#endif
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
