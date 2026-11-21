#include "expand.h"
int bench_expand2(const uint8_t *source,uint32_t source_pixels,volatile uint32_t *destination,uint32_t destination_words,const RasterHooks *hooks)
{
    unsigned y,x;
    if(!source || !destination || source_pixels<160*112 || destination_words<320*224/4 || ((uintptr_t)destination&3))return 0;
    for(y=0;y<112;y++) {
        volatile uint32_t *row=destination+y*160;const uint8_t *input=source+y*160;
        for(x=0;x<80;x++) {
            uint32_t a=input[x*2],b=input[x*2+1],packed=(a<<24)|(a<<16)|(b<<8)|b;
            row[x]=packed;row[x+80]=packed;
        }
        if(hooks && hooks->progress)hooks->progress(hooks->context);
    }
    return 1;
}
int bench_expand4(const uint8_t *source,uint32_t source_pixels,volatile uint32_t *destination,uint32_t destination_words,const RasterHooks *hooks)
{
    unsigned y,x;
    if(!source || !destination || source_pixels<80*56 || destination_words<320*224/4 || ((uintptr_t)destination&3))return 0;
    for(y=0;y<56;y++) {
        volatile uint32_t *row=destination+y*320;const uint8_t *input=source+y*80;
        for(x=0;x<80;x++) {
            uint32_t packed=(uint32_t)input[x]*0x01010101u;
            row[x]=packed;row[x+80]=packed;row[x+160]=packed;row[x+240]=packed;
        }
        if(hooks && hooks->progress)hooks->progress(hooks->context);
    }
    return 1;
}
