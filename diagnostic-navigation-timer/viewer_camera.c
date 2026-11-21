#include "viewer_camera.h"
#define FLIGHT_TAG UINT32_C(0x56465731)
#define ONE INT32_C(1073741824)
static const int32_t angles[31]={536870912,316933406,167458907,85004756,42667331,21354465,10679838,5340245,2670163,1335087,667544,333772,166886,83443,41722,20861,10430,5215,2608,1304,652,326,163,81,41,20,10,5,3,1,1};
/* Original CORDIC constants: atan(2^-i) in turn32, inverse gain in Q46. */
static int64_t shift_zero(int64_t n,unsigned shift)
{return n<0 ? -(int64_t)((uint64_t)(-n)>>shift) : (int64_t)((uint64_t)n>>shift);}
static int64_t round_q30(int64_t n)
{return n<0 ? -(((-n)+((int64_t)1<<29))/ONE) : (n+((int64_t)1<<29))/ONE;}
static int valid_camera(const ViewCamera *camera)
{
 unsigned row,other,i;
 for(row=0;row<3;row++) {
  int64_t length=0;
  for(i=0;i<3;i++) {int32_t v=camera->basis[row*3+i];if(v < -ONE || v>ONE)return 0;length+=(int64_t)v*v;}
  length-=((int64_t)1<<60);if(length < -((int64_t)1<<34) || length>((int64_t)1<<34))return 0;
  for(other=0;other<row;other++) {
   int64_t dot=0;for(i=0;i<3;i++)dot+=(int64_t)camera->basis[row*3+i]*camera->basis[other*3+i];
   if(dot < -((int64_t)1<<34) || dot>((int64_t)1<<34))return 0;
  }
 }
 return 1;
}
static void sine_cosine(uint32_t angle,int32_t *sine,int32_t *cosine)
{
 unsigned quadrant=angle>>30,i;int64_t z=angle&0x3fffffffu;
 int64_t x=42731626434776,y=0,c,s;
 if(!z){c=ONE;s=0;}
 else {
  for(i=0;i<31;i++) {
   int64_t dx=shift_zero(x,i),dy=shift_zero(y,i);
   if(z>=0){x-=dy;y+=dx;z-=angles[i];}else{x+=dy;y-=dx;z+=angles[i];}
  }
  c=(x+32768)/65536;s=(y+32768)/65536;
  if(c>ONE)c=ONE;
  if(c<0)c=0;
  if(s>ONE)s=ONE;
  if(s<0)s=0;
 }
 switch(quadrant) {
 case 0:*cosine=(int32_t)c;*sine=(int32_t)s;break;
 case 1:*cosine=-(int32_t)s;*sine=(int32_t)c;break;
 case 2:*cosine=-(int32_t)c;*sine=-(int32_t)s;break;
 default:*cosine=(int32_t)s;*sine=-(int32_t)c;break;
 }
}
ViewerFlightStatus viewer_flight_initialize(const ViewCamera *initial,ViewerFlightState *out)
{
 ViewerFlightState next;
 if(!initial || !out || !valid_camera(initial))return VIEWER_FLIGHT_INVALID;
 next.tag=FLIGHT_TAG;next.yaw_turn32=0;next.pitch_turn32=0;next.initial=*initial;next.current=*initial;
 *out=next;return VIEWER_FLIGHT_OK;
}
ViewerFlightStatus viewer_flight_step(ViewerFlightState *state,const ViewerFlightCommand *command,
                                    const ViewerFlightRates *rates,uint32_t dt_q16,ViewCamera *out)
{
 ViewerFlightState next;int32_t sy,cy,sp,cp;uint32_t angular;int64_t pitch;int32_t linear;unsigned axis;
 if(!state || !command || !rates || !out || state->tag!=FLIGHT_TAG || dt_q16>65536 ||
 rates->linear_q16_per_second<=0 || !rates->angular_turn32_per_second || rates->pitch_limit_turn32>=ONE ||
 command->forward < -1 || command->forward>1 || command->strafe < -1 || command->strafe>1 ||
 command->yaw < -1 || command->yaw>1 || command->pitch < -1 || command->pitch>1)return VIEWER_FLIGHT_INVALID;
 next=*state;
 angular=(uint32_t)(((uint64_t)rates->angular_turn32_per_second*dt_q16)>>16);
 if(command->yaw>0)next.yaw_turn32+=angular;else if(command->yaw<0)next.yaw_turn32-=angular;
 pitch=(int64_t)next.pitch_turn32+(int64_t)command->pitch*angular;
 if(pitch>(int64_t)rates->pitch_limit_turn32)pitch=rates->pitch_limit_turn32;
 if(pitch<-(int64_t)rates->pitch_limit_turn32)pitch=-(int64_t)rates->pitch_limit_turn32;
 next.pitch_turn32=(int32_t)pitch;
 sine_cosine(next.yaw_turn32,&sy,&cy);sine_cosine((uint32_t)next.pitch_turn32,&sp,&cp);
 for(axis=0;axis<3;axis++) {
  int32_t right=next.initial.basis[axis],up=next.initial.basis[3+axis],forward=next.initial.basis[6+axis];
  int32_t yaw_forward=(int32_t)round_q30((int64_t)sy*right+(int64_t)cy*forward);
  next.current.basis[axis]=(int32_t)round_q30((int64_t)cy*right-(int64_t)sy*forward);
  next.current.basis[3+axis]=(int32_t)round_q30((int64_t)cp*up-(int64_t)sp*yaw_forward);
  next.current.basis[6+axis]=(int32_t)round_q30((int64_t)cp*yaw_forward+(int64_t)sp*up);
 }
 if(!valid_camera(&next.current))return VIEWER_FLIGHT_RANGE;
 linear=(int32_t)(((int64_t)rates->linear_q16_per_second*(int32_t)dt_q16)/65536);
 for(axis=0;axis<3;axis++) {
  int32_t yaw_forward=(int32_t)round_q30((int64_t)sy*next.initial.basis[axis]+(int64_t)cy*next.initial.basis[6+axis]);
  int32_t forward=axis==2?0:command->forward*yaw_forward;
  int32_t strafe=axis==2?0:command->strafe*next.current.basis[axis];
  int64_t delta=(int64_t)linear*forward+(int64_t)linear*strafe;
  int64_t position=(int64_t)next.current.position[axis]+round_q30(delta);
  if(position<INT32_MIN || position>INT32_MAX)return VIEWER_FLIGHT_RANGE;
  next.current.position[axis]=(int32_t)position;
 }
 *state=next;*out=next.current;return VIEWER_FLIGHT_OK;
}
