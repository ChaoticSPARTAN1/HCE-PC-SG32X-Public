#ifndef NAVIGATION_COLLISION_H
#define NAVIGATION_COLLISION_H
#include <stdbool.h>
#include <stdint.h>
#define NAV_COLLISION_FREE UINT32_C(0x80000000)
#define NAV_COLLISION_SOLID UINT32_C(0xffffffff)
typedef enum { NAV_COLLISION_OK=0,NAV_COLLISION_INVALID,NAV_COLLISION_LIMIT } NavCollisionStatus;
typedef struct {const uint8_t *data;uint32_t bytes,nodes,planes,node_offset,plane_offset,margin,tag,material_offset,leaf_count,leaf_cluster_offset;} NavCollision;
typedef struct {uint32_t blocked,fraction_q16,initial_overlap,visited;int32_t entry_plane;} NavCollisionHit;
/* NCB1 or NCB2 big-endian packet; NCB2 preserves non-solid leaf indices and
 * appends a leaf-to-cluster uint16 table (0xFFFF = unmapped).
 * The validated packet must remain immutable and alive. Invalid calls preserve out. */
NavCollisionStatus nav_collision_open_serviced(const uint8_t *packet,uint32_t bytes,NavCollision *out, void (*poll)(void *),void *ctx);
NavCollisionStatus nav_collision_open(const uint8_t *packet,uint32_t bytes,NavCollision *out);
/* Native SH2 spatial queries require a word-aligned packet. Byte parsing can
 * inspect an unaligned packet and discards its optional certificate lookup.
 * Upright capsule centers and extents are Q16 in source XYZ, vertical axis Z.
 * radius <=4 units, halfsegment <=8 units, coordinates within +/-2048 units.
 * Conservative blocked interval; caller may reject movement. No sliding/physics.
 * LIMIT or INVALID must be treated as blocked by caller; hit remains unchanged. */
NavCollisionStatus nav_collision_sweep(const NavCollision *tree,const int32_t start[3],
 const int32_t end[3],uint32_t radius,uint32_t halfsegment,NavCollisionHit *hit);
/* Decode the limiting source partition plane normal facing clear space.
 * UINT8_MAX means unknown material. Without a valid limiting plane and a
 * version-2 packet, this also leaves the normal unchanged. */
uint8_t nav_collision_material(const NavCollision *tree,const NavCollisionHit *hit,int32_t normal_q30[3]);
/* Zero-radius, zero-margin early-out BSP line-of-sight test along [start, end].
 * Returns true if the segment is clear of SOLID leaves; returns false immediately
 * on the first SOLID leaf hit or on invalid/limit inputs. */
bool nav_collision_los_clear(const NavCollision *tree,const int32_t start[3],const int32_t end[3]);
/* Walk NCB2 nodes3d to a non-solid leaf and return its uint16 cluster index.
 * Returns -1 for NCB1, solid leaves, unmapped (0xFFFF) leaves, out-of-range
 * coordinates, or points within conservative Q46 rounding error of a split plane. */
int32_t nav_collision_cluster_at(const NavCollision *tree,const int32_t point[3]);
#endif
