#include <assert.h>
#include <string.h>
#include "port/registry.h"
int main(void) {
 const PortMap *map=0; const PortNamedId *item=0; unsigned h,b,i;
 const char *ids[19]={"beavercreek","hangemhigh","chillout","prisoner","wizard","damnation","bloodgulch","sidewinder","ratrace","carousel","longest","putput","boardingaction","dangercanyon","icefields","timberland","gephyrophobia","deathisland","infinity"};
 for(i=0;i<19;i++) { assert(port_map_get((uint16_t)i,&map)==PORT_OK);
 assert(map->id==i && strcmp(map->cache_id,ids[i])==0 && map->edition==(i<13?0:1)); }
 assert(port_map_get(19,&map)==PORT_INVALID_ARGUMENT);
 assert(port_map_get(65535,&map)==PORT_INVALID_ARGUMENT);
 assert(port_map_get(0,0)==PORT_INVALID_ARGUMENT);
 for(i=0;i<10;i++) assert(port_weapon_get((uint16_t)i,&item)==PORT_OK && item->id==i);
 assert(port_weapon_get(10,&item)==PORT_INVALID_ARGUMENT);
 assert(port_weapon_get(255,&item)==PORT_INVALID_ARGUMENT);
 for(i=0;i<8;i++) assert(port_vehicle_get((uint16_t)i,&item)==PORT_OK && item->id==i);
 assert(port_vehicle_get(8,&item)==PORT_INVALID_ARGUMENT);
 assert(port_grenade_get(0,&item)==PORT_OK && strcmp(item->name,"FRAGMENTATION")==0);
 assert(port_grenade_get(1,&item)==PORT_OK && strcmp(item->name,"PLASMA")==0);
 assert(port_grenade_get(2,&item)==PORT_INVALID_ARGUMENT);
 for(h=1;h<=2;h++) for(b=0;b<=4-h;b++) {
  PortRoster r={0}; uint8_t views=99;
  for(i=0;i<h;i++) {r.slots[i].kind=PORT_HUMAN;r.slots[i].port=(uint8_t)i;}
  for(i=h;i<h+b;i++) r.slots[i].kind=PORT_BOT;
  assert(port_roster_validate(&r,&views)==PORT_OK && views==h);
 }
 for(b=0;b<=4;b++) {
  PortRoster r={0}; uint8_t views=99; r.mode=PORT_TEST_ATTRACT;
  for(i=0;i<b;i++) r.slots[i].kind=PORT_BOT;
  assert(port_roster_validate(&r,&views)==PORT_OK && views==0);
  r.mode=PORT_PLAY;views=99;
  assert(port_roster_validate(&r,&views)==PORT_INVALID_ARGUMENT && views==99);
 }
 { PortRoster r={0}; uint8_t views=99;
   r.slots[3].kind=PORT_HUMAN;r.slots[3].port=1;
   assert(port_roster_validate(&r,&views)==PORT_OK && views==1);
   r.slots[0].kind=PORT_HUMAN;r.slots[0].port=1;
   assert(port_roster_validate(&r,&views)==PORT_INVALID_ARGUMENT);
   r.slots[0].port=0;assert(port_roster_validate(&r,&views)==PORT_OK && views==2);
   r.slots[2].kind=PORT_HUMAN;r.slots[2].port=2;
   assert(port_roster_validate(&r,&views)==PORT_INVALID_ARGUMENT);
   r.slots[2].kind=99;assert(port_roster_validate(&r,&views)==PORT_INVALID_ARGUMENT);
   r.slots[2].kind=PORT_EMPTY;r.mode=PORT_TEST_ATTRACT;
   assert(port_roster_validate(&r,&views)==PORT_INVALID_ARGUMENT);
   assert(port_roster_validate(0,&views)==PORT_INVALID_ARGUMENT);
   assert(port_roster_validate(&r,0)==PORT_INVALID_ARGUMENT);
 }
 { PortConfig c={0}; c.second_weapon=255;c.vehicle_sprites_required=1;
   c.pad_kind[0]=PORT_PAD_THREE;c.pad_kind[1]=PORT_PAD_SIX;
   for(i=0;i<19;i++) { c.map_id=(uint8_t)i;assert(port_config_validate(&c)==PORT_OK); }
   c.map_id=19;assert(port_config_validate(&c)==PORT_INVALID_ARGUMENT);c.map_id=0;
   c.second_weapon=0;assert(port_config_validate(&c)==PORT_INVALID_ARGUMENT);c.second_weapon=255;
   c.first_weapon=10;assert(port_config_validate(&c)==PORT_INVALID_ARGUMENT);c.first_weapon=0;
   c.vehicle_sprites_required=0;assert(port_config_validate(&c)==PORT_INVALID_ARGUMENT);c.vehicle_sprites_required=1;
   c.pad_kind[1]=4;assert(port_config_validate(&c)==PORT_INVALID_ARGUMENT);
   assert(port_config_validate(0)==PORT_INVALID_ARGUMENT);
 }
 return 0;
}
