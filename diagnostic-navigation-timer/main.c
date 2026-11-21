#include "scene.h"
#include "bvh.h"
#include "scene-config.h"
#include "timer.h"
#include "expand.h"
#include "input.h"
#include "viewer_camera.h"
#include "navigation_collision.h"
#include "font.h"
enum { PIXELS=160*112,TELEMETRY_WORDS=24 };
static struct {uint32_t before;uint8_t data[PIXELS];uint32_t after;} color;
static struct {uint32_t before;uint16_t data[PIXELS];uint32_t after;} depth;
static volatile uint16_t *const video=(volatile uint16_t *)0x20004100u;
static volatile uint16_t *const framebuffer=(volatile uint16_t *)0x24000000u;
static volatile uint8_t *const pixels=(volatile uint8_t *)0x24000200u;
static volatile uint16_t *const comm=(volatile uint16_t *)0x20004020u;
typedef struct {
 BenchTimer timer;PadReader reader;PadSnapshot input;NavCollision navigation;uint32_t blocked_steps;
 ViewerFlightState flight[2];ViewerFlightRates rates;
 uint32_t ticks_per_second,last_poll,last_sample,max_poll_gap,missed_samples;
 uint32_t texture_events,resolution_events,view_events,texture_total,resolution_total,view_total;
 uint32_t errors,sample_count;uint8_t armed[2],ready;
 uint32_t startup_max_delta,completed,phase,max_gap_phase;
} WalkState;
static WalkState pending;
static void timer_sample(WalkState *w)
{
 uint32_t before=w->timer.max_delta;
 bench_timer_poll(&w->timer);
 if(w->timer.max_delta>before)w->max_gap_phase=w->phase;
}
static void progress(void *opaque)
{
 WalkState *w=opaque;PadSnapshot sample;PadStatus status;uint32_t now,gap,elapsed,dt=0;unsigned p;
 timer_sample(w);now=w->timer.ticks;
 if(!w->ready || now-w->last_poll<w->ticks_per_second/500)return;
 gap=now-w->last_poll;w->last_poll=now;if(gap>w->max_poll_gap)w->max_poll_gap=gap;
 status=pad_mailbox_read(comm,&w->reader,&sample);
 if(status==PAD_SAMPLE_WAIT)return;
 if(status!=PAD_SAMPLE_OK || sample.service_error){w->errors|=1;return;}
 if(w->sample_count) {
  uint16_t delta=(uint16_t)(sample.sequence-w->input.sequence);
  if(delta>2)w->missed_samples+=(delta/2)-1;
  elapsed=now-w->last_sample;
  if(elapsed>w->ticks_per_second){w->errors|=2;return;}
  dt=(elapsed*65536u)/w->ticks_per_second;
 }
 w->last_sample=now;w->input=sample;w->sample_count++;
 for(p=0;p<2;p++) {
  uint16_t held=sample.ports[p].held,pressed=sample.ports[p].pressed;
  ViewerFlightCommand command={0};ViewCamera output;
  if(!sample.ports[p].detected){w->armed[p]=0;continue;}
  if(!w->armed[p]){if(!held)w->armed[p]=1;continue;}
  if(pressed&PAD_A){w->texture_events++;w->texture_total++;}
  if(pressed&PAD_B){w->resolution_events++;w->resolution_total++;}
  if(pressed&PAD_START){w->view_events++;w->view_total++;}
  if(held&PAD_C) {
   command.strafe=(int8_t)(((held&PAD_RIGHT)!=0)-((held&PAD_LEFT)!=0));
   command.pitch=(int8_t)(((held&PAD_UP)!=0)-((held&PAD_DOWN)!=0));
  } else {
   command.forward=(int8_t)(((held&PAD_UP)!=0)-((held&PAD_DOWN)!=0));
   command.yaw=(int8_t)(((held&PAD_RIGHT)!=0)-((held&PAD_LEFT)!=0));
  }
  if(dt) {
   int32_t start[3],end[3];NavCollisionHit hit;unsigned axis;ViewCamera before=w->flight[p].current;
   output=before;
   if((command.forward || command.strafe || command.yaw || command.pitch) && viewer_flight_step(&w->flight[p],&command,&w->rates,dt,&output)!=VIEWER_FLIGHT_OK){w->errors|=4;continue;}
   for(axis=0;axis<3;axis++){start[axis]=before.position[axis];end[axis]=output.position[axis];}
   start[2]-=17695;end[2]-=17695;
   if(command.forward || command.strafe) {
    if(nav_collision_sweep(&w->navigation,start,end,13108,9831,&hit)!=NAV_COLLISION_OK){w->errors|=8;for(axis=0;axis<3;axis++)output.position[axis]=before.position[axis];}
    else if(hit.blocked){w->blocked_steps++;for(axis=0;axis<3;axis++)output.position[axis]=before.position[axis];}
   }
   /* Explicit navigation settling speed: one source unit/second, not CE gravity. */
   for(axis=0;axis<3;axis++)start[axis]=end[axis]=output.position[axis];
   start[2]-=17695;end[2]-=17695+(int32_t)dt;
   if(nav_collision_sweep(&w->navigation,start,end,13108,9831,&hit)!=NAV_COLLISION_OK)w->errors|=8;
   else if(!hit.blocked)output.position[2]-=(int32_t)dt;
   else if(!hit.initial_overlap){int32_t drop=(int32_t)(((uint64_t)dt*hit.fraction_q16)>>16);if(drop>16)output.position[2]-=drop-16;}
   w->flight[p].current=output;
  }
 }
 timer_sample(w);
}
static uint32_t now(void *context)
{WalkState *w=context;progress(w);return w->timer.ticks;}
static void text(unsigned x,unsigned y,const char *message)
{
 while(*message) {
  unsigned row,col;unsigned char c=(unsigned char)*message++;
  for(row=0;row<7;row++)for(col=0;col<5;col++)if(font[c][row]&(16u>>col))pixels[(y+row)*320+x+col]=253;
  x+=6;
  timer_sample(&pending);
 }
}
static void hex(unsigned x,unsigned y,uint32_t value,unsigned digits)
{
 static const char alphabet[]="0123456789ABCDEF";char out[9];unsigned i;
 for(i=0;i<digits;i++){out[digits-i-1]=alphabet[value&15];value>>=4;}out[digits]=0;text(x,y,out);
}
static unsigned high_water(void)
{volatile uint32_t *p=(volatile uint32_t *)0x0603b000u;while((uintptr_t)p<0x0603f000u && *p==0x51ac7e39u){p++;if(!((uintptr_t)p&255u))timer_sample(&pending);}return (unsigned)(0x0603f000u-(uintptr_t)p);}
static void line_table(void)
{unsigned y;for(y=0;y<224;y++){framebuffer[y]=(uint16_t)(256+y*160);if(!(y&15u))timer_sample(&pending);}}
static unsigned flip(unsigned bank)
{
 while(video[5]&0x8000)progress(&pending);
 while(!(video[5]&0x8000))progress(&pending);
 bank^=1;video[5]=(uint16_t)bank;
 while((video[5]&1)!=bank)progress(&pending);
 progress(&pending);return bank;
}
static void telemetry(uint32_t words[TELEMETRY_WORDS])
{
 unsigned i,bit,y,x;uint32_t check=0x57414c4bu;
 for(i=0;i<TELEMETRY_WORDS-1;i++)check^=words[i];
 words[23]=check;
 for(y=200;y<224;y++){for(x=0;x<320;x++)pixels[y*320+x]=255;timer_sample(&pending);}
 for(i=0;i<TELEMETRY_WORDS;i++)for(bit=0;bit<32;bit++) {
  uint8_t ink=(words[i]&(1u<<bit))?253:255;
  x=8+(i%3)*104+bit*3;y=200+(i/3)*3;
  pixels[y*320+x]=pixels[y*320+x+1]=pixels[(y+1)*320+x]=pixels[(y+1)*320+x+1]=ink;
  if(bit==31)timer_sample(&pending);
 }
}
static void fail(unsigned bank,uint32_t code)
{
 uint32_t startup=pending.startup_max_delta,runtime=pending.timer.max_delta;
 uint32_t frames=pending.completed,hz=pending.ticks_per_second,phase=pending.max_gap_phase;
 uint32_t words[TELEMETRY_WORDS]={0};unsigned i;
 pending.ready=0;line_table();for(i=0;i<320*224;i++){pixels[i]=254;if(!(i&255u))timer_sample(&pending);}
 text(8,20,"NAVIGATION FAIL CLOSED");hex(8,34,code,8);
 text(8,50,"BUILD 016 - VALUES HEX");
 text(8,66,"FRAMES");hex(104,66,frames,8);
 text(8,82,"STARTUP GAP");hex(104,82,startup,8);
 text(8,98,"RUNTIME GAP");hex(104,98,runtime,8);
 text(8,114,"TIMER HZ");hex(104,114,hz,8);
 text(8,130,"GAP PHASE");hex(104,130,phase,8);
 words[0]=0x4641494cu;words[1]=code;words[2]=frames;words[3]=startup;
 words[4]=runtime;words[5]=hz;words[6]=phase;telemetry(words);flip(bank);
 comm[7]=(uint16_t)(0xf000u|(code&0xfffu));for(;;)progress(&pending);
}
void benchmark_main(void)
{
 WorldScene scene;WorldTextures textures;WorldBvh bvh;RasterHooks hooks={progress,&pending};WorldClock clock={now,&pending};
 unsigned bank=0,ntsc=(video[0]&0x8000)!=0,i,mode=WORLD_BASE,resolution=0,views=1;
 uint32_t calibration=0,completed=0,last_complete=0,last_interval=0;
 volatile uint16_t *palette=(volatile uint16_t *)0x20004200u;
 palette[253]=0x7fff;palette[254]=0x001f;palette[255]=0;video[0]=1;
 comm[7]=0x1357;
 pending.phase=1;
 if(!bench_timer_start(&pending.timer))fail(bank,1);
 if(!world_open((const uint8_t *)0x22020000u,WORLD_SCENE_BYTES,&scene))fail(bank,2);
 if(!world_bvh_open((const uint8_t *)(0x22000000u+WORLD_BVH_ROM_OFFSET),WORLD_BVH_BYTES,&scene,&bvh,&hooks))fail(bank,3);
 if(!world_textures_open((const uint8_t *)(0x22000000u+WORLD_TEXTURE_ROM_OFFSET),WORLD_TEXTURE_BYTES,scene.triangles,&textures,&hooks))fail(bank,4);
 for(i=0;i<textures.palette;i++)palette[i]=world_texture_palette(&textures,i);
 if(nav_collision_open((const uint8_t *)(0x22000000u+NAV_PACKET_OFFSET),NAV_PACKET_BYTES,&pending.navigation)!=NAV_COLLISION_OK)fail(bank,10);
 if(!bench_timer_calibrate(&pending.timer,ntsc,&calibration))fail(bank,5);
 pending.ticks_per_second=(calibration*(ntsc?60u:50u)+16)/32;
 pending.rates.linear_q16_per_second=2*65536;
 pending.rates.angular_turn32_per_second=536870912;
 pending.rates.pitch_limit_turn32=954437177;
 for(i=0;i<2;i++) {
  ViewCamera initial;
  if(!world_camera(&scene,1-i,&initial) || viewer_flight_initialize(&initial,&pending.flight[i])!=VIEWER_FLIGHT_OK)fail(bank,6);
  {int32_t center[3]={initial.position[0],initial.position[1],initial.position[2]-17695};NavCollisionHit hit;
   if(nav_collision_sweep(&pending.navigation,center,center,13108,9831,&hit)!=NAV_COLLISION_OK || hit.blocked)fail(bank,11);}
 }
 timer_sample(&pending);
#ifdef NAV_TEST_STARTUP_GAP
 pending.timer.max_delta=NAV_TEST_STARTUP_GAP;
#endif
 pending.startup_max_delta=pending.timer.max_delta;
#ifndef NAV_TEST_SKIP_EPOCH
 bench_timer_begin_epoch(&pending.timer);pending.max_gap_phase=0;
#endif
 pending.last_poll=pending.last_sample=pending.timer.ticks;pending.ready=1;pending.phase=2;
 color.before=color.after=depth.before=depth.after=0x5af1c3e7;
 line_table();bank=flip(bank);line_table();last_complete=pending.timer.ticks;
 for(;;) {
  ViewCamera cameras[2];uint32_t yaw[2];int32_t pitch[2];PadSnapshot input;
  uint32_t words[TELEMETRY_WORDS]={0};unsigned width,height,result,view;
  WorldStats stats={0};
  progress(&pending);
  mode=(mode+pending.texture_events%3)%3;pending.texture_events=0;
  resolution^=pending.resolution_events&1;pending.resolution_events=0;
  if(pending.view_events&1)views=3-views;
  pending.view_events=0;
  for(i=0;i<2;i++){cameras[i]=pending.flight[i].current;yaw[i]=pending.flight[i].yaw_turn32;pitch[i]=pending.flight[i].pitch_turn32;}
  input=pending.input;width=resolution?160:80;height=(resolution?112:56)/views;
  /* Only these immutable local camera/quality snapshots enter this image. */
  pending.phase=3;
  for(view=0;view<views;view++) {
   result=(unsigned)world_render(&scene,&cameras[view],width,height,color.data+view*width*height,
     depth.data+view*width*height,&stats,&hooks,&clock,&textures,mode,&bvh);
   if(result)fail(bank,0x100u|result);
  }
  if(color.before!=0x5af1c3e7 || color.after!=0x5af1c3e7 || depth.before!=0x5af1c3e7 || depth.after!=0x5af1c3e7)fail(bank,7);
  pending.phase=4;
  result=(unsigned)(width==160 ? bench_expand2(color.data,PIXELS,(volatile uint32_t *)0x24000200u,17920,&hooks) :
                                 bench_expand4(color.data,PIXELS/4,(volatile uint32_t *)0x24000200u,17920,&hooks));
  if(!result)fail(bank,8);
  pending.phase=5;
  for(i=4;i<44;i++){unsigned x;for(x=4;x<316;x+=2)*(volatile uint16_t *)(0x24000200u+i*320+x)=0xffff;timer_sample(&pending);}
  text(8,6,"FIRST PERSON NAVIGATION PROTOTYPE");
  text(8,17,"PAD MOVE TURN - C STRAFE LOOK");
  text(8,28,"A TEXTURE B SIZE START VIEWS");
  text(8,60,"BSP GUARD");hex(68,60,pending.blocked_steps,4);
  text(8,48,"FRAME");hex(44,48,completed+1,4);text(80,48,"MODE");hex(110,48,mode,1);text(128,48,"SIZE");hex(158,48,width,2);text(182,48,"VIEWS");hex(218,48,views,1);
  words[0]=0x57414c4b;words[1]=completed+1;words[2]=input.sequence;
  words[3]=mode|(resolution<<4)|(views<<8)|((uint32_t)input.ports[0].detected<<24)|((uint32_t)input.ports[1].detected<<16);
  for(i=0;i<3;i++){words[4+i]=(uint32_t)cameras[0].position[i];words[9+i]=(uint32_t)cameras[1].position[i];}
  words[7]=yaw[0];words[8]=(uint32_t)pitch[0];words[12]=yaw[1];words[13]=(uint32_t)pitch[1];
  words[14]=pending.texture_total;words[15]=pending.resolution_total;words[16]=pending.view_total;
  pending.phase=6;
  if(high_water()>=16384)fail(bank,12);
  words[17]=pending.max_poll_gap|(high_water()<<16);words[18]=pending.missed_samples;words[19]=last_interval;
  words[20]=pending.ticks_per_second;words[21]=pending.errors;words[22]=scene.triangles|((pending.blocked_steps>65535?65535:pending.blocked_steps)<<16);
  /* Framebuffer-safe crosshair at each independent view center. */
  for(view=0;view<views;view++){unsigned cy=(224/views)*view+112/views,x;for(x=155;x<=165;x++)pixels[cy*320+x]=253;for(x=cy-5;x<=cy+5;x++)pixels[x*320+160]=253;}
  pending.phase=7;telemetry(words);pending.phase=8;bank=flip(bank);completed++;pending.completed=completed;comm[7]=(uint16_t)completed;
  last_interval=pending.timer.ticks-last_complete;last_complete=pending.timer.ticks;
#ifdef NAV_TEST_RUNTIME_GAP
  pending.timer.max_delta=NAV_TEST_RUNTIME_GAP;pending.max_gap_phase=8;
#endif
  if(pending.timer.max_delta>=192)fail(bank,9);
 }
}
