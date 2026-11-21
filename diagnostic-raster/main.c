#include <stdint.h>
#include "raster.h"
#include "timer.h"
#include "expand.h"
#include "font.h"

enum { MAX_PIXELS=160*112, SAMPLES=12, CASES=48, WORDS=24 };
static uint8_t color[MAX_PIXELS];
static uint16_t depth[MAX_PIXELS];
static uint8_t pattern[32*32];
static volatile uint16_t *const vdp=(volatile uint16_t *)0x20004100u;
static volatile uint16_t *const fb=(volatile uint16_t *)0x24000000u;
static volatile uint16_t *const comm=(volatile uint16_t *)0x20004020u;
static const uint16_t palette[16]={0,0x0800,0x1800,0x2842,0x2108,0x7fff,0x7fe0,0x03ff,
                                  0x001f,0x03e0,0x7c00,0x03ff,0x7fe0,0x7c1f,0x4210,0x7fff};
static uint32_t completed,record_index;

static void text(unsigned x,unsigned y,const char *message,uint8_t ink)
{
    volatile uint8_t *pixels=(volatile uint8_t *)0x24000200u;
    while(*message) {
        unsigned row,col;unsigned char letter=(unsigned char)*message++;
        for(row=0;row<7;row++)for(col=0;col<5;col++)if(font[letter][row]&(16u>>col))pixels[(y+row)*320+x+col]=ink;
        x+=6;
    }
}
static void hexadecimal(unsigned x,unsigned y,uint32_t number,unsigned digits)
{
    static const char alphabet[]="0123456789ABCDEF";char value[9];unsigned i;
    for(i=0;i<digits;i++){value[digits-i-1]=alphabet[number&15];number>>=4;}value[digits]=0;text(x,y,value,5);
}
static void packet(BenchTimer *timer,unsigned offset,uint32_t a,uint32_t b,uint32_t c)
{
    while(comm[0])bench_timer_poll(timer);
    *(volatile uint32_t *)(comm+2)=a;*(volatile uint32_t *)(comm+4)=b;*(volatile uint32_t *)(comm+6)=c;
    (void)*(volatile uint32_t *)(comm+6); /* Complete MMIO writes before publication. */
    comm[1]=(uint16_t)offset;comm[0]=1;
    while(comm[0])bench_timer_poll(timer);
}
static void publish(BenchTimer *timer,uint32_t words[WORDS])
{
    unsigned i;uint32_t checksum=0x52535434u;
    words[0]=0x52535434u;words[1]=record_index;
    for(i=1;i<23;i++)checksum^=words[i];
    words[23]=checksum;
    for(i=3;i<WORDS;i+=3)packet(timer,record_index*96+i*4,words[i],words[i+1],words[i+2]);
    packet(timer,record_index*96,words[0],words[1],words[2]);record_index++;
}
static unsigned stack_high_water(void)
{
    volatile uint32_t *p=(volatile uint32_t *)0x0603d000u;
    while((uintptr_t)p<0x0603f000u && *p==0x51ac7e39u)p++;
    return (unsigned)(0x0603f000u-(uintptr_t)p);
}
static unsigned flip(BenchTimer *timer,unsigned bank)
{
    bench_vblank(timer);bank^=1;vdp[5]=(uint16_t)bank;
    while((vdp[5]&1)!=bank)bench_timer_poll(timer);
    bench_timer_poll(timer);return bank;
}
static void line_table(void)
{unsigned y;for(y=0;y<224;y++)fb[y]=(uint16_t)(256+y*160);}
static int expand(BenchTimer *timer,unsigned width,unsigned total_height,unsigned case_id,unsigned mode,unsigned views,unsigned count)
{
    unsigned y,x;RasterHooks hooks={bench_timer_poll,timer};
    volatile uint32_t *destination=(volatile uint32_t *)0x24000200u;
    if(width==160) {if(!bench_expand2(color,width*total_height,destination,17920,&hooks))return 0;}
    else if(!bench_expand4(color,width*total_height,destination,17920,&hooks))return 0;
    for(y=4;y<34;y++)for(x=4;x<316;x+=2) {
        volatile uint16_t *at=(volatile uint16_t *)(0x24000200u+y*320+x);*at=0x0101;
    }
    text(8,6,"32X RASTER BENCH - DIAGNOSTIC ONLY",6);
    text(8,17,mode==0 ? "FLAT" : (mode==1 ? "AFFINE" : "PERSPECTIVE16"),5);
    text(104,17,"V",5);hexadecimal(116,17,views,1);
    text(134,17,"N",5);hexadecimal(146,17,count,2);
    text(176,17,"CASE",5);hexadecimal(206,17,case_id,2);
    text(8,27,"COMPLETE",14);hexadecimal(62,27,completed,4);
    text(104,27,"WDT8192 - NO GAME FPS CLAIM",14);
    bench_timer_poll(timer);
    return 1;
}
static RasterVertex vertex(int x,int y,int u,int v,int q,unsigned z)
{RasterVertex r={x*16,y*16,u*65536,v*65536,q,(uint16_t)z};return r;}
static RasterStatus draw_scene(RasterSurface *s,unsigned count,unsigned mode,unsigned phase,RasterStats *stats,const RasterHooks *hooks)
{
    RasterTexture texture={pattern,32,32,1,1024};unsigned i;
    for(i=0;i<count;i++) {
        unsigned tile=(i/2)&3,layer=i/8;int w=s->width/2,h=s->height/2;
        int x=(int)(tile&1)*w+(int)(phase&3)-2,y=(int)(tile>>1)*h;
        unsigned z=(layer&1) ? 50000 : 50000-layer*2000;
        int u=(int)(phase&15),v=(int)((phase>>1)&15);RasterVertex tri[3];RasterStatus result;
        if(!(i&1)) {
            tri[0]=vertex(x,y,u,v,65536,z);tri[1]=vertex(x+w,y,u+32,v,16384,z);tri[2]=vertex(x,y+h,u,v+32,65536,z);
        } else {
            tri[0]=vertex(x+w,y,u+32,v,16384,z);tri[1]=vertex(x+w,y+h,u+32,v+32,16384,z);tri[2]=vertex(x,y+h,u,v+32,65536,z);
        }
        result=raster_triangle(s,tri,mode,(uint8_t)(6+tile),&texture,stats,hooks);
        if(result!=RASTER_OK)return result;
    }
    return RASTER_OK;
}
static void stop(BenchTimer *timer,unsigned bank,uint32_t code)
{
    unsigned y,x;volatile uint16_t *pixels=(volatile uint16_t *)0x24000200u;
    line_table();for(y=0;y<224;y++)for(x=0;x<160;x++)*pixels++=0x0808;
    text(16,24,"BENCHMARK FAIL CLOSED",5);text(16,40,"TIMER OR RASTER GUARD",5);hexadecimal(16,56,code,8);
    flip(timer,bank);packet(timer,0xffff,0x4641494cu,record_index,code);for(;;)bench_timer_poll(timer);
}
static int framebuffer_access_check(void)
{
    volatile uint32_t *normal=(volatile uint32_t *)0x2401f000u;
    volatile uint32_t *overwrite=(volatile uint32_t *)0x2403f000u;
    normal[0]=0x11223344;normal[0]=0;
    if(normal[0]!=0)return 0;
    normal[1]=0x11223344;overwrite[1]=0x00550066;
    if(normal[1]!=0x11553366)return 0;
    normal[2]=0x11223344;*(volatile uint8_t *)(normal+2)=0;
    return normal[2]==0x11223344;
}
void benchmark_main(void)
{
    BenchTimer timer;RasterHooks hooks={bench_timer_poll,&timer};
    unsigned bank=0,ntsc=(vdp[0]&0x8000)!=0,case_id=0,resolution,views,mode,load,sample,i;
    uint32_t calibrated=0,previous_complete;volatile uint16_t *colors=(volatile uint16_t *)0x20004200u;
    static const unsigned loads[4]={0,8,32,96};
    for(i=0;i<16;i++)colors[i]=palette[i];
    for(i=0;i<1024;i++)pattern[i]=((i/32/4)^(i%32/4))&1 ? 0 : (uint8_t)(6+((i/32+i)%8));
    vdp[0]=1;
    if(!bench_timer_start(&timer))stop(&timer,bank,1);
    if(!framebuffer_access_check())stop(&timer,bank,7);
    if(!bench_timer_calibrate(&timer,ntsc,&calibrated))stop(&timer,bank,0x02000000u|calibrated);
    packet(&timer,0xffff,0x43414c34u,calibrated,ntsc);
    line_table();bank=flip(&timer,bank);line_table();previous_complete=timer.ticks;
    for(resolution=0;resolution<2;resolution++)for(views=1;views<=2;views++)for(mode=0;mode<3;mode++)for(load=0;load<4;load++,case_id++) {
        unsigned width=resolution ? 160 : 80,total_height=resolution ? 112 : 56,height=total_height/views;
        for(sample=0;sample<SAMPLES+2;sample++) {
            RasterStats stats={0};uint32_t words[WORDS]={0},start,after_clear,after_raster,after_expand,completion,unique=0;
            unsigned view;RasterSurface surface={color,depth,(uint16_t)width,(uint16_t)height,(uint16_t)width,
                                                0,0,(uint16_t)width,(uint16_t)height,width*height};
            timer.polls=0;timer.max_delta=0;bench_timer_poll(&timer);start=timer.ticks;
            for(view=0;view<views;view++) {
                surface.color=color+view*width*height;surface.depth=depth+view*width*height;
                if(raster_clear(&surface,1,&hooks)!=RASTER_OK)stop(&timer,bank,3);
            }
            bench_timer_poll(&timer);after_clear=timer.ticks;
            for(view=0;view<views;view++) {
                surface.color=color+view*width*height;surface.depth=depth+view*width*height;
                if(draw_scene(&surface,loads[load],mode,completed+view*3,&stats,&hooks)!=RASTER_OK)stop(&timer,bank,4);
            }
            bench_timer_poll(&timer);after_raster=timer.ticks;
            for(i=0;i<width*total_height;i++){if(depth[i]!=65535)unique++;if(!(i&255))bench_timer_poll(&timer);}
            if(!expand(&timer,width,total_height,case_id,mode,views,loads[load]))stop(&timer,bank,8);
            after_expand=timer.ticks;
            bank=flip(&timer,bank);completed++;
            completion=timer.ticks;
            if(timer.max_delta>=192)stop(&timer,bank,5);
            if(sample>=2) {
                words[2]=case_id;words[3]=sample-2;words[4]=width;words[5]=height;words[6]=views;words[7]=mode;words[8]=loads[load];
                words[9]=1|(ntsc?2u:0u)|((*(volatile uint8_t *)0xfffffe92u&1)?4u:0u);words[10]=after_clear-start;words[11]=after_raster-after_clear;
                words[12]=after_expand-after_raster;words[13]=timer.ticks-previous_complete;
                words[14]=stats.tested;words[15]=stats.covered;words[16]=stats.depth_rejected;words[17]=stats.masked;
                words[18]=stats.written;words[19]=unique;words[20]=timer.max_delta;words[21]=timer.polls;
                words[22]=stack_high_water();
                if(words[22]>=8192)stop(&timer,bank,6);
                publish(&timer,words);
            }
            previous_complete=completion;
        }
    }
    packet(&timer,0xffff,0x444f4e45u,record_index,completed);
    for(;;)bench_timer_poll(&timer);
}
