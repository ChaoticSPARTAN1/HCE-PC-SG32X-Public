#ifndef DEPTH_NORMALIZED_H
#define DEPTH_NORMALIZED_H
#include <stdint.h>
typedef enum { DEPTH_NORMALIZED_OK=0, DEPTH_NORMALIZED_INVALID,
               DEPTH_NORMALIZED_AMBIGUOUS } DepthNormalizedStatus;
typedef struct {
 uint64_t dividend;
 int32_t divisor;
 unsigned uncertainty;
} DepthNormalizedPlan;
/* Valid domain: n,d <= INT32_MAX squared, d > 0. Invalid calls preserve out.
 * Caller computes unsigned floor(plan.dividend / plan.divisor) exactly.
 * No hardware division operation is performed by these pure functions. */
DepthNormalizedStatus depth_normalized_plan(uint64_t n,uint64_t d,DepthNormalizedPlan *out);
/* q must be the exact quotient of the matching plan, uncertainty its bound.
 * An ambiguous result preserves depth and requires the original exact fallback.
 * Quotient range is 0..2^30 inclusive; uncertainty must be either 0 or 2. */
DepthNormalizedStatus depth_normalized_resolve(uint32_t q,unsigned uncertainty,uint16_t *depth);
#endif
