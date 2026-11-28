#include "divide.h"
static DivideTelemetry telemetry;
#if defined(__sh__) && !defined(DIVIDE_FORCE_SOFTWARE)
static unsigned ready;
static int32_t signed_word(uint32_t n)
{return n<=INT32_MAX ? (int32_t)n : -1-(int32_t)(UINT32_MAX-n);}
#endif
DivideStatus divide_unit_domain(int64_t n,int32_t d)
{
    uint32_t high,low,limit_high,limit_low;
    if(d<=0)return DIVIDE_ARGUMENT;
    high=(uint32_t)((uint64_t)n>>32);low=(uint32_t)n;
    limit_high=(uint32_t)d>>1;limit_low=(uint32_t)d<<31;
    if(n<0){high=~high;low=~low;limit_low+=(uint32_t)d-1;}
    return high<limit_high || (high==limit_high && low<limit_low) ? DIVIDE_OK : DIVIDE_RANGE;
}
int divide_unit_init(void)
{
#if defined(__sh__) && !defined(DIVIDE_FORCE_SOFTWARE)
    uint32_t sr;volatile uint32_t *const control=(volatile uint32_t *)0xffffff08u;
    ready=0;__asm__ volatile("stc sr,%0":"=r"(sr));
    if((sr&0xf0u)!=0xf0u)return 0;
    *control=0;ready=(*control&3u)==0;return (int)ready;
#else
    return 0;
#endif
}
#if defined(__sh__) && !defined(DIVIDE_FORCE_SOFTWARE)
__attribute__((always_inline)) static inline DivideStatus device_run(int64_t n,int32_t d,DivideResult *out,unsigned remainder)
{
    {
        /* Each SH-2 core owns a private hardware DIVU at 0xFFFFFF00 and no ISR invokes DIVU,
           so avoid shared SDRAM busy/telemetry writes that race between Master and Slave. */
        volatile uint32_t *const unit=(volatile uint32_t *)0xffffff00u;DivideResult value;uint32_t flags;
        if(!ready)return DIVIDE_UNAVAILABLE;
        unit[2]=0;unit[0]=(uint32_t)d;unit[4]=(uint32_t)((uint64_t)n>>32);unit[5]=(uint32_t)n;
        /* A non-DIVU instruction follows start. The explicit minimum wait also
           makes emulator counters include the documented serial latency. */
        __asm__ volatile(".rept 39\n\tnop\n\t.endr":::"memory");
        value.quotient=signed_word(unit[5]);if(remainder)value.remainder=signed_word(unit[4]);flags=unit[2];
        if(flags&3u){return DIVIDE_UNAVAILABLE;}
        out->quotient=value.quotient;if(remainder)out->remainder=value.remainder;return DIVIDE_OK;
    }
}
#endif
DivideStatus divide_unit_try(int64_t n,int32_t d,DivideResult *out)
{
    DivideStatus domain;
    if(!out)return DIVIDE_ARGUMENT;
    domain=divide_unit_domain(n,d);
    if(domain!=DIVIDE_OK){telemetry.rejected++;return domain;}
#if defined(__sh__) && !defined(DIVIDE_FORCE_SOFTWARE)
    return device_run(n,d,out,1);
#else
    return DIVIDE_UNAVAILABLE;
#endif
}
DivideTelemetry divide_telemetry(void) {return telemetry;}
int64_t divide_positive(int64_t n,int32_t d)
{
#if defined(__sh__) && !defined(DIVIDE_FORCE_SOFTWARE)
    DivideResult result;DivideStatus status=divide_unit_domain(n,d);
    if(status==DIVIDE_OK){if(device_run(n,d,&result,0)==DIVIDE_OK)return result.quotient;}
    else telemetry.rejected++;
#endif
    telemetry.software++;return n/d;
}
int64_t divide_signed(int64_t n,int64_t d)
{
    if(d>0 && d<=INT32_MAX)return divide_positive(n,(int32_t)d);
    telemetry.software++;return n/d;
}
uint64_t divide_unsigned(uint64_t n,uint64_t d)
{
    if(n<=INT64_MAX && d>0 && d<=INT32_MAX)return (uint64_t)divide_positive((int64_t)n,(int32_t)d);
    telemetry.software++;return n/d;
}
