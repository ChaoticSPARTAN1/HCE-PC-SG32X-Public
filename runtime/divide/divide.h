#ifndef DIVIDE_H
#define DIVIDE_H
#include <stdint.h>
typedef enum {DIVIDE_OK=0,DIVIDE_ARGUMENT,DIVIDE_RANGE,DIVIDE_UNAVAILABLE} DivideStatus;
typedef struct {int32_t quotient,remainder;} DivideResult;
typedef struct {uint32_t hardware,software,rejected,faults;} DivideTelemetry;
DivideStatus divide_unit_domain(int64_t numerator,int32_t positive_divisor);
int divide_unit_init(void);
DivideStatus divide_unit_try(int64_t numerator,int32_t positive_divisor,DivideResult *out);
DivideTelemetry divide_telemetry(void);
/* Same defined-input preconditions as signed C division: denominator != 0 and
   not INT64_MIN / -1. Out-of-domain acceleration always uses exact software. */
int64_t divide_signed(int64_t numerator,int64_t denominator);
uint64_t divide_unsigned(uint64_t numerator,uint64_t denominator);
/* Exact quotient for the caller-checked positive int32 divisor case. */
int64_t divide_positive(int64_t numerator,int32_t positive_divisor);
#endif
