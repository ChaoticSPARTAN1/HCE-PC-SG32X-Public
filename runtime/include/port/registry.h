#ifndef PORT_REGISTRY_H
#define PORT_REGISTRY_H
#include "types.h"
PortStatus port_map_get(uint16_t id, const PortMap **out);
PortStatus port_weapon_get(uint16_t id, const PortNamedId **out);
PortStatus port_vehicle_get(uint16_t id, const PortNamedId **out);
PortStatus port_grenade_get(uint16_t id, const PortNamedId **out);
PortStatus port_roster_validate(const PortRoster *roster, uint8_t *human_views);
PortStatus port_config_validate(const PortConfig *config);
#endif
