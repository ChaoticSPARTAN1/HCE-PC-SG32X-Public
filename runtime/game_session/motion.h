#ifndef GAME_MOTION_H
#define GAME_MOTION_H

#include <stdbool.h>
#include "ladder.h"
#include "navigation_collision.h"
#include "viewer_camera.h"

typedef struct {
    const NavCollision *tree;
    ViewerFlightRates rates;
    uint32_t radius, half_segment, eye_to_center;
    uint32_t step_time_q16, settle_q16;
    GameLadders ladders;
    uint8_t ladder_mode;
} GameMotion;

/* Reads source spawn records and validates their standing capsules. */
bool game_spawns_open(const uint8_t *data, uint32_t bytes, const GameMotion *motion,
                      ViewCamera *cameras, uint16_t capacity, uint16_t *count, uint8_t *ctf_teams);
bool game_spawns_open_mode(const uint8_t *data, uint32_t bytes, const GameMotion *motion,
                           ViewCamera *cameras, uint16_t capacity, uint16_t *count, uint8_t *ctf_teams,
                           unsigned mode);
/* Known-space collision policy used by the navigation baseline. */
bool game_motion_move(void *context, ViewerFlightState *flight,
                      const ViewerFlightCommand *command);
bool game_motion_blocked(void *context, const int32_t start[3], const int32_t end[3]);
bool game_motion_projectile_contact(void *context, const int32_t start[3], const int32_t end[3], int32_t hit[3]);
/* Conservative capsule visibility, including slopes and overhangs. */
bool game_motion_route_clear(void *context, const int32_t start[3], const int32_t end[3]);
bool game_motion_teleport_clear(void *context, void *vehicles, const int32_t eye[3]);

#endif
