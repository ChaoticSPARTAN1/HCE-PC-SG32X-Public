#include "divide.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
static uint32_t state=0xa315782bu;
static uint32_t next(void){state=state*1664525u+1013904223u;return state;}
static int64_t signed64(uint64_t n)
{return n<=INT64_MAX ? (int64_t)n : -1-(int64_t)(UINT64_MAX-n);}
int main(void)
{
    unsigned i,j;static const int32_t divisors[]={1,2,3,31,65535,2147483647};
    DivideResult result={123,456},before=result;assert(!divide_unit_init());
    assert(divide_unit_try(1,0,&result)==DIVIDE_ARGUMENT && !memcmp(&result,&before,sizeof(result)));
    assert(divide_unit_try(1,-1,&result)==DIVIDE_ARGUMENT && !memcmp(&result,&before,sizeof(result)));
    assert(divide_unit_try(1,1,0)==DIVIDE_ARGUMENT);
    for(i=0;i<sizeof(divisors)/sizeof(divisors[0]);i++) {
        int32_t d=divisors[i];int64_t low=(int64_t)INT32_MIN*d-(d-1),high=(int64_t)INT32_MAX*d+(d-1);
        int64_t cases[]={INT64_MIN,low-1,low,low+1,-1,0,1,high-1,high,high+1,INT64_MAX};
        for(j=0;j<sizeof(cases)/sizeof(cases[0]);j++) {
            int64_t n=cases[j],q=n/d;DivideStatus expected=q<INT32_MIN || q>INT32_MAX ? DIVIDE_RANGE : DIVIDE_OK;
            assert(divide_unit_domain(n,d)==expected);
            assert(divide_unit_try(n,d,&result)==(expected==DIVIDE_OK ? DIVIDE_UNAVAILABLE : expected) && !memcmp(&result,&before,sizeof(result)));
            assert(divide_signed(n,d)==q && divide_positive(n,d)==q);
        }
    }
    for(i=0;i<100000;i++) {
        int64_t n=signed64((uint64_t)next()<<32|next());int32_t d=(int32_t)(1u+next()%2147483647u);int64_t q=n/d;
        assert(divide_unit_domain(n,d)==(q<INT32_MIN || q>INT32_MAX ? DIVIDE_RANGE : DIVIDE_OK));
        assert(divide_signed(n,d)==q);
        if(n!=INT64_MIN || d!=1)assert(divide_signed(n,-(int64_t)d)==n/-(int64_t)d);
        assert(divide_unsigned((uint64_t)n,(uint64_t)d)==(uint64_t)n/(uint64_t)d);
    }
    assert(divide_telemetry().hardware==0 && divide_telemetry().faults==0);
    puts("PASS divide: exact signed/unsigned software fallback, 100000 domain comparisons, quotient boundaries, atomic invalid/unavailable output");return 0;
}
