#include "expand.h"
#include <assert.h>
#include <stdio.h>
static uint8_t source[160*112];
static uint32_t output[320*224/4+2];
int main(void)
{
    unsigned i,scale,y,x;
    for(i=0;i<sizeof(source);i++)source[i]=(uint8_t)(i*13+i/37);
    for(scale=2;scale<=4;scale+=2) {
        unsigned width=320/scale;output[0]=output[17921]=0x13579bdf;
        assert(scale==2 ? bench_expand2(source,sizeof(source),output+1,17920,0) : bench_expand4(source,sizeof(source),output+1,17920,0));
        for(y=0;y<224;y++)for(x=0;x<320;x+=4) {
            uint32_t expected=0;unsigned j;
            for(j=0;j<4;j++)expected=(expected<<8)|source[(y/scale)*width+(x+j)/scale];
            assert(output[1+y*80+x/4]==expected);
        }
        assert(output[0]==0x13579bdf && output[17921]==0x13579bdf);
    }
    assert(!bench_expand2(source,1,output+1,17920,0));
    assert(!bench_expand4(source,sizeof(source),output+1,1,0));
    puts("PASS expansion: pixel-exact packed 2x/4x output across all byte values, capacity/alignment guards");return 0;
}
