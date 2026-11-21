#include "timer.h"
static uint8_t raw_counter(void)
{
#ifdef BENCH_TIMER_FROZEN
    return 0;
#else
    return *(volatile uint8_t *)0xfffffe81u;
#endif
}
void bench_timer_accumulate(BenchTimer *timer,uint8_t now)
{
    uint8_t delta=(uint8_t)(now-timer->last);
    timer->last=now;timer->ticks+=delta;timer->polls++;
    if(delta>timer->max_delta)timer->max_delta=delta;
}
void bench_timer_poll(void *context)
{bench_timer_accumulate((BenchTimer *)context,raw_counter());}
void bench_timer_begin_epoch(BenchTimer *timer)
{
    /* Loading gaps are not navigation intervals. Keep the hardware running. */
    timer->ticks=0;timer->polls=0;timer->max_delta=0;timer->last=raw_counter();
}
int bench_timer_start(BenchTimer *timer)
{
    volatile uint16_t *control=(volatile uint16_t *)0xfffffe80u;
    volatile uint16_t *reset=(volatile uint16_t *)0xfffffe82u;
    *control=0xa51f; /* Stop before selecting /8192; preserve reserved-one bits. */
    *reset=0x5a1f;   /* RSTE=0, RSTS=0: reset generation disabled. */
    *reset=0xa500;   /* Clear reset overflow flag through its distinct key. */
    *control=0x5a00; /* Reset WTCNT through counter-write key. */
    *(volatile uint16_t *)0xfffffee2u=0; /* No internal timer interrupt priority. */
    *control=0xa53f; /* TME=1, WT/IT=0 interval-only, CKS=7 /8192. */
    timer->ticks=0;timer->polls=0;timer->max_delta=0;timer->last=raw_counter();
    return (*(volatile uint8_t *)0xfffffe80u&0x60)==0x20 &&
           (*(volatile uint8_t *)0xfffffe83u&0x40)==0;
}
void bench_vblank(BenchTimer *timer)
{
    volatile uint16_t *status=(volatile uint16_t *)0x2000410au;
    while(*status&0x8000)bench_timer_poll(timer);
    while(!(*status&0x8000))bench_timer_poll(timer);
    bench_timer_poll(timer);
}
int bench_timer_calibrate(BenchTimer *timer,unsigned ntsc,uint32_t *elapsed)
{
    uint32_t start,expected;unsigned i;
    bench_vblank(timer);start=timer->ticks;
    for(i=0;i<32;i++)bench_vblank(timer);
    *elapsed=timer->ticks-start;
    expected=((ntsc?23011361u:22801467u)/(ntsc?60u:50u))*32u/8192u;
    return *elapsed>expected-expected/10 && *elapsed<expected+expected/10;
}
