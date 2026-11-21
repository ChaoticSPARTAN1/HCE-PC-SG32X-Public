#ifndef DEPTH_FRACTION_H
#define DEPTH_FRACTION_H
#include <stdint.h>
#define DEPTH_FRACTION_LIMIT UINT64_C(4611686014132420609)
typedef enum { DEPTH_FRACTION_OK=0, DEPTH_FRACTION_INVALID } DepthFractionStatus;
/* Exact legacy Q30-then-rounded depth. Both outputs remain untouched on failure.
 * iterations may be null; otherwise it receives generated binary fraction bits.
 * numerator and denominator must not exceed INT32_MAX squared; denominator > 0.
 * This auxiliary implementation is not integrated into any renderer. */
DepthFractionStatus depth_fraction_exact(uint64_t numerator,uint64_t denominator,
                                       uint16_t *depth,unsigned *iterations);
#endif
