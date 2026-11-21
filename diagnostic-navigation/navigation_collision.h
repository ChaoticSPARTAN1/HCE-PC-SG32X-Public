#ifndef NAVIGATION_COLLISION_H
#define NAVIGATION_COLLISION_H
#include <stdint.h>
#define NAV_COLLISION_FREE UINT32_C(0x80000000)
#define NAV_COLLISION_SOLID UINT32_C(0xffffffff)
typedef enum { NAV_COLLISION_OK=0,NAV_COLLISION_INVALID,NAV_COLLISION_LIMIT } NavCollisionStatus;
typedef struct {const uint8_t *data;uint32_t bytes,nodes,planes,node_offset,plane_offset,margin,tag;} NavCollision;
typedef struct {uint32_t blocked,fraction_q16,initial_overlap,visited;} NavCollisionHit;
/* NCB1 big-endian packet; source leaf IDs must be collapsed to FREE explicitly.
 * The validated packet must remain immutable and alive. Invalid calls preserve out. */
NavCollisionStatus nav_collision_open(const uint8_t *packet,uint32_t bytes,NavCollision *out);
/* Upright capsule centers and extents are Q16 in source XYZ, vertical axis Z.
 * radius <=4 units, halfsegment <=8 units, coordinates within +/-2048 units.
 * Conservative blocked interval; caller may reject movement. No sliding/physics.
 * LIMIT or INVALID must be treated as blocked by caller; hit remains unchanged. */
NavCollisionStatus nav_collision_sweep(const NavCollision *tree,const int32_t start[3],
 const int32_t end[3],uint32_t radius,uint32_t halfsegment,NavCollisionHit *hit);
#endif
