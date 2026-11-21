#ifndef GAME_UI_WAYPOINT_H
#define GAME_UI_WAYPOINT_H

#include "game_ui.h"

enum { GAME_UI_WAYPOINT_SIZE = 16, GAME_UI_WAYPOINT_ARROWS = 8,
       GAME_UI_WAYPOINT_FRAMES = 12,
       GAME_UI_WAYPOINT_FRAME_BYTES = GAME_UI_WAYPOINT_SIZE * GAME_UI_WAYPOINT_SIZE / 4,
       GAME_UI_WAYPOINT_HEADER = 12,
       GAME_UI_WAYPOINT_ART = GAME_UI_WAYPOINT_HEADER + GAME_UI_WAYPOINT_FRAMES * GAME_UI_WAYPOINT_FRAME_BYTES,
       GAME_UI_WAYPOINT_BYTES = GAME_UI_WAYPOINT_ART + 4 * 256 };

uint32_t game_ui_integer_sqrt(uint32_t value);
GameUiWaypoint game_ui_place_waypoint(unsigned kind, int x, int y, int projectable, int occluded,
                                     unsigned width, unsigned height, unsigned distance_tenths);

#endif
