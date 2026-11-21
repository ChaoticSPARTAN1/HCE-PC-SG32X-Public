#include "depth_fraction.h"
static uint16_t quantize(uint32_t fraction)
{return (uint16_t)(((uint64_t)fraction*65534u+(UINT32_C(1)<<29))>>30);}
DepthFractionStatus depth_fraction_exact(uint64_t numerator,uint64_t denominator,
                                       uint16_t *depth,unsigned *iterations)
{
 uint32_t lower=0,mask=UINT32_C(1)<<29;uint16_t result=0;unsigned bits=0;
 if(!depth || !denominator || numerator>DEPTH_FRACTION_LIMIT || denominator>DEPTH_FRACTION_LIMIT)
  return DEPTH_FRACTION_INVALID;
 if(numerator>=denominator)result=65534;
 else if(numerator) {
  for(bits=1;bits<=30;bits++,mask>>=1) {
   uint32_t upper;
   numerator*=2;
   if(numerator>=denominator){numerator-=denominator;lower|=mask;}
   if(bits<16)continue;
   result=quantize(lower);
   if(!numerator)break;
   upper=lower+(mask-1u);
   if(result==quantize(upper))break;
  }
 }
 *depth=result;if(iterations)*iterations=bits;
 return DEPTH_FRACTION_OK;
}
