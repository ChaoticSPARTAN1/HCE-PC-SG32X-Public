#ifndef VIEWER_CAMERA_H
#define VIEWER_CAMERA_H
#include <stdint.h>
#include "view.h"
typedef enum { VIEWER_FLIGHT_OK=0, VIEWER_FLIGHT_INVALID, VIEWER_FLIGHT_RANGE } ViewerFlightStatus;
typedef struct {int8_t forward,strafe,yaw,pitch;} ViewerFlightCommand;
typedef struct {
 int32_t linear_q16_per_second;
 uint32_t angular_turn32_per_second,pitch_limit_turn32;
} ViewerFlightRates;
typedef struct {
 uint32_t tag,yaw_turn32;
 int32_t pitch_turn32;
 ViewCamera initial,current;
} ViewerFlightState;
_Static_assert(sizeof(ViewerFlightState)<=128,"Fixed flight state per inspection view");
/* Source-supplied initial camera is preserved exactly. Horizontal navigation preserves world-Z while looking up/down.
   This is not source player physics, collision, source speed or gameplay.
   Non-OK operations leave caller state/output unchanged. dt is Q16 seconds in
   [0,65536]; rates are explicit positive engineering parameters. One complete
   turn is 2^32 angular units; pitch_limit must be less than a quarter turn.
   Commands each lie in [-1,1]. Forward+strafe is intentionally not normalized.
   yaw/pitch are relative to the initial camera's orthonormal source frame.
   Caller snapshots current into a separate immutable render-frame camera. */
ViewerFlightStatus viewer_flight_initialize(const ViewCamera *initial,ViewerFlightState *out);
ViewerFlightStatus viewer_flight_step(ViewerFlightState *state,const ViewerFlightCommand *command,
                                    const ViewerFlightRates *rates,uint32_t dt_q16,ViewCamera *out);
#endif
