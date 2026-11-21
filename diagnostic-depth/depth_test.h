#ifndef DIAGNOSTIC_DEPTH_TEST_H
#define DIAGNOSTIC_DEPTH_TEST_H
#include <stdint.h>
#include "timer.h"
typedef struct {uint32_t words[24];} DepthReport;
extern uint32_t depth_fast_count,depth_fallback_count;
int depth_target_validate(BenchTimer *timer,unsigned corrupt,DepthReport *report);
#endif
