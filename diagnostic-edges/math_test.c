#include "math_test.h"
#include "divide.h"
typedef struct {int64_t numerator;int32_t divisor;} Vector;
static Vector vectors[256];
static uint32_t seed=0x39b1d5u;
static uint32_t next(void){seed=seed*1664525u+1013904223u;return seed;}
static int32_t signed32(uint32_t n){return n<=INT32_MAX ? (int32_t)n : -1-(int32_t)(UINT32_MAX-n);}
static int64_t signed64(uint64_t n){return n<=INT64_MAX ? (int64_t)n : -1-(int64_t)(UINT64_MAX-n);}
static uint32_t mix(uint32_t hash,int64_t value)
{return (hash^(uint32_t)value^(uint32_t)((uint64_t)value>>32))*16777619u;}
__attribute__((noinline)) static int64_t software_quotient(int64_t n,int32_t d) {return n/d;}
static int check(int64_t n,int32_t d,unsigned hardware,unsigned corrupt,MathReport *report)
{
    int64_t expected=software_quotient(n,d),remainder=n%d;DivideResult result={0x12345678,0x76543210};
    DivideStatus domain=expected<INT32_MIN || expected>INT32_MAX ? DIVIDE_RANGE : DIVIDE_OK;
    DivideStatus status=divide_unit_try(n,d,&result);uint32_t *r=report->words;
    if(divide_unit_domain(n,d)!=domain)return 0;
    if(domain==DIVIDE_RANGE) {
        if(status!=DIVIDE_RANGE || result.quotient!=0x12345678 || result.remainder!=0x76543210)return 0;
        r[4]++;
    } else if(hardware) {
        if(status!=DIVIDE_OK || result.quotient!=expected || result.remainder!=remainder)return 0;
        r[3]++;
    } else if(status!=DIVIDE_UNAVAILABLE || result.quotient!=0x12345678 || result.remainder!=0x76543210)return 0;
    if(corrupt && r[2]==7)expected^=1;
    if(divide_signed(n,d)!=expected)return 0;
    if(divide_unsigned((uint64_t)n,(uint32_t)d)!=(uint64_t)n/(uint32_t)d)return 0;
    r[5]=mix(r[5],expected);r[2]++;return 1;
}
int divide_target_validate(BenchTimer *timer,unsigned hardware,unsigned corrupt,MathReport *report)
{
    static const int32_t divisors[]={1,2,3,31,65535,2147483647};unsigned i,j;uint32_t start,fast_hash=2166136261u,slow_hash=fast_hash;
    uint32_t *r=report->words;DivideResult untouched={123,456};DivideTelemetry telemetry;
    for(i=0;i<24;i++)r[i]=0;
    r[0]=0x44495639;r[1]=1;r[5]=2166136261u;r[6]=hardware;r[7]=39;r[10]=2048;
    if(hardware && !divide_unit_init())return 0;
    if(divide_unit_try(1,0,&untouched)!=DIVIDE_ARGUMENT || divide_unit_try(1,-1,&untouched)!=DIVIDE_ARGUMENT ||
       divide_unit_try(1,1,0)!=DIVIDE_ARGUMENT || untouched.quotient!=123 || untouched.remainder!=456)return 0;
    r[13]=3;
    for(i=0;i<6;i++) {
        int32_t d=divisors[i];int64_t low=(int64_t)INT32_MIN*d-(d-1),high=(int64_t)INT32_MAX*d+(d-1);
        int64_t cases[]={INT64_MIN,low-1,low,low+1,-1,0,1,high-1,high,high+1,INT64_MAX};
        for(j=0;j<11;j++){if(!check(cases[j],d,hardware,corrupt,report))return 0;bench_timer_poll(timer);}
    }
    for(i=0;i<256;i++) {
        int32_t q=signed32(next()),d=(int32_t)(1u+next()%2147483647u),rem=(int32_t)(next()%(uint32_t)d);
        vectors[i].numerator=(int64_t)q*d+(q<0 ? -(int64_t)rem : rem);vectors[i].divisor=d;
        bench_timer_poll(timer);
    }
    for(i=0;i<4096;i++) {
        int64_t n;int32_t d;
        if(i<2048){n=vectors[i&255].numerator;d=vectors[i&255].divisor;}
        else{n=signed64((uint64_t)next()<<32|next());d=(int32_t)(1u+next()%2147483647u);}
        if(!check(n,d,hardware,corrupt,report))return 0;
        bench_timer_poll(timer);
    }
    bench_timer_poll(timer);start=timer->ticks;
    for(i=0;i<2048;i++){fast_hash=mix(fast_hash,divide_signed(vectors[i&255].numerator,vectors[i&255].divisor));bench_timer_poll(timer);}
    r[8]=timer->ticks-start;start=timer->ticks;
    for(i=0;i<2048;i++){slow_hash=mix(slow_hash,software_quotient(vectors[i&255].numerator,vectors[i&255].divisor));bench_timer_poll(timer);}
    r[9]=timer->ticks-start;r[11]=fast_hash;r[12]=slow_hash;
    telemetry=divide_telemetry();r[14]=telemetry.hardware;r[15]=telemetry.software;r[16]=telemetry.faults;r[17]=timer->max_delta;
    r[23]=r[0];for(i=1;i<23;i++)r[23]^=r[i];
    return fast_hash==slow_hash && !telemetry.faults && (!hardware || telemetry.hardware>4096);
}
