#include <assert.h>
#include <string.h>
#include "viewer_camera.h"
static ViewCamera identity(void)
{ViewCamera c={{0,0,0},{1073741824,0,0,0,1073741824,0,0,0,1073741824}};return c;}
static void reject(ViewerFlightState *s,ViewerFlightCommand *c,ViewerFlightRates *r,uint32_t dt,ViewerFlightStatus expected)
{
 ViewerFlightState before=*s;ViewCamera out=identity(),old=out;
 assert(viewer_flight_step(s,c,r,dt,&out)==expected);
 assert(!memcmp(s,&before,sizeof(before)) && !memcmp(&out,&old,sizeof(out)));
}
int main(void)
{
 ViewCamera initial=identity(),out;ViewerFlightState state;ViewerFlightCommand cmd={1,0,0,0};
 ViewerFlightRates rates={65536,1073741824,536870912};ViewFrustum f={256,INT32_MAX,65536,65536};ViewViewport vp={0,0,160,112};ViewPrepared prepared;
 unsigned i;
 assert(viewer_flight_initialize(&initial,&state)==VIEWER_FLIGHT_OK);
 assert(viewer_flight_step(&state,&cmd,&rates,65536,&out)==VIEWER_FLIGHT_OK && out.position[2]==65536);
 cmd.forward=0;cmd.yaw=1;
 assert(viewer_flight_step(&state,&cmd,&rates,65536,&out)==VIEWER_FLIGHT_OK);
 assert(out.basis[6]==1073741824 && out.basis[8]==0);
 cmd.yaw=0;cmd.forward=1;
 assert(viewer_flight_step(&state,&cmd,&rates,32768,&out)==VIEWER_FLIGHT_OK && out.position[0]==32768);
 cmd.forward=0;cmd.pitch=1;
 assert(viewer_flight_step(&state,&cmd,&rates,65536,&out)==VIEWER_FLIGHT_OK && state.pitch_turn32==536870912);
 assert(view_prepare(&out,&f,&vp,&prepared)==VIEW_OK);
 cmd.pitch=-1;
 assert(viewer_flight_step(&state,&cmd,&rates,65536,&out)==VIEWER_FLIGHT_OK && state.pitch_turn32==-536870912);
 cmd.pitch=0;cmd.yaw=1;rates.angular_turn32_per_second=357913941;
 for(i=0;i<20000;i++) {
  cmd.pitch=(int8_t)((i/137)%3-1);
  assert(viewer_flight_step(&state,&cmd,&rates,655,&out)==VIEWER_FLIGHT_OK);
  assert(view_prepare(&out,&f,&vp,&prepared)==VIEW_OK);
 }
 cmd.pitch=0;cmd.yaw=0;cmd.forward=2;reject(&state,&cmd,&rates,655,VIEWER_FLIGHT_INVALID);
 cmd.forward=0;reject(&state,&cmd,&rates,65537,VIEWER_FLIGHT_INVALID);
 rates.pitch_limit_turn32=1073741824;reject(&state,&cmd,&rates,655,VIEWER_FLIGHT_INVALID);
 rates.pitch_limit_turn32=536870912;rates.linear_q16_per_second=0;reject(&state,&cmd,&rates,655,VIEWER_FLIGHT_INVALID);
 rates.linear_q16_per_second=65536;rates.angular_turn32_per_second=0;reject(&state,&cmd,&rates,655,VIEWER_FLIGHT_INVALID);
 rates.angular_turn32_per_second=UINT32_MAX;
 assert(viewer_flight_step(&state,&cmd,&rates,0,&out)==VIEWER_FLIGHT_OK);
 initial=identity();initial.position[2]=INT32_MAX;
 assert(viewer_flight_initialize(&initial,&state)==VIEWER_FLIGHT_OK);
 cmd.forward=1;reject(&state,&cmd,&rates,65536,VIEWER_FLIGHT_RANGE);
 initial.basis[0]=INT32_MIN;assert(viewer_flight_initialize(&initial,&state)==VIEWER_FLIGHT_INVALID);
 assert(viewer_flight_initialize(0,&state)==VIEWER_FLIGHT_INVALID);
 return 0;
}
