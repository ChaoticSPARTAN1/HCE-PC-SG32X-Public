#ifndef PORT_VEHICLES_H
#define PORT_VEHICLES_H
#include "types.h"
typedef struct { uint32_t binding_id; uint16_t vehicle_id; uint16_t actor_id; int32_t attitude[3]; uint8_t variant; uint8_t seat; } PortVehiclesRequest;
typedef struct { uint32_t sequence; uint32_t produced; } PortVehiclesResult;
PortStatus port_vehicles_source_bind(PortContext *context, const PortVehiclesRequest *request, PortVehiclesResult *result);
PortStatus port_vehicles_spawn(PortContext *context, const PortVehiclesRequest *request, PortVehiclesResult *result);
PortStatus port_vehicles_despawn(PortContext *context, const PortVehiclesRequest *request, PortVehiclesResult *result);
PortStatus port_vehicles_respawn(PortContext *context, const PortVehiclesRequest *request, PortVehiclesResult *result);
PortStatus port_vehicles_board(PortContext *context, const PortVehiclesRequest *request, PortVehiclesResult *result);
PortStatus port_vehicles_leave(PortContext *context, const PortVehiclesRequest *request, PortVehiclesResult *result);
PortStatus port_vehicles_seat_update(PortContext *context, const PortVehiclesRequest *request, PortVehiclesResult *result);
PortStatus port_vehicles_drive(PortContext *context, const PortVehiclesRequest *request, PortVehiclesResult *result);
PortStatus port_vehicles_suspension(PortContext *context, const PortVehiclesRequest *request, PortVehiclesResult *result);
PortStatus port_vehicles_hover(PortContext *context, const PortVehiclesRequest *request, PortVehiclesResult *result);
PortStatus port_vehicles_flight(PortContext *context, const PortVehiclesRequest *request, PortVehiclesResult *result);
PortStatus port_vehicles_bank_pitch(PortContext *context, const PortVehiclesRequest *request, PortVehiclesResult *result);
PortStatus port_vehicles_tyre_update(PortContext *context, const PortVehiclesRequest *request, PortVehiclesResult *result);
PortStatus port_vehicles_turret_aim(PortContext *context, const PortVehiclesRequest *request, PortVehiclesResult *result);
PortStatus port_vehicles_mounted_fire(PortContext *context, const PortVehiclesRequest *request, PortVehiclesResult *result);
PortStatus port_vehicles_damage(PortContext *context, const PortVehiclesRequest *request, PortVehiclesResult *result);
PortStatus port_vehicles_splatter(PortContext *context, const PortVehiclesRequest *request, PortVehiclesResult *result);
PortStatus port_vehicles_occupant_update(PortContext *context, const PortVehiclesRequest *request, PortVehiclesResult *result);
PortStatus port_vehicles_source_hidden_occupant_validate(PortContext *context, const PortVehiclesRequest *request, PortVehiclesResult *result);
PortStatus port_vehicles_sprite_pose_select(PortContext *context, const PortVehiclesRequest *request, PortVehiclesResult *result);
PortStatus port_vehicles_sprite_coverage_validate(PortContext *context, const PortVehiclesRequest *request, PortVehiclesResult *result);
PortStatus port_vehicles_sprite_pivot_apply(PortContext *context, const PortVehiclesRequest *request, PortVehiclesResult *result);
PortStatus port_vehicles_sprite_near_clip(PortContext *context, const PortVehiclesRequest *request, PortVehiclesResult *result);
PortStatus port_vehicles_sprite_world_occlude(PortContext *context, const PortVehiclesRequest *request, PortVehiclesResult *result);
PortStatus port_vehicles_sprite_damage_state(PortContext *context, const PortVehiclesRequest *request, PortVehiclesResult *result);
#endif
