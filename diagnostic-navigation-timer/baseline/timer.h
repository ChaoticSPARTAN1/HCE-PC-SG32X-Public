#ifndef BENCH_TIMER_H
#define BENCH_TIMER_H
#include <stdint.h>
typedef struct {uint32_t ticks,polls,max_delta;uint8_t last;} BenchTimer;
void bench_timer_poll(void *context);
void bench_timer_accumulate(BenchTimer *timer,uint8_t raw);
void bench_timer_begin_epoch(BenchTimer *timer);
int bench_timer_start(BenchTimer *timer);
void bench_vblank(BenchTimer *timer);
int bench_timer_calibrate(BenchTimer *timer,unsigned ntsc,uint32_t *elapsed);
#endif
