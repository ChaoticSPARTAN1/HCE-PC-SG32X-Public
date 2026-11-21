#include "raster.h"
#include <assert.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>

extern RasterStatus baseline_triangle(RasterSurface *,const RasterVertex[3],unsigned,
                                     uint8_t,const RasterTexture *,RasterStats *,const RasterHooks *);
static uint32_t seed=0x013032u;
static uint32_t random_word(void){seed=seed*1664525u+1013904223u;return seed;}
static uint8_t actual_color[32*24],expected_color[32*24];
static uint16_t actual_depth[32*24],expected_depth[32*24];
int main(void)
{
 unsigned test,hidden=0,queries=0;
 for(test=0;test<10000;test++) {
  RasterVertex vertices[3];RasterStats actual={0},expected={0};unsigned i;
  unsigned width=8+random_word()%25,height=8+random_word()%17,mode=test%3;
  uint8_t texels[64];RasterTexture texture={texels,8,8,(uint8_t)(test%4),64};
  RasterSurface a={actual_color,actual_depth,(uint16_t)width,(uint16_t)height,(uint16_t)width,
                   0,0,(uint16_t)width,(uint16_t)height,32*24};
  RasterSurface b=a;RasterStatus status_a,status_b;b.color=expected_color;b.depth=expected_depth;
  for(i=0;i<32*24;i++) {
   actual_color[i]=expected_color[i]=(uint8_t)random_word();
   actual_depth[i]=expected_depth[i]=(uint16_t)(test%3==0 ? 0 : test%3==1 ? 65535 : random_word()%65536);
  }
  for(i=0;i<64;i++)texels[i]=(uint8_t)random_word();
  for(i=0;i<3;i++) {
   vertices[i].x=(int32_t)(random_word()%(width+5))*16-32;
   vertices[i].y=(int32_t)(random_word()%(height+5))*16-32;
   vertices[i].u=(int32_t)(random_word()%17)*65536-262144;
   vertices[i].v=(int32_t)(random_word()%17)*65536-262144;
   vertices[i].q=16384+(int32_t)(random_word()%49153);
   vertices[i].depth=(uint16_t)(random_word()%65535);
  }
  status_a=raster_triangle(&a,vertices,mode,17,&texture,&actual,0);
  status_b=baseline_triangle(&b,vertices,mode,17,&texture,&expected,0);
  assert(status_a==status_b);
  assert(!memcmp(actual_color,expected_color,sizeof(actual_color)));
  assert(!memcmp(actual_depth,expected_depth,sizeof(actual_depth)));
#ifdef OCCLUSION_EXECUTED_COUNTERS
  assert(actual.covered<=expected.covered && actual.depth_rejected<=expected.depth_rejected);
  assert(expected.covered-actual.covered==expected.depth_rejected-actual.depth_rejected);
  expected.covered=actual.covered;expected.depth_rejected=actual.depth_rejected;
#endif
  assert(!memcmp(&actual,&expected,offsetof(RasterStats,occlusion_tests)));
  assert(actual.occlusion_hidden<=actual.occlusion_tests);
  hidden+=actual.occlusion_hidden;queries+=actual.occlusion_tests;
 }
 assert(hidden>1000 && queries>hidden);
 printf("PASS10000 seeded backgrounds/flat/affine/perspective/masks/clamps; %u hidden of %u queries; original color/depth/status and declared counter scope verified\n",hidden,queries);
 return 0;
}
