#include <assert.h>
#include <string.h>
#include "viewer_camera.h"
int main(void)
{
 ViewCamera initial={{0,0,12345},{1073741824,0,0,0,0,1073741824,0,1073741824,0}},out;
 ViewerFlightState s,other,before;ViewerFlightRates rates={65536,536870912,954437177};
 ViewerFlightCommand c={0,0,0,1};unsigned i;int32_t y;
 assert(viewer_flight_initialize(&initial,&s)==VIEWER_FLIGHT_OK);other=s;
 assert(viewer_flight_step(&s,&c,&rates,65536,&out)==VIEWER_FLIGHT_OK);
 assert(out.basis[8]>0 && out.position[2]==12345);
 c.pitch=0;c.forward=1;y=out.position[1];
 assert(viewer_flight_step(&s,&c,&rates,65536,&out)==VIEWER_FLIGHT_OK);
 assert(out.position[1]==y+65536 && out.position[2]==12345);
 assert(!memcmp(&other.current,&initial,sizeof(initial)));
 for(i=0;i<20000;i++){
  c.forward=(int8_t)(i%3-1);c.strafe=(int8_t)((i/7)%3-1);c.yaw=(int8_t)((i/31)%3-1);c.pitch=(int8_t)((i/137)%3-1);
  assert(viewer_flight_step(&s,&c,&rates,655,&out)==VIEWER_FLIGHT_OK);
  assert(out.position[2]==12345);
 }
 before=s;c.forward=2;
 assert(viewer_flight_step(&s,&c,&rates,655,&out)==VIEWER_FLIGHT_INVALID && !memcmp(&s,&before,sizeof(s)));
 c.forward=1;c.strafe=c.yaw=c.pitch=0;
 initial.position[0]=INT32_MAX;initial.basis[6]=1073741824;initial.basis[7]=0;initial.basis[0]=0;initial.basis[1]=1073741824;
 assert(viewer_flight_initialize(&initial,&s)==VIEWER_FLIGHT_OK);before=s;
 assert(viewer_flight_step(&s,&c,&rates,65536,&out)==VIEWER_FLIGHT_RANGE && !memcmp(&s,&before,sizeof(s)));
 return 0;
}
