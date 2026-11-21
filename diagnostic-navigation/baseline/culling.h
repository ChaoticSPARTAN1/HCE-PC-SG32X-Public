#ifndef CULLING_H
#define CULLING_H
#include <stdint.h>
#include "view.h"

typedef enum { CULL_READY=0, CULL_INVALID } CullStatus;
typedef enum { CULL_MAYBE=0, CULL_OUTSIDE=1 } CullResult;
typedef struct { int32_t min[3],max[3]; } CullAabb;
typedef struct {
 uint32_t tag;
 int32_t basis[9];
 int64_t camera_dot[3];
 ViewFrustum frustum;
} CullPrepared;
_Static_assert(sizeof(CullAabb)==24,"Six packed Q16 bounds");
_Static_assert(sizeof(CullPrepared)<=96,"Per-view culling reservation");

/* Use the same ViewCamera/ViewFrustum values as the renderer. Position and AABB
   bounds are signed Q16.16, basis rows Q2.30, near/far/tangents Q16.16. Accepted
   camera/frustum numeric constraints match view_prepare (viewport not needed).
   On invalid input, a non-null output is invalidated (tag=0), avoiding accidental
   reuse of the preceding frame. Initialize once per independent human view.
   Prepared storage must thereafter remain unchanged except by cull_prepare;
   it is not a serialized or untrusted asset format. No heap or hidden state. */
CullStatus cull_prepare(const ViewCamera *camera,const ViewFrustum *frustum,CullPrepared *out);

/* Only OUTSIDE permits rejecting a node. MAYBE includes touching/intersecting
   bounds, invalid/null input, numeric-range uncertainty and unsupported views.
   All int32 world bounds are accepted when min<=max. Outward Q30 division
   encloses both exact linear coordinates and view_transform's rounded Q16
   coordinates. Required camera-axis bounds outside int32 return MAYBE, never
   clamp or wrap. Depth and horizontal rejection can finish before later axes.
   A strict negative maximum distance to one common frustum plane is required.
   This is conservative frustum culling, not occlusion, PVS or geometry removal.
   A caller must still traverse/render every retained node without a face cap. */
CullResult cull_test_aabb(const CullPrepared *view,const CullAabb *bounds);
#endif
