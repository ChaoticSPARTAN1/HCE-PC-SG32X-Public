#include <assert.h>
#include <string.h>
#include "port/frontend.h"

static PortContext context;
static PortFrontendState state;
static PortFrontendRequest request;
static PortFrontendResult result;
static void reset(void)
{
 PortConfig config={0};
 memset(&context,0,sizeof(context)); memset(&request,0,sizeof(request));
 config.first_weapon=0; config.second_weapon=255; config.vehicle_sprites_required=1;
 assert(port_frontend_initialize(&state,&config,30)==PORT_OK);
 request.state=&state; request.gesture_id=10;
 context.inputs[0].connected=1; context.inputs[0].detected_pad=PORT_PAD_THREE;
 context.inputs[1].connected=1; context.inputs[1].detected_pad=PORT_PAD_SIX;
 assert(port_frontend_lobby_enter(&context,&request,&result)==PORT_OK);
 request.value=25;assert(port_frontend_settings_score(&context,&request,&result)==PORT_OK);
 request.value=0;
}
static void join(unsigned slot,unsigned port)
{
 request.actor_slot=(uint8_t)slot; request.port=(uint8_t)port; request.value=(uint16_t)(slot+4);
 assert(port_frontend_lobby_join(&context,&request,&result)==PORT_OK);
 assert(context.roster.slots[slot].profile==slot+4);
 request.value=1; assert(port_frontend_lobby_ready(&context,&request,&result)==PORT_OK);
}
static void ready_all(void)
{
 unsigned i;
 for(i=0;i<4;i++) if(context.roster.slots[i].kind==PORT_HUMAN) {
  request.actor_slot=(uint8_t)i; request.port=context.roster.slots[i].port; request.value=1;
  assert(port_frontend_lobby_ready(&context,&request,&result)==PORT_OK);
 }
}
typedef PortStatus (*Operation)(PortContext*,const PortFrontendRequest*,PortFrontendResult*);
static void rejected(Operation operation,PortStatus status)
{
 PortContext old_context=context; PortFrontendState old_state=state;
 PortFrontendResult old_result={123,456}; result=old_result;
 assert(operation(&context,&request,&result)==status);
 assert(memcmp(&context,&old_context,sizeof(context))==0);
 assert(memcmp(&state,&old_state,sizeof(state))==0);
 assert(memcmp(&result,&old_result,sizeof(result))==0);
}
static void test_rosters(void)
{
 unsigned h,b,i; uint8_t views;
 for(h=1;h<=2;h++) for(b=0;b<=4-h;b++) {
  reset();
  for(i=0;i<h;i++) join(i,i);
  for(i=h;i<h+b;i++) {
   request.actor_slot=(uint8_t)i; request.value=PORT_BOT;
   assert(port_frontend_lobby_slot_set(&context,&request,&result)==PORT_OK);
  }
  ready_all(); views=99;
  assert(port_frontend_lobby_validate(&context,&state,&views)==PORT_OK && views==h);
  assert(context.roster.slots[0].profile==4);
  request.actor_slot=0;request.port=0;request.value=0;
  assert(port_frontend_lobby_ready(&context,&request,&result)==PORT_OK);
  views=99;assert(port_frontend_lobby_validate(&context,&state,&views)==PORT_INVALID_ARGUMENT && views==99);
 }
 for(b=0;b<=4;b++) {
  reset();request.value=PORT_TEST_ATTRACT;
  assert(port_frontend_lobby_enter(&context,&request,&result)==PORT_OK);
  for(i=0;i<b;i++) {
   request.actor_slot=(uint8_t)i;request.value=PORT_BOT;
   assert(port_frontend_lobby_slot_set(&context,&request,&result)==PORT_OK);
  }
  views=99;assert(port_frontend_lobby_validate(&context,&state,&views)==PORT_OK && views==0);
  request.actor_slot=(uint8_t)(b<4?b:0); request.port=0;request.value=0;
  rejected(port_frontend_lobby_join,PORT_INVALID_ARGUMENT);
 }
 reset();join(3,1);views=99;
 assert(port_frontend_lobby_validate(&context,&state,&views)==PORT_OK && views==1);
 request.actor_slot=0;request.port=1;request.value=0;
 rejected(port_frontend_lobby_join,PORT_INVALID_ARGUMENT);
 join(0,0);ready_all();views=99;
 assert(port_frontend_lobby_validate(&context,&state,&views)==PORT_OK && views==2);
 state.sandbox_cycle=1;views=99;
 assert(port_frontend_lobby_validate(&context,&state,&views)==PORT_INVALID_ARGUMENT && views==99);
 state.sandbox_cycle=0;
 request.actor_slot=2;request.port=2;request.value=0;
 rejected(port_frontend_lobby_join,PORT_INVALID_ARGUMENT);
 request.actor_slot=3;request.port=0;
 rejected(port_frontend_lobby_leave,PORT_INVALID_ARGUMENT);
 request.value=PORT_BOT;rejected(port_frontend_lobby_slot_set,PORT_INVALID_ARGUMENT);
 state.ports[1].radial_open=1;state.ports[1].start_active=1;state.ports[1].start_armed=1;
 request.port=1;assert(port_frontend_lobby_leave(&context,&request,&result)==PORT_OK);
 assert(!state.ports[1].radial_open && !state.ports[1].start_active && !state.ports[1].start_armed);
 assert(context.roster.slots[3].kind==PORT_EMPTY && state.ready_mask==0);
 request.actor_slot=2;request.value=PORT_HUMAN;
 rejected(port_frontend_lobby_slot_set,PORT_INVALID_ARGUMENT);
 request.actor_slot=4;request.value=PORT_BOT;
 rejected(port_frontend_lobby_slot_set,PORT_INVALID_ARGUMENT);
 reset();request.port=0;request.actor_slot=0;context.inputs[0].connected=0;
 rejected(port_frontend_lobby_join,PORT_INVALID_ARGUMENT);
 reset();join(0,0);context.inputs[0].connected=0;views=99;
 assert(port_frontend_lobby_validate(&context,&state,&views)==PORT_INVALID_ARGUMENT && views==99);
 request.value=1;rejected(port_frontend_lobby_ready,PORT_INVALID_ARGUMENT);
}
static void test_menu_settings(void)
{
 unsigned i; PortFrontendState old; PortConfig bad;
 reset();old=state;bad=state.config;bad.vehicle_sprites_required=0;
 assert(port_frontend_initialize(&state,&bad,30)==PORT_INVALID_ARGUMENT);
 assert(memcmp(&old,&state,sizeof(state))==0);
 assert(port_frontend_initialize(&state,&state.config,0)==PORT_INVALID_ARGUMENT);
 assert(port_frontend_initialize(0,&state.config,30)==PORT_INVALID_ARGUMENT);
 assert(port_frontend_title_enter(&context,&request,&result)==PORT_OK && state.menu==PORT_MENU_TITLE);
 request.value=1;rejected(port_frontend_settings_skill,PORT_INVALID_ARGUMENT);
 assert(port_frontend_main_enter(&context,&request,&result)==PORT_OK && state.menu==PORT_MENU_MAIN);
 request.value=0;assert(port_frontend_lobby_enter(&context,&request,&result)==PORT_OK);
 join(0,0);
 { uint8_t views=99;state.score_limit=0;
 assert(port_frontend_lobby_validate(&context,&state,&views)==PORT_INVALID_ARGUMENT && views==99);
 request.value=25;assert(port_frontend_settings_score(&context,&request,&result)==PORT_OK); }
 for(i=0;i<19;i++) {
  request.value=(uint16_t)i;
  assert(port_frontend_lobby_map_set(&context,&request,&result)==PORT_OK);
  assert(state.config.map_id==i && state.ready_mask==0);
 }
 request.value=19;rejected(port_frontend_lobby_map_set,PORT_INVALID_ARGUMENT);
 request.value=3;assert(port_frontend_settings_skill(&context,&request,&result)==PORT_OK);
 request.value=4;rejected(port_frontend_settings_skill,PORT_INVALID_ARGUMENT);
 request.value=25;assert(port_frontend_settings_score(&context,&request,&result)==PORT_OK && state.score_limit==25);
 request.value=20;rejected(port_frontend_settings_score,PORT_INVALID_ARGUMENT);
 request.option_id=1;request.value=9;
 assert(port_frontend_settings_start_weapons(&context,&request,&result)==PORT_OK && state.config.second_weapon==9);
 request.option_id=0;rejected(port_frontend_settings_start_weapons,PORT_INVALID_ARGUMENT);
 request.value=8;assert(port_frontend_settings_start_weapons(&context,&request,&result)==PORT_OK);
 request.value=255;rejected(port_frontend_settings_start_weapons,PORT_INVALID_ARGUMENT);
 request.option_id=1;assert(port_frontend_settings_start_weapons(&context,&request,&result)==PORT_OK);
 request.option_id=2;rejected(port_frontend_settings_start_weapons,PORT_INVALID_ARGUMENT);
 { Operation ops[]={port_frontend_settings_sandbox,port_frontend_settings_suicide,
   port_frontend_settings_ladders,port_frontend_settings_pistol};
  for(i=0;i<sizeof(ops)/sizeof(ops[0]);i++) {
   request.value=1;assert(ops[i](&context,&request,&result)==PORT_OK);
   request.value=2;rejected(ops[i],PORT_INVALID_ARGUMENT);
  }
 }
 request.state=0;rejected(port_frontend_main_enter,PORT_INVALID_ARGUMENT);
 assert(port_frontend_main_enter(0,0,0)==PORT_INVALID_ARGUMENT);
}
static void prompt(unsigned port,unsigned override)
{
 request.port=(uint8_t)port;request.value=(uint16_t)override;
 assert(port_frontend_pad_prompt_update(&context,&request,&result)==PORT_OK);
}
static void bind(unsigned button,unsigned action)
{
 request.option_id=(uint16_t)button;request.value=(uint16_t)action;
 assert(port_frontend_controls_bind(&context,&request,&result)==PORT_OK);
}
static void test_radial(void)
{
 uint32_t frozen;unsigned i;
 reset();prompt(0,PORT_PAD_AUTO);assert(result.produced==3);
 prompt(1,PORT_PAD_AUTO);assert(result.produced==6 && state.ports[0].effective_pad==3);
 request.port=0;bind(PORT_BUTTON_A,PORT_ACTION_FIRE);bind(PORT_BUTTON_X,PORT_ACTION_RELOAD);
 assert(port_frontend_radial_open(&context,&request,&result)==PORT_OK);
 frozen=result.produced;
 assert(!(frozen & PORT_ACTION_BIT(PORT_ACTION_FIRE)) && (frozen & PORT_ACTION_BIT(PORT_ACTION_RELOAD)));
 request.value=PORT_ACTION_FIRE;rejected(port_frontend_radial_select,PORT_INVALID_ARGUMENT);
 request.value=PORT_ACTION_RELOAD;assert(port_frontend_radial_select(&context,&request,&result)==PORT_OK);
 bind(PORT_BUTTON_B,PORT_ACTION_RELOAD);
 request.value=1;assert(port_frontend_radial_full_mode(&context,&request,&result)==PORT_OK);
 prompt(0,PORT_PAD_SIX);
 assert(port_frontend_radial_snapshot(&context,&request,&result)==PORT_OK && result.produced==frozen);
 assert(port_frontend_radial_open(&context,&request,&result)==PORT_OK && result.produced==frozen);
 assert(port_frontend_radial_release(&context,&request,&result)==PORT_OK && result.produced==PORT_ACTION_BIT(PORT_ACTION_RELOAD));
 assert(port_frontend_radial_release(&context,&request,&result)==PORT_OK && result.produced==0);
 rejected(port_frontend_radial_snapshot,PORT_INVALID_ARGUMENT);
 assert(port_frontend_radial_open(&context,&request,&result)==PORT_OK && result.produced==PORT_FRONTEND_RADIAL_ACTIONS);
 assert(port_frontend_radial_release(&context,&request,&result)==PORT_OK);
 request.value=0;assert(port_frontend_radial_full_mode(&context,&request,&result)==PORT_OK);
 assert(port_frontend_radial_open(&context,&request,&result)==PORT_OK);
 assert(!(result.produced & PORT_ACTION_BIT(PORT_ACTION_RELOAD)));
 request.option_id=PORT_BUTTON_X;
 assert(port_frontend_six_button_shortcut(&context,&request,&result)==PORT_OK && result.produced==PORT_ACTION_BIT(PORT_ACTION_RELOAD));
 prompt(0,PORT_PAD_THREE);request.option_id=PORT_BUTTON_X;
 rejected(port_frontend_six_button_shortcut,PORT_UNSUPPORTED);
 request.option_id=PORT_BUTTON_A;rejected(port_frontend_six_button_shortcut,PORT_INVALID_ARGUMENT);
 request.option_id=6;request.value=PORT_ACTION_MELEE;rejected(port_frontend_controls_bind,PORT_INVALID_ARGUMENT);
 request.option_id=0;request.value=PORT_ACTION_MOVE;rejected(port_frontend_controls_bind,PORT_INVALID_ARGUMENT);
 request.value=32;rejected(port_frontend_controls_bind,PORT_INVALID_ARGUMENT);
 request.value=PORT_FRONTEND_UNBOUND;assert(port_frontend_controls_bind(&context,&request,&result)==PORT_OK);
 request.value=4;rejected(port_frontend_pad_prompt_update,PORT_INVALID_ARGUMENT);
 context.inputs[0].detected_pad=0;request.value=0;
 rejected(port_frontend_pad_prompt_update,PORT_UNSUPPORTED);
 prompt(0,PORT_PAD_THREE);
 context.inputs[0].connected=0;prompt(0,PORT_PAD_AUTO);
 assert(result.produced==0 && state.ports[0].radial_open==0 && state.ports[0].start_armed==0);
 rejected(port_frontend_radial_open,PORT_INVALID_ARGUMENT);
 { Operation ops[]={port_frontend_controls_invert,port_frontend_controls_slowdown,
   port_frontend_controls_auto_vertical};
  for(i=0;i<sizeof(ops)/sizeof(ops[0]);i++) {
   request.value=1;assert(ops[i](&context,&request,&result)==PORT_OK);
   request.value=2;rejected(ops[i],PORT_INVALID_ARGUMENT);
  }
 }
 request.value=10;assert(port_frontend_controls_sensitivity(&context,&request,&result)==PORT_OK);
 request.value=0;rejected(port_frontend_controls_sensitivity,PORT_INVALID_ARGUMENT);
 request.value=11;rejected(port_frontend_controls_sensitivity,PORT_INVALID_ARGUMENT);
 request.value=4;assert(port_frontend_controls_assist(&context,&request,&result)==PORT_OK);
 request.value=5;rejected(port_frontend_controls_assist,PORT_INVALID_ARGUMENT);
 request.port=2;request.value=1;rejected(port_frontend_controls_invert,PORT_INVALID_ARGUMENT);
}
static uint32_t gesture(unsigned event,unsigned ticks,unsigned id)
{
 request.option_id=(uint16_t)event;request.held_ticks=ticks;request.gesture_id=id;
 assert(port_frontend_start_gesture(&context,&request,&result)==PORT_OK);
 return result.produced;
}
static void test_gestures(void)
{
 reset();prompt(0,PORT_PAD_AUTO);
 assert(gesture(PORT_START_PRESS,0,20)==0);
 assert(gesture(PORT_START_HELD,40,20)==0);
 assert(gesture(PORT_START_RELEASE,40,20)==0);
 assert(gesture(PORT_START_PRESS,0,21)==0);
 assert(gesture(PORT_START_RELEASE,29,21)==PORT_ACTION_BIT(PORT_ACTION_RADIAL));
 assert(state.ports[0].radial_open);
 assert(port_frontend_radial_release(&context,&request,&result)==PORT_OK);
 assert(gesture(PORT_START_PRESS,0,22)==0);
 assert(gesture(PORT_START_HELD,30,22)==PORT_ACTION_BIT(PORT_ACTION_PAUSE));
 assert(gesture(PORT_START_HELD,60,22)==0);
 assert(gesture(PORT_START_RELEASE,60,22)==0 && !state.ports[0].radial_open);
 assert(gesture(PORT_START_PRESS,0,23)==0);
 request.gesture_id=24;request.option_id=PORT_START_RELEASE;request.held_ticks=1;
 rejected(port_frontend_start_gesture,PORT_INVALID_ARGUMENT);
 assert(gesture(PORT_START_HELD,10,23)==0);
 request.held_ticks=9;rejected(port_frontend_start_gesture,PORT_INVALID_ARGUMENT);
 assert(gesture(PORT_START_RELEASE,30,23)==PORT_ACTION_BIT(PORT_ACTION_PAUSE));
 assert(!state.ports[0].radial_open);
 prompt(1,PORT_PAD_AUTO);
 assert(gesture(PORT_START_RELEASE,0,1)==0);
 assert(gesture(PORT_START_PRESS,0,2)==0);
 assert(gesture(PORT_START_RELEASE,1,2)==PORT_ACTION_BIT(PORT_ACTION_RADIAL));
 assert(state.ports[1].radial_open && !state.ports[0].radial_open);
 assert(port_frontend_main_enter(&context,&request,&result)==PORT_OK);
 assert(!state.ports[1].radial_open && !state.ports[1].start_armed);
 assert(gesture(PORT_START_PRESS,0,3)==0);
 assert(gesture(PORT_START_RELEASE,10,3)==0);
}
static void test_quality(void)
{
 PortConfig unchanged; PortRoster roster;
 reset();join(0,0);unchanged=state.config;roster=context.roster;
 assert(state.config.map_id==0 && state.quality.configured_mask==0);
 request.option_id=PORT_QUALITY_LIGHTING;request.value=PORT_LIGHTING_BAKED_SOURCE;
 assert(port_frontend_settings_performance(&context,&request,&result)==PORT_OK);
 assert(state.quality.configured_mask==(1u<<PORT_QUALITY_LIGHTING));
 request.option_id=PORT_QUALITY_TEXTURES;request.value=1;
 assert(port_frontend_settings_performance(&context,&request,&result)==PORT_OK);
 request.value=0;assert(port_frontend_settings_performance(&context,&request,&result)==PORT_OK);
 assert(!state.quality.textures_enabled && state.quality.lighting_mode==PORT_LIGHTING_BAKED_SOURCE);
 assert(state.ready_mask==0);
 request.option_id=PORT_QUALITY_RESOLUTION;request.value=PORT_RESOLUTION_160_112;
 assert(port_frontend_settings_performance(&context,&request,&result)==PORT_OK);
 assert(state.quality.configured_mask==7 && state.quality.resolution==PORT_RESOLUTION_160_112);
 request.value=PORT_RESOLUTION_80_56;
 assert(port_frontend_settings_performance(&context,&request,&result)==PORT_OK);
 request.value=2;rejected(port_frontend_settings_performance,PORT_INVALID_ARGUMENT);
 request.option_id=3;request.value=0;rejected(port_frontend_settings_performance,PORT_INVALID_ARGUMENT);
 assert(memcmp(&state.config,&unchanged,sizeof(unchanged))==0);
 assert(memcmp(&context.roster,&roster,sizeof(roster))==0);
 assert(port_frontend_title_enter(&context,&request,&result)==PORT_OK);
 request.option_id=PORT_QUALITY_TEXTURES;request.value=1;
 rejected(port_frontend_settings_performance,PORT_INVALID_ARGUMENT);
 assert(port_frontend_main_enter(&context,&request,&result)==PORT_OK);
 assert(port_frontend_settings_performance(&context,&request,&result)==PORT_OK);
 request.option_id=PORT_QUALITY_LIGHTING;request.value=PORT_LIGHTING_BASE_ONLY;
 assert(port_frontend_settings_performance(&context,&request,&result)==PORT_OK);
 assert(state.quality.lighting_mode==PORT_LIGHTING_BASE_ONLY && state.quality.textures_enabled);
 assert(port_frontend_settings_performance(0,0,0)==PORT_INVALID_ARGUMENT);
}
int main(void)
{
 test_rosters();test_menu_settings();test_radial();test_gestures();test_quality();
 return 0;
}
