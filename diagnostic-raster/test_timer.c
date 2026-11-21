#include "timer.h"
#include <assert.h>
#include <stdio.h>
int main(void)
{
    BenchTimer timer={0,0,0,240};unsigned i;uint8_t raw=240;
    for(i=0;i<500;i++){raw=(uint8_t)(raw+53);bench_timer_accumulate(&timer,raw);}
    assert(timer.ticks==26500 && timer.polls==500 && timer.max_delta==53);
    /* A missed complete wrap is unknowable from an eight-bit counter alone. */
    raw=(uint8_t)(raw+300);bench_timer_accumulate(&timer,raw);
    assert(timer.ticks==26544);
    puts("PASS timer: 103 accumulated wraps with bounded samples; missed-wrap limitation explicit");return 0;
}
