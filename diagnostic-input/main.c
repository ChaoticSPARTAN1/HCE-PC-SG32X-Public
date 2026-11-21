#include <stdint.h>
#include "input.h"
#include "font.h"
#ifndef INPUT_OVERRIDE_0
#define INPUT_OVERRIDE_0 0
#endif
#ifndef INPUT_OVERRIDE_1
#define INPUT_OVERRIDE_1 0
#endif
#define WIDTH 320u
#define HEIGHT 224u
static volatile uint16_t *const framebuffer=(volatile uint16_t *)0x24000000u;
static volatile uint8_t *const pixels=(volatile uint8_t *)0x24000200u;
static volatile uint16_t *const video=(volatile uint16_t *)0x20004100u;
static volatile uint16_t *const mailbox=(volatile uint16_t *)0x20004020u;
static PadReader reader;
static PadSnapshot sample;
static void box(unsigned x,unsigned y,unsigned w,unsigned h,uint8_t color)
{
 unsigned a,b;for(b=y;b<y+h;b++)for(a=x;a<x+w;a++)pixels[b*WIDTH+a]=color;
}
static void text(unsigned x,unsigned y,const char *s,uint8_t color)
{
 while(*s) {
  unsigned row,col;unsigned char c=(unsigned char)*s++;
  for(row=0;row<7;row++)for(col=0;col<5;col++)
   if(font[c][row]&(16u>>col))box(x+col,y+row,1,1,color);
  x+=6;
 }
}
static void bits(unsigned y,uint16_t value,unsigned count)
{
 unsigned i;for(i=0;i<count;i++)box(16+i*18,y,12,9,(uint8_t)((value&(1u<<i))?5:2));
}
static void initialize(void)
{
 unsigned i;for(i=0;i<HEIGHT;i++)framebuffer[i]=(uint16_t)(256+i*160);
 for(i=0;i<WIDTH*HEIGHT;i++)pixels[i]=1;
 text(16,8,"TWO PORT 68000 INPUT DIAGNOSTIC",5);
 { static const char *const labels[12]={"U","D","L","R","B","C","A","S","Z","Y","X","M"};
 for(i=0;i<12;i++)text(19+i*18,22,labels[i],5); }
 text(16,38,"PORT 1 HELD - PRESS - RELEASE",5);
 text(16,98,"PORT 2 HELD - PRESS - RELEASE",5);
 text(16,165,"CAPS DETECTED - EFFECTIVE",5);
 text(0,178,"P1",5);text(0,190,"P2",5);
 text(16,203,"PHYSICAL TIMING NOT QUALIFIED",5);
}
static void picture(void)
{
 unsigned p;for(p=0;p<2;p++) {
  unsigned y=50+p*60;
  bits(y,sample.ports[p].held,12);bits(y+14,sample.ports[p].pressed,12);
  bits(y+28,sample.ports[p].released,12);
  bits(177+p*12,(uint16_t)(sample.ports[p].detected|(sample.ports[p].effective<<4)),8);
 }
 bits(215,sample.sequence,16);
}
static unsigned flip(unsigned bank)
{
 while(video[5]&0x8000){}
 while(!(video[5]&0x8000)){}
 bank^=1;video[5]=(uint16_t)bank;
 while((video[5]&1)!=bank){}
 /* Consume after the producer completes its VBlank sample, avoiding a
    repeating seqlock collision at the same display phase. */
 while(video[5]&0x8000){}
 return bank;
}
void diagnostic_main(void)
{
 volatile uint16_t *const colors=(volatile uint16_t *)0x20004200u;
 unsigned i,bank=0;
 for(i=0;i<16;i++)colors[i]=0;
 colors[1]=0x0800;colors[2]=0x2108;colors[5]=0x7fff;
 pad_mailbox_override(mailbox,0,INPUT_OVERRIDE_0);
 pad_mailbox_override(mailbox,1,INPUT_OVERRIDE_1);
 mailbox[7]=0x1357;
 video[0]=1;initialize();bank=flip(bank);initialize();
 for(;;) {
  PadStatus status=pad_mailbox_read(mailbox,&reader,&sample);
  if(status==PAD_SAMPLE_INVALID || sample.service_error)box(280,8,20,10,5);
  picture();bank=flip(bank);
 }
}
