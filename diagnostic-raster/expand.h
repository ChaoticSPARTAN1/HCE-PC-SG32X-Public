#ifndef BENCH_EXPAND_H
#define BENCH_EXPAND_H
#include "raster.h"
int bench_expand2(const uint8_t *source,uint32_t source_pixels,volatile uint32_t *destination,uint32_t destination_words,const RasterHooks *hooks);
int bench_expand4(const uint8_t *source,uint32_t source_pixels,volatile uint32_t *destination,uint32_t destination_words,const RasterHooks *hooks);
#endif
