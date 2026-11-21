#include "textures.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
static uint8_t packet[640];
static void word(unsigned offset,uint32_t n)
{packet[offset]=(uint8_t)(n>>24);packet[offset+1]=(uint8_t)(n>>16);packet[offset+2]=(uint8_t)(n>>8);packet[offset+3]=(uint8_t)n;}
int main(void)
{
    WorldTextures t,before;RasterTexture sample;uint8_t flat;unsigned i;
    uint32_t header[16]={0x54585035,1,640,2,16,2,64,104,128,512,0,0,0,0,0,0};
    for(i=0;i<16;i++)word(i*4,header[i]);
    word(64,0);word(68,0);word(72,1);word(76,128);word(80,384);
    word(84,1);word(88,1);word(92,0);word(96,UINT32_MAX);word(100,384);
    packet[104]=0x12;packet[105]=0x34;packet[106]=0x56;packet[107]=0x78;
    memset(packet+128,1,512);
    assert(world_textures_open(packet,sizeof(packet),2,&t,0));before=t;
    assert(world_texture_palette(&t,0)==0x1234);
    assert(world_texture_face(&t,0,WORLD_BASE,&sample,&flat)==1 && flat==1 && sample.pixels==packet+128 && sample.masked==RASTER_TEXTURE_CLAMP);
    assert(world_texture_face(&t,1,WORLD_BASE,&sample,&flat)==0 && flat==0);
    assert(world_texture_face(&t,1,WORLD_BAKED,&sample,&flat)==1 && sample.masked==(RASTER_TEXTURE_CLAMP|RASTER_TEXTURE_MASK_ZERO));
    assert(world_texture_face(&t,2,WORLD_BASE,&sample,&flat)==-1);
    word(84,0);assert(!world_textures_open(packet,sizeof(packet),2,&t,0) && !memcmp(&t,&before,sizeof(t)));word(84,1);
    word(76,639);assert(!world_textures_open(packet,sizeof(packet),2,&t,0));word(76,128);
    word(68,2);assert(!world_textures_open(packet,sizeof(packet),2,&t,0));word(68,0);
    packet[639]=2;assert(!world_textures_open(packet,sizeof(packet),2,&t,0));packet[639]=1;
    word(20,253);assert(!world_textures_open(packet,sizeof(packet),2,&t,0));word(20,2);
    word(32,UINT32_MAX);assert(!world_textures_open(packet,sizeof(packet),2,&t,0));word(32,128);
    puts("PASS texture packet: full face identity, chart/palette bounds, explicit missing/mask/clamp modes, atomic guards");return 0;
}
