#ifndef PORT_COLLISION_H
#define PORT_COLLISION_H
#include "types.h"
typedef struct { int32_t origin[3]; int32_t direction[3]; int32_t extent[3]; uint16_t actor_id; uint16_t cell_id; } PortCollisionRequest;
typedef struct { uint32_t sequence; uint32_t produced; } PortCollisionResult;
PortStatus port_collision_trace(PortContext *context, const PortCollisionRequest *request, PortCollisionResult *result);
PortStatus port_collision_sweep(PortContext *context, const PortCollisionRequest *request, PortCollisionResult *result);
PortStatus port_collision_capsule_world(PortContext *context, const PortCollisionRequest *request, PortCollisionResult *result);
PortStatus port_collision_ground_support(PortContext *context, const PortCollisionRequest *request, PortCollisionResult *result);
PortStatus port_collision_slope_support(PortContext *context, const PortCollisionRequest *request, PortCollisionResult *result);
PortStatus port_collision_bridge_support(PortContext *context, const PortCollisionRequest *request, PortCollisionResult *result);
PortStatus port_collision_overhang_test(PortContext *context, const PortCollisionRequest *request, PortCollisionResult *result);
PortStatus port_collision_projectile_test(PortContext *context, const PortCollisionRequest *request, PortCollisionResult *result);
PortStatus port_collision_vehicle_sweep(PortContext *context, const PortCollisionRequest *request, PortCollisionResult *result);
PortStatus port_collision_sprite_depth_test(PortContext *context, const PortCollisionRequest *request, PortCollisionResult *result);
PortStatus port_collision_material_query(PortContext *context, const PortCollisionRequest *request, PortCollisionResult *result);
#endif
