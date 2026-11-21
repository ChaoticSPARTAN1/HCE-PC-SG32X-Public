#ifndef DIVIDE_TARGET_TEST_H
#define DIVIDE_TARGET_TEST_H
#include "timer.h"
typedef struct {uint32_t words[24];} MathReport;
int divide_target_validate(BenchTimer *timer,unsigned hardware,unsigned corrupt,MathReport *report);
#endif
