#include "scene.h"
#include "bvh.h"
#include "scene-config.h"
#include "timer.h"
#include "expand.h"
#include "font.h"
#include "divide.h"
#include "math_test.h"
#include "depth_test.h"
enum { PIXELS=160*112,SAMPLES=8,WORDS=48 };
static struct {uint32_t before;uint8_t pixels[PIXELS];uint32_t after;} color;
static struct {uint32_t before;uint16_t pixels[PIXELS];uint32_t after;} depth;
static volatile uint16_t *const vdp=(volatile uint16_t *)0x20004100u;
static volatile uint16_t *const fb=(volatile uint16_t *)0x24000000u;
static volatile uint16_t *const comm=(volatile uint16_t *)0x20004020u;
static uint32_t completed,record_index;
static void text(unsigned x,unsigned y,const char *message,uint8_t ink)
{
    volatile uint8_t *pixels=(volatile uint8_t *)0x24000200u;
    while(*message){unsigned row,col;unsigned char c=(unsigned char)*message++;for(row=0;row<7;row++)for(col=0;col<5;col++)if(font[c][row]&(16u>>col))pixels[(y+row)*320+x+col]=ink;x+=6;}
}
static void hex(unsigned x,unsigned y,uint32_t n,unsigned digits)
{static const char a[]="0123456789ABCDEF";char value[9];unsigned i;for(i=0;i<digits;i++){value[digits-i-1]=a[n&15];n>>=4;}value[digits]=0;text(x,y,value,253);}
static void packet(BenchTimer *timer,unsigned offset,uint32_t a,uint32_t b,uint32_t c)
{
    while(comm[0])bench_timer_poll(timer);
    *(volatile uint32_t *)(comm+2)=a;*(volatile uint32_t *)(comm+4)=b;*(volatile uint32_t *)(comm+6)=c;
    (void)*(volatile uint32_t *)(comm+6);comm[1]=(uint16_t)offset;comm[0]=1;
    while(comm[0])bench_timer_poll(timer);
}
static void publish(BenchTimer *timer,uint32_t words[WORDS])
{
    unsigned i;uint32_t checksum=0x574c4435;words[0]=checksum;words[1]=record_index;
    for(i=1;i<WORDS-1;i++)checksum^=words[i];
    words[WORDS-1]=checksum;
    for(i=3;i<WORDS;i+=3)packet(timer,record_index*WORDS*4+i*4,words[i],words[i+1],words[i+2]);
    packet(timer,record_index*WORDS*4,words[0],words[1],words[2]);record_index++;
}
static void publish_math(BenchTimer *timer,const MathReport *report)
{
    unsigned i;
    for(i=3;i<24;i+=3)packet(timer,0xd000+i*4,report->words[i],report->words[i+1],report->words[i+2]);
    packet(timer,0xd000,report->words[0],report->words[1],report->words[2]);
}
static uint32_t clock_now(void *context)
{BenchTimer *timer=context;bench_timer_poll(timer);return timer->ticks;}
static unsigned high_water(void)
{volatile uint32_t *p=(volatile uint32_t *)0x0603b000u;while((uintptr_t)p<0x0603f000u && *p==0x51ac7e39u)p++;return (unsigned)(0x0603f000u-(uintptr_t)p);}
static unsigned flip(BenchTimer *timer,unsigned bank)
{bench_vblank(timer);bank^=1;vdp[5]=(uint16_t)bank;while((vdp[5]&1)!=bank)bench_timer_poll(timer);bench_timer_poll(timer);return bank;}
static void line_table(void)
{unsigned y;for(y=0;y<224;y++)fb[y]=(uint16_t)(256+y*160);}
static void stop(BenchTimer *timer,unsigned bank,uint32_t code)
{
    unsigned i;volatile uint32_t *p=(volatile uint32_t *)0x24000200u;line_table();for(i=0;i<17920;i++)p[i]=0xfefefefe;
    text(12,24,"WORLD DIAGNOSTIC FAIL CLOSED",253);hex(12,40,code,8);flip(timer,bank);
    packet(timer,0xffff,0x4641494c,record_index,code);for(;;)bench_timer_poll(timer);
}
void benchmark_main(void)
{
    WorldScene scene;WorldTextures textures;WorldBvh bvh;MathReport math_report;DepthReport depth_report;BenchTimer timer;RasterHooks hooks={bench_timer_poll,&timer};WorldClock clock={clock_now,&timer};unsigned bank=0,ntsc=(vdp[0]&0x8000)!=0;
    unsigned i,resolution,views,camera,mode,case_id=0,sample;uint32_t calibration=0,previous;
    volatile uint16_t *palette=(volatile uint16_t *)0x20004200u;
    palette[253]=0x7fff;palette[254]=0x001f;palette[255]=0;vdp[0]=1;
    if(!bench_timer_start(&timer))stop(&timer,bank,1);
    if(!divide_target_validate(&timer,DIVIDE_ACCELERATION_ENABLED,DIVIDE_CONTROL_BAD,&math_report))stop(&timer,bank,9);
    publish_math(&timer,&math_report);
    if(!depth_target_validate(&timer,DEPTH_CONTROL_BAD,&depth_report))stop(&timer,bank,12);
    for(i=3;i<24;i+=3)packet(&timer,0xd100+i*4,depth_report.words[i],depth_report.words[i+1],depth_report.words[i+2]);
    packet(&timer,0xd100,depth_report.words[0],depth_report.words[1],depth_report.words[2]);
    if(!world_open((const uint8_t *)0x22020000u,WORLD_SCENE_BYTES,&scene))stop(&timer,bank,2);
    if(!world_bvh_open((const uint8_t *)(0x22000000u+WORLD_BVH_ROM_OFFSET),WORLD_BVH_BYTES,&scene,&bvh,&hooks))stop(&timer,bank,8);
#if WORLD_TEXTURE_BYTES
    if(!world_textures_open((const uint8_t *)(0x22000000u+WORLD_TEXTURE_ROM_OFFSET),WORLD_TEXTURE_BYTES,scene.triangles,&textures,&hooks))stop(&timer,bank,7);
    for(i=0;i<textures.palette;i++)palette[i]=world_texture_palette(&textures,i);
#else
    for(i=0;i<scene.palette;i++)palette[i]=world_palette(&scene,i);
#endif
    color.before=color.after=depth.before=depth.after=0x5af1c3e7;
    if(!bench_timer_calibrate(&timer,ntsc,&calibration))stop(&timer,bank,0x02000000u|calibration);
    packet(&timer,0xffff,0x43414c34,calibration,ntsc);line_table();bank=flip(&timer,bank);line_table();previous=timer.ticks;
    for(mode=0;mode<WORLD_QUALITY_MODES;mode++)for(resolution=0;resolution<2;resolution++)for(views=1;views<=2;views++)for(camera=0;camera<2;camera++,case_id++) {
        unsigned width=resolution?160:80,height=(resolution?112:56)/views;
        for(sample=0;sample<SAMPLES+1;sample++) {
            WorldStats stats={0};uint32_t words[WORDS]={0},start,render_end,expand_end,completion;unsigned view,result,first=camera^(sample&1);
            uint32_t fast_before=depth_fast_count,fallback_before=depth_fallback_count;
            DivideTelemetry divide_before=divide_telemetry(),divide_after;
            timer.max_delta=0;timer.polls=0;bench_timer_poll(&timer);start=timer.ticks;
            for(view=0;view<views;view++) {
                result=(unsigned)world_render(&scene,(first+view)&1,width,height,color.pixels+view*width*height,depth.pixels+view*width*height,&stats,&hooks,&clock,
                                             WORLD_TEXTURE_BYTES?&textures:0,mode,&bvh);
                if(result)stop(&timer,bank,0x10000u|result);
            }
            bench_timer_poll(&timer);render_end=timer.ticks;
            divide_after=divide_telemetry();if(divide_after.faults!=divide_before.faults)stop(&timer,bank,10);
            if(color.before!=0x5af1c3e7 || color.after!=0x5af1c3e7 || depth.before!=0x5af1c3e7 || depth.after!=0x5af1c3e7)stop(&timer,bank,3);
            if(width==160)result=(unsigned)bench_expand2(color.pixels,PIXELS,(volatile uint32_t *)0x24000200u,17920,&hooks);
            else result=(unsigned)bench_expand4(color.pixels,PIXELS/4,(volatile uint32_t *)0x24000200u,17920,&hooks);
            if(!result)stop(&timer,bank,4);
            for(i=4;i<28;i++){unsigned x;for(x=4;x<316;x+=2)*(volatile uint16_t *)(0x24000200u+i*320+x)=0xffff;}
            text(8,6,"PARTIAL SOURCE WORLD DIAGNOSTIC",253);
            text(8,17,mode==WORLD_BASE?"BASE PATCHES - NO GAME FPS CLAIM":(mode==WORLD_BAKED?"BAKED APPROX - NO GAME FPS CLAIM":"FLAT SOURCE LIGHT - NO GAME FPS CLAIM"),253);
            text(8,32,"COMPLETE",253);hex(62,32,completed,4);text(104,32,"V",253);hex(116,32,views,1);text(134,32,"CAM",253);hex(158,32,first,1);text(176,32,"CASE",253);hex(206,32,case_id,2);text(230,32,"FB",253);hex(248,32,stats.fallback,3);
            bench_timer_poll(&timer);expand_end=timer.ticks;bank=flip(&timer,bank);completed++;completion=timer.ticks;
            if(timer.max_delta>=192)stop(&timer,bank,5);
            if(sample) {
                words[2]=case_id;words[3]=sample-1;words[4]=width;words[5]=height;words[6]=views;words[7]=first;words[8]=stats.source_triangles;
                words[9]=1|(ntsc?2u:0u)|((*(volatile uint8_t *)0xfffffe92u&1)?4u:0u)|(stats.generation_wraps?8u:0u);
                words[10]=render_end-start;words[11]=expand_end-render_end;words[12]=completion-expand_end;words[13]=completion-previous;
                words[14]=stats.projected;words[15]=stats.empty;words[16]=stats.degenerate;words[17]=stats.raster.covered;words[18]=stats.raster.written;words[19]=stats.unique;
                words[20]=timer.max_delta;words[21]=timer.polls;words[22]=high_water();if(words[22]>=16384)stop(&timer,bank,6);
                words[23]=stats.clear_ticks;words[24]=stats.transform_ticks;words[25]=stats.clip_ticks;words[26]=stats.raster_ticks;
                words[27]=stats.transformed;words[28]=stats.raster.rejected;words[29]=stats.textured;words[30]=mode;words[31]=stats.fallback;
                words[32]=stats.cull_ticks;words[33]=stats.nodes_tested;words[34]=stats.nodes_rejected;words[35]=stats.candidates;words[36]=stats.culled;words[37]=stats.cache_hits;
                words[38]=divide_after.hardware-divide_before.hardware;words[39]=divide_after.software-divide_before.software;words[40]=divide_after.rejected-divide_before.rejected;
                words[41]=divide_after.faults-divide_before.faults;words[42]=DIVIDE_ACCELERATION_ENABLED;words[43]=39;words[44]=depth_fast_count-fast_before;words[45]=depth_fallback_count-fallback_before;words[46]=depth_report.words[2];publish(&timer,words);
            }
            previous=completion;
        }
    }
    packet(&timer,0xffff,0x444f4e45,record_index,completed);for(;;)bench_timer_poll(&timer);
}
