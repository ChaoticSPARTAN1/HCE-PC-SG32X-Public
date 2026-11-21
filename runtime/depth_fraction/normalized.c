#include "normalized.h"
#define LIMIT UINT64_C(4611686014132420609)
#define SCALE (UINT32_C(1)<<30)
static unsigned bit_length(uint32_t value)
{
 unsigned bits=1;
 if(value>=UINT32_C(65536)){value>>=16;bits+=16;}
 if(value>=256u){value>>=8;bits+=8;}
 if(value>=16u){value>>=4;bits+=4;}
 if(value>=4u){value>>=2;bits+=2;}
 if(value>=2u)bits++;
 return bits;
}
/* The caller bounds shift to 1..32 and the result to 30 bits. Each branch
 * uses constant word shifts, avoiding SH2 variable-shift runtime helpers. */
static uint32_t shifted(uint64_t value,unsigned shift)
{
 uint32_t hi=(uint32_t)(value>>32),lo=(uint32_t)value;
 if(shift==32)return hi;
#define STEP(B) if(shift&(B)){lo=(lo>>(B))|(hi<<(32-(B)));hi>>=(B);}
 STEP(16) STEP(8) STEP(4) STEP(2) STEP(1)
#undef STEP
 return lo;
}
static uint16_t quantize(uint32_t q)
{return (uint16_t)(((uint64_t)q*65534u+(UINT32_C(1)<<29))>>30);}
DepthNormalizedStatus depth_normalized_plan(uint64_t n,uint64_t d,DepthNormalizedPlan *out)
{
 DepthNormalizedPlan plan;uint32_t high;unsigned bits,shift;
 if(!out || !d || n>LIMIT || d>LIMIT)return DEPTH_NORMALIZED_INVALID;
 plan.uncertainty=0;plan.divisor=1;plan.dividend=0;
 if(n>=d)plan.dividend=SCALE;
 else if(n) {
  high=(uint32_t)(d>>32);
  bits=high ? 32+bit_length(high) : bit_length((uint32_t)d);
  shift=bits>30 ? bits-30 : 0;
  if(shift) {
   plan.dividend=(uint64_t)shifted(n,shift)<<30;
   plan.divisor=(int32_t)shifted(d,shift);plan.uncertainty=2;
  } else {plan.dividend=n<<30;plan.divisor=(int32_t)d;}
 }
 *out=plan;return DEPTH_NORMALIZED_OK;
}
DepthNormalizedStatus depth_normalized_resolve(uint32_t q,unsigned uncertainty,uint16_t *depth)
{
 uint32_t lower,upper;uint16_t result;
 if(!depth || q>SCALE || (uncertainty!=0 && uncertainty!=2))return DEPTH_NORMALIZED_INVALID;
 if(!uncertainty){*depth=quantize(q);return DEPTH_NORMALIZED_OK;}
 lower=q>2 ? q-2 : 0;upper=q<SCALE-3 ? q+2 : SCALE-1;
 result=quantize(lower);
 if(result!=quantize(upper))return DEPTH_NORMALIZED_AMBIGUOUS;
 *depth=result;return DEPTH_NORMALIZED_OK;
}
