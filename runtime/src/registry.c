#include "port/registry.h"
static const PortMap maps[PORT_MAP_COUNT] = {
 {0, 0, "beavercreek", "Battle Creek"},
 {1, 0, "hangemhigh", "Hang 'Em High"},
 {2, 0, "chillout", "Chill Out"},
 {3, 0, "prisoner", "Prisoner"},
 {4, 0, "wizard", "Wizard"},
 {5, 0, "damnation", "Damnation"},
 {6, 0, "bloodgulch", "Blood Gulch"},
 {7, 0, "sidewinder", "Sidewinder"},
 {8, 0, "ratrace", "Rat Race"},
 {9, 0, "carousel", "Derelict"},
 {10, 0, "longest", "Longest"},
 {11, 0, "putput", "Chiron TL-34"},
 {12, 0, "boardingaction", "Boarding Action"},
 {13, 1, "dangercanyon", "Danger Canyon"},
 {14, 1, "icefields", "Ice Fields"},
 {15, 1, "timberland", "Timberland"},
 {16, 1, "gephyrophobia", "Gephyrophobia"},
 {17, 1, "deathisland", "Death Island"},
 {18, 1, "infinity", "Infinity"},
};
static const PortNamedId weapons[] = {
 {0, "PISTOL"},
 {1, "AR"},
 {2, "SNIPER"},
 {3, "ROCKET"},
 {4, "NEEDLER"},
 {5, "PLASMA"},
 {6, "SHOTGUN"},
 {7, "PPISTOL"},
 {8, "FUELROD"},
 {9, "FLAME"},
};
static const PortNamedId vehicles[] = {
 {0, "WARTHOG"},
 {1, "GHOST"},
 {2, "SCORPION"},
 {3, "BANSHEE"},
 {4, "RWARTHOG"},
 {5, "TURRET"},
 {6, "WARTHOG_MP"},
 {7, "WRAITH"},
};
static const PortNamedId grenades[] = {
 {0, "FRAGMENTATION"},
 {1, "PLASMA"},
};
PortStatus port_map_get(uint16_t id, const PortMap **out)
{
 if (!out || id >= PORT_MAP_COUNT) return PORT_INVALID_ARGUMENT;
 *out=&maps[id]; return PORT_OK;
}
PortStatus port_weapon_get(uint16_t id, const PortNamedId **out)
{
 if (!out || id >= PORT_WEAPON_COUNT) return PORT_INVALID_ARGUMENT;
 *out=&weapons[id]; return PORT_OK;
}
PortStatus port_vehicle_get(uint16_t id, const PortNamedId **out)
{
 if (!out || id >= PORT_VEHICLE_VARIANTS) return PORT_INVALID_ARGUMENT;
 *out=&vehicles[id]; return PORT_OK;
}
PortStatus port_grenade_get(uint16_t id, const PortNamedId **out)
{
 if (!out || id >= PORT_GRENADE_COUNT) return PORT_INVALID_ARGUMENT;
 *out=&grenades[id]; return PORT_OK;
}
PortStatus port_roster_validate(const PortRoster *roster, uint8_t *human_views)
{
 uint8_t humans=0, ports=0; unsigned i;
 if (!roster || !human_views || roster->mode>PORT_TEST_ATTRACT) return PORT_INVALID_ARGUMENT;
 for (i=0;i<PORT_ACTOR_CAPACITY;i++) {
  const PortActorSlot *s=&roster->slots[i];
  if (s->kind>PORT_BOT) return PORT_INVALID_ARGUMENT;
  if (s->kind==PORT_HUMAN) {
   if (s->port>=PORT_HUMAN_CAPACITY || (ports & (1u<<s->port))) return PORT_INVALID_ARGUMENT;
   ports=(uint8_t)(ports | (1u<<s->port)); humans++;
  }
 }
 if (humans>PORT_HUMAN_CAPACITY || (roster->mode==PORT_PLAY && humans==0) ||
     (roster->mode==PORT_TEST_ATTRACT && humans!=0)) return PORT_INVALID_ARGUMENT;
 *human_views=humans; return PORT_OK;
}
PortStatus port_config_validate(const PortConfig *c)
{
 unsigned i;
 if (!c || c->map_id>=PORT_MAP_COUNT || c->first_weapon>=PORT_WEAPON_COUNT ||
 (c->second_weapon!=255 && c->second_weapon>=PORT_WEAPON_COUNT) ||
 c->first_weapon==c->second_weapon || c->difficulty>3 || c->vehicle_sprites_required!=1)
  return PORT_INVALID_ARGUMENT;
 for(i=0;i<2;i++) if(c->pad_kind[i]!=PORT_PAD_AUTO &&
 c->pad_kind[i]!=PORT_PAD_THREE && c->pad_kind[i]!=PORT_PAD_SIX) return PORT_INVALID_ARGUMENT;
 return PORT_OK;
}
