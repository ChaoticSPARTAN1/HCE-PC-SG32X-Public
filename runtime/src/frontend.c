#include "port/frontend.h"
#include "port/registry.h"

static int valid(const PortContext *c, const PortFrontendRequest *q,
                 const PortFrontendResult *r)
{
 return c && q && r && q->state && q->state->version==PORT_FRONTEND_VERSION;
}
static PortStatus done(const PortFrontendRequest *q, PortFrontendResult *r, uint32_t value)
{
 r->sequence=q->gesture_id; r->produced=value; return PORT_OK;
}
static int score_valid(unsigned score)
{
 return score==5 || score==10 || score==15 || score==25 || score==50;
}
static void close_gestures(PortFrontendState *state)
{
 unsigned i;
 for(i=0;i<PORT_HUMAN_CAPACITY;i++) {
  PortFrontendPort *p=&state->ports[i];
  p->radial_open=0; p->radial_mask=0; p->radial_selected=PORT_FRONTEND_UNBOUND;
  p->start_active=0; p->start_armed=0; p->hold_fired=0;
 }
}
static int lobby(const PortContext *c, const PortFrontendRequest *q,
                 const PortFrontendResult *r)
{
 return valid(c,q,r) && q->state->menu==PORT_MENU_LOBBY;
}
/* Draft lobbies may have zero humans. This is not playable-match validation. */
static int draft_valid(const PortRoster *roster)
{
 unsigned i, humans=0, ports=0;
 if(roster->mode>PORT_TEST_ATTRACT) return 0;
 for(i=0;i<PORT_ACTOR_CAPACITY;i++) {
  const PortActorSlot *a=&roster->slots[i];
  if(a->kind>PORT_BOT) return 0;
  if(a->kind==PORT_HUMAN) {
   if(a->port>=PORT_HUMAN_CAPACITY || (ports & (1u<<a->port))) return 0;
   ports |= 1u<<a->port; humans++;
  }
 }
 return humans<=PORT_HUMAN_CAPACITY &&
        (roster->mode!=PORT_TEST_ATTRACT || humans==0);
}
static int port_valid(const PortContext *c, const PortFrontendRequest *q,
                      const PortFrontendResult *r)
{
 return valid(c,q,r) && q->port<PORT_HUMAN_CAPACITY;
}
static int connected(const PortContext *c, const PortFrontendRequest *q,
                     const PortFrontendResult *r)
{
 return port_valid(c,q,r) && c->inputs[q->port].connected==1 &&
  (q->state->ports[q->port].effective_pad==PORT_PAD_THREE ||
   q->state->ports[q->port].effective_pad==PORT_PAD_SIX);
}
static uint32_t radial_mask(const PortFrontendPort *port)
{
 uint32_t mask=PORT_FRONTEND_RADIAL_ACTIONS;
 unsigned i, count=port->effective_pad==PORT_PAD_SIX?6u:3u;
 if(!port->full_radial) for(i=0;i<count;i++) {
  unsigned action=port->bindings[i];
  if(action<PORT_ACTION_COUNT) mask &= ~PORT_ACTION_BIT(action);
 }
 return mask;
}
static void radial_begin(PortFrontendPort *port)
{
 if(!port->radial_open) {
  port->radial_mask=radial_mask(port); port->radial_open=1;
  port->radial_selected=PORT_FRONTEND_UNBOUND;
 }
}
PortStatus port_frontend_initialize(PortFrontendState *state,
 const PortConfig *config, uint32_t hold_threshold_ticks)
{
 PortFrontendState next={0}; unsigned p,b;
 if(!state || !hold_threshold_ticks || port_config_validate(config)!=PORT_OK)
  return PORT_INVALID_ARGUMENT;
 next.version=PORT_FRONTEND_VERSION; next.hold_threshold_ticks=hold_threshold_ticks;
 next.config=*config; next.menu=PORT_MENU_TITLE;
 for(p=0;p<PORT_HUMAN_CAPACITY;p++) {
  next.ports[p].radial_selected=PORT_FRONTEND_UNBOUND;
  for(b=0;b<PORT_FRONTEND_BUTTON_COUNT;b++) next.ports[p].bindings[b]=PORT_FRONTEND_UNBOUND;
 }
 *state=next; return PORT_OK;
}
PortStatus port_frontend_lobby_validate(const PortContext *context,
 const PortFrontendState *state, uint8_t *human_views)
{
 uint8_t views; unsigned i;
 if(!context || !state || !human_views || state->version!=PORT_FRONTEND_VERSION ||
 state->menu!=PORT_MENU_LOBBY || !score_valid(state->score_limit) ||
 port_config_validate(&state->config)!=PORT_OK ||
 port_roster_validate(&context->roster,&views)!=PORT_OK ||
 (state->sandbox_cycle && views>1)) return PORT_INVALID_ARGUMENT;
 for(i=0;i<PORT_ACTOR_CAPACITY;i++) if(context->roster.slots[i].kind==PORT_HUMAN) {
  unsigned port=context->roster.slots[i].port;
  if(!(state->ready_mask & (1u<<i)) || context->inputs[port].connected!=1)
   return PORT_INVALID_ARGUMENT;
 }
 *human_views=views; return PORT_OK;
}
PortStatus port_frontend_title_enter(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 if(!valid(context,request,result)) return PORT_INVALID_ARGUMENT;
 request->state->menu=PORT_MENU_TITLE; request->state->ready_mask=0;
 close_gestures(request->state);
 return done(request,result,PORT_MENU_TITLE);
}
PortStatus port_frontend_main_enter(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 if(!valid(context,request,result)) return PORT_INVALID_ARGUMENT;
 request->state->menu=PORT_MENU_MAIN; request->state->ready_mask=0;
 close_gestures(request->state);
 return done(request,result,PORT_MENU_MAIN);
}
PortStatus port_frontend_lobby_enter(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 PortRoster next;
 if(!valid(context,request,result) || request->value>PORT_TEST_ATTRACT) return PORT_INVALID_ARGUMENT;
 next=context->roster; next.mode=(uint8_t)request->value;
 if(!draft_valid(&next)) return PORT_INVALID_ARGUMENT;
 context->roster=next; request->state->menu=PORT_MENU_LOBBY;
 request->state->ready_mask=0; close_gestures(request->state);
 return done(request,result,PORT_MENU_LOBBY);
}
PortStatus port_frontend_lobby_join(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 PortRoster next; PortActorSlot slot={0};
 if(!lobby(context,request,result) || request->actor_slot>=PORT_ACTOR_CAPACITY ||
 request->port>=PORT_HUMAN_CAPACITY || request->value>255 ||
 context->inputs[request->port].connected!=1 ||
 context->roster.slots[request->actor_slot].kind!=PORT_EMPTY) return PORT_INVALID_ARGUMENT;
 next=context->roster; slot.kind=PORT_HUMAN; slot.port=request->port;
 slot.profile=(uint8_t)request->value; next.slots[request->actor_slot]=slot;
 if(!draft_valid(&next)) return PORT_INVALID_ARGUMENT;
 context->roster=next; request->state->ready_mask=0;
 return done(request,result,request->actor_slot);
}
PortStatus port_frontend_lobby_leave(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 PortActorSlot empty={0};
 if(!lobby(context,request,result) || request->actor_slot>=PORT_ACTOR_CAPACITY ||
 !draft_valid(&context->roster) || context->roster.slots[request->actor_slot].kind!=PORT_HUMAN ||
 context->roster.slots[request->actor_slot].port!=request->port) return PORT_INVALID_ARGUMENT;
 context->roster.slots[request->actor_slot]=empty; request->state->ready_mask=0;
 close_gestures(request->state);
 return done(request,result,request->actor_slot);
}
PortStatus port_frontend_lobby_ready(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 const PortActorSlot *slot;
 if(!lobby(context,request,result) || request->actor_slot>=PORT_ACTOR_CAPACITY ||
 request->port>=PORT_HUMAN_CAPACITY || request->value>1 ||
 !draft_valid(&context->roster)) return PORT_INVALID_ARGUMENT;
 slot=&context->roster.slots[request->actor_slot];
 if(slot->kind!=PORT_HUMAN || slot->port!=request->port ||
 context->inputs[request->port].connected!=1) return PORT_INVALID_ARGUMENT;
 if(request->value) request->state->ready_mask |= (uint8_t)(1u<<request->actor_slot);
 else request->state->ready_mask &= (uint8_t)~(1u<<request->actor_slot);
 return done(request,result,request->state->ready_mask);
}
PortStatus port_frontend_lobby_slot_set(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 PortRoster next; PortActorSlot slot={0};
 if(!lobby(context,request,result) || request->actor_slot>=PORT_ACTOR_CAPACITY ||
 (request->value!=PORT_EMPTY && request->value!=PORT_BOT) ||
 context->roster.slots[request->actor_slot].kind==PORT_HUMAN) return PORT_INVALID_ARGUMENT;
 next=context->roster; slot.kind=(uint8_t)request->value; next.slots[request->actor_slot]=slot;
 if(!draft_valid(&next)) return PORT_INVALID_ARGUMENT;
 context->roster=next; request->state->ready_mask=0;
 return done(request,result,request->actor_slot);
}
PortStatus port_frontend_lobby_map_set(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 if(!lobby(context,request,result) || request->value>=PORT_MAP_COUNT) return PORT_INVALID_ARGUMENT;
 request->state->config.map_id=(uint8_t)request->value; request->state->ready_mask=0;
 return done(request,result,request->value);
}
PortStatus port_frontend_lobby_start(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
    (void)context; (void)request; (void)result;
    return PORT_NOT_IMPLEMENTED;
}
PortStatus port_frontend_profile_edit(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
    (void)context; (void)request; (void)result;
    return PORT_NOT_IMPLEMENTED;
}
PortStatus port_frontend_profile_color(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
    (void)context; (void)request; (void)result;
    return PORT_NOT_IMPLEMENTED;
}
PortStatus port_frontend_profile_save(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
    (void)context; (void)request; (void)result;
    return PORT_NOT_IMPLEMENTED;
}
PortStatus port_frontend_controls_bind(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 if(!port_valid(context,request,result) || request->option_id>=PORT_FRONTEND_BUTTON_COUNT ||
 (request->value!=PORT_FRONTEND_UNBOUND && (request->value>=PORT_ACTION_COUNT ||
 !(PORT_FRONTEND_RADIAL_ACTIONS & PORT_ACTION_BIT(request->value))))) return PORT_INVALID_ARGUMENT;
 request->state->ports[request->port].bindings[request->option_id]=(uint8_t)request->value;
 return done(request,result,request->value);
}
PortStatus port_frontend_controls_sensitivity(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 if(!port_valid(context,request,result) || request->value>10 || request->value<1) return PORT_INVALID_ARGUMENT;
 request->state->ports[request->port].sensitivity=(uint8_t)request->value;
 return done(request,result,request->value);
}
PortStatus port_frontend_controls_invert(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 if(!port_valid(context,request,result) || request->value>1) return PORT_INVALID_ARGUMENT;
 request->state->ports[request->port].invert=(uint8_t)request->value;
 return done(request,result,request->value);
}
PortStatus port_frontend_controls_assist(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 if(!port_valid(context,request,result) || request->value>4) return PORT_INVALID_ARGUMENT;
 request->state->ports[request->port].assist=(uint8_t)request->value;
 return done(request,result,request->value);
}
PortStatus port_frontend_controls_slowdown(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 if(!port_valid(context,request,result) || request->value>1) return PORT_INVALID_ARGUMENT;
 request->state->ports[request->port].slowdown=(uint8_t)request->value;
 return done(request,result,request->value);
}
PortStatus port_frontend_controls_auto_vertical(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 if(!port_valid(context,request,result) || request->value>1) return PORT_INVALID_ARGUMENT;
 request->state->ports[request->port].auto_vertical=(uint8_t)request->value;
 return done(request,result,request->value);
}
PortStatus port_frontend_pad_prompt_update(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 PortFrontendPort *port; unsigned effective;
 if(!port_valid(context,request,result) || (request->value!=PORT_PAD_AUTO &&
 request->value!=PORT_PAD_THREE && request->value!=PORT_PAD_SIX) ||
 context->inputs[request->port].connected>1) return PORT_INVALID_ARGUMENT;
 effective=request->value?request->value:context->inputs[request->port].detected_pad;
 if(context->inputs[request->port].connected && effective!=PORT_PAD_THREE && effective!=PORT_PAD_SIX)
  return PORT_UNSUPPORTED;
 port=&request->state->ports[request->port];
 request->state->config.pad_kind[request->port]=(uint8_t)request->value;
 port->effective_pad=context->inputs[request->port].connected?(uint8_t)effective:0;
 if(!port->effective_pad) {
  port->radial_open=0; port->radial_mask=0; port->radial_selected=PORT_FRONTEND_UNBOUND;
  port->start_armed=0; port->start_active=0; port->hold_fired=0;
  request->state->ready_mask=0;
 }
 return done(request,result,port->effective_pad);
}
PortStatus port_frontend_start_gesture(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 PortFrontendPort *port; uint32_t action=0;
 if(!connected(context,request,result) || request->option_id>PORT_START_HELD) return PORT_INVALID_ARGUMENT;
 port=&request->state->ports[request->port];
 if(request->option_id==PORT_START_PRESS) {
  if(port->start_active) return PORT_INVALID_ARGUMENT;
  if(port->start_armed) {
   if(request->held_ticks!=0) return PORT_INVALID_ARGUMENT;
   port->gesture_id=request->gesture_id; port->held_ticks=0;
   port->start_active=1; port->start_armed=0; port->hold_fired=0;
  }
 } else if(port->start_active) {
  if(request->gesture_id!=port->gesture_id || request->held_ticks<port->held_ticks)
   return PORT_INVALID_ARGUMENT;
  port->held_ticks=request->held_ticks;
  if(!port->hold_fired && request->held_ticks>=request->state->hold_threshold_ticks) {
   port->hold_fired=1; action=PORT_ACTION_BIT(PORT_ACTION_PAUSE);
  }
  if(request->option_id==PORT_START_RELEASE) {
   if(!port->hold_fired) { radial_begin(port); action=PORT_ACTION_BIT(PORT_ACTION_RADIAL); }
   port->start_active=0; port->start_armed=1;
  }
 } else if(request->option_id==PORT_START_RELEASE) port->start_armed=1;
 return done(request,result,action);
}
PortStatus port_frontend_radial_open(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 if(!connected(context,request,result)) return PORT_INVALID_ARGUMENT;
 radial_begin(&request->state->ports[request->port]);
 return done(request,result,request->state->ports[request->port].radial_mask);
}
PortStatus port_frontend_radial_snapshot(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 if(!connected(context,request,result) || !request->state->ports[request->port].radial_open)
  return PORT_INVALID_ARGUMENT;
 return done(request,result,request->state->ports[request->port].radial_mask);
}
PortStatus port_frontend_radial_select(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 PortFrontendPort *port;
 if(!connected(context,request,result) || request->value>=PORT_ACTION_COUNT) return PORT_INVALID_ARGUMENT;
 port=&request->state->ports[request->port];
 if(!port->radial_open || !(port->radial_mask & PORT_ACTION_BIT(request->value))) return PORT_INVALID_ARGUMENT;
 port->radial_selected=(uint8_t)request->value;
 return done(request,result,PORT_ACTION_BIT(request->value));
}
PortStatus port_frontend_radial_release(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 PortFrontendPort *port; uint32_t action=0;
 if(!connected(context,request,result)) return PORT_INVALID_ARGUMENT;
 port=&request->state->ports[request->port];
 if(port->radial_open && port->radial_selected<PORT_ACTION_COUNT)
  action=PORT_ACTION_BIT(port->radial_selected);
 port->radial_open=0; port->radial_mask=0; port->radial_selected=PORT_FRONTEND_UNBOUND;
 return done(request,result,action);
}
PortStatus port_frontend_radial_full_mode(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 if(!port_valid(context,request,result) || request->value>1) return PORT_INVALID_ARGUMENT;
 request->state->ports[request->port].full_radial=(uint8_t)request->value;
 return done(request,result,request->value);
}
PortStatus port_frontend_six_button_shortcut(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 unsigned action;
 if(!connected(context,request,result) || request->option_id<PORT_BUTTON_X ||
 request->option_id>PORT_BUTTON_Z) return PORT_INVALID_ARGUMENT;
 if(request->state->ports[request->port].effective_pad!=PORT_PAD_SIX) return PORT_UNSUPPORTED;
 action=request->state->ports[request->port].bindings[request->option_id];
 return done(request,result,action<PORT_ACTION_COUNT?PORT_ACTION_BIT(action):0);
}
PortStatus port_frontend_settings_performance(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 PortFrontendQuality next;
 if(!valid(context,request,result) ||
 (request->state->menu!=PORT_MENU_MAIN && request->state->menu!=PORT_MENU_LOBBY) ||
 request->option_id>PORT_QUALITY_RESOLUTION || request->value>1) return PORT_INVALID_ARGUMENT;
 next=request->state->quality;
 switch(request->option_id) {
 case PORT_QUALITY_TEXTURES: next.textures_enabled=(uint8_t)request->value; break;
 case PORT_QUALITY_LIGHTING: next.lighting_mode=(uint8_t)request->value; break;
 case PORT_QUALITY_RESOLUTION: next.resolution=(uint8_t)request->value; break;
 default: return PORT_INVALID_ARGUMENT;
 }
 next.configured_mask |= (uint8_t)(1u<<request->option_id);
 request->state->quality=next; request->state->ready_mask=0;
 return done(request,result,request->value);
}
PortStatus port_frontend_settings_sandbox(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 if(!lobby(context,request,result) || request->value>1) return PORT_INVALID_ARGUMENT;
 request->state->sandbox_cycle=(uint8_t)request->value; request->state->ready_mask=0;
 return done(request,result,request->value);
}
PortStatus port_frontend_settings_vehicles(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
    (void)context; (void)request; (void)result;
    return PORT_NOT_IMPLEMENTED;
}
PortStatus port_frontend_settings_score(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 if(!lobby(context,request,result) || !score_valid(request->value)) return PORT_INVALID_ARGUMENT;
 request->state->score_limit=request->value; request->state->ready_mask=0;
 return done(request,result,request->value);
}
PortStatus port_frontend_settings_skill(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 if(!lobby(context,request,result) || request->value>3) return PORT_INVALID_ARGUMENT;
 request->state->config.difficulty=(uint8_t)request->value; request->state->ready_mask=0;
 return done(request,result,request->value);
}
PortStatus port_frontend_settings_suicide(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 if(!lobby(context,request,result) || request->value>1) return PORT_INVALID_ARGUMENT;
 request->state->suicide=(uint8_t)request->value; request->state->ready_mask=0;
 return done(request,result,request->value);
}
PortStatus port_frontend_settings_ladders(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 if(!lobby(context,request,result) || request->value>1) return PORT_INVALID_ARGUMENT;
 request->state->ladders=(uint8_t)request->value; request->state->ready_mask=0;
 return done(request,result,request->value);
}
PortStatus port_frontend_settings_pistol(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 if(!lobby(context,request,result) || request->value>1) return PORT_INVALID_ARGUMENT;
 request->state->pistol=(uint8_t)request->value; request->state->ready_mask=0;
 return done(request,result,request->value);
}
PortStatus port_frontend_settings_start_weapons(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
 PortConfig next;
 if(!lobby(context,request,result) || request->option_id>1 || request->value>255) return PORT_INVALID_ARGUMENT;
 next=request->state->config;
 if(request->option_id==0) next.first_weapon=(uint8_t)request->value;
 else next.second_weapon=(uint8_t)request->value;
 if(port_config_validate(&next)!=PORT_OK) return PORT_INVALID_ARGUMENT;
 request->state->config=next; request->state->ready_mask=0;
 return done(request,result,request->value);
}
PortStatus port_frontend_pause_enter(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
    (void)context; (void)request; (void)result;
    return PORT_NOT_IMPLEMENTED;
}
PortStatus port_frontend_pause_resume(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
    (void)context; (void)request; (void)result;
    return PORT_NOT_IMPLEMENTED;
}
PortStatus port_frontend_pause_restart(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
    (void)context; (void)request; (void)result;
    return PORT_NOT_IMPLEMENTED;
}
PortStatus port_frontend_pause_quit(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
    (void)context; (void)request; (void)result;
    return PORT_NOT_IMPLEMENTED;
}
PortStatus port_frontend_save_encode(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
    (void)context; (void)request; (void)result;
    return PORT_NOT_IMPLEMENTED;
}
PortStatus port_frontend_save_decode(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
    (void)context; (void)request; (void)result;
    return PORT_NOT_IMPLEMENTED;
}
PortStatus port_frontend_save_commit(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
    (void)context; (void)request; (void)result;
    return PORT_NOT_IMPLEMENTED;
}
PortStatus port_frontend_save_recover(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result)
{
    (void)context; (void)request; (void)result;
    return PORT_NOT_IMPLEMENTED;
}
