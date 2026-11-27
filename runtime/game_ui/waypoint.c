#include "waypoint.h"

static unsigned magnitude(int value)
{
    return value < 0 ? (unsigned)-(int64_t)value : (unsigned)value;
}

uint32_t game_ui_integer_sqrt(uint32_t value)
{
    uint32_t result = 0;
    uint32_t bit = 1u << 30;
    while (bit > value) bit >>= 2;
    while (bit) {
        if (value >= result + bit) {
            value -= result + bit;
            result = (result >> 1) + bit;
        } else {
            result >>= 1;
        }
        bit >>= 2;
    }
    return result;
}

/* Direction indices follow the source arrow's downward resting orientation. */
static unsigned arrow_art(int x, int y)
{
    unsigned ax = magnitude(x), ay = magnitude(y);
    if (ax * 256u < ay * 106u) return y < 0 ? 4 : 0;
    if (ay * 256u < ax * 106u) return x < 0 ? 6 : 2;
    if (x < 0) return y < 0 ? 5 : 7;
    return y < 0 ? 3 : 1;
}

GameUiWaypoint game_ui_place_waypoint(unsigned kind, int x, int y, int projectable, int occluded,
                                     unsigned width, unsigned height, unsigned distance_tenths)
{
    if (kind < GAME_UI_GOAL_HOME || kind > GAME_UI_GOAL_HILL ||
        width > 320 || height > 224 || width < 24 || height < 24)
        return (GameUiWaypoint){0};

    while (magnitude(x) > 1024 || magnitude(y) > 1024) {
        x /= 2;
        y /= 2;
    }
    /* The original 640x480 margins are 20 pixels on each edge. */
    unsigned rx = width / 2 - 10;
    unsigned ry = height / 2 - 10;
    int dx = x * 64 / (int)rx;
    int dy = y * 64 / (int)ry;
    unsigned distance = (unsigned)(dx * dx) + (unsigned)(dy * dy);
    unsigned sprite_kind = kind == GAME_UI_GOAL_HILL ? GAME_UI_GOAL_HOME : kind;
    unsigned art = occluded ? GAME_UI_WAYPOINT_FRAMES : GAME_UI_WAYPOINT_ARROWS + sprite_kind;
    if (!projectable || distance >= 64u * 64u) {
        if (!distance) {
            y = (int)ry;
        } else {
            unsigned norm = game_ui_integer_sqrt(distance);
            if (norm * norm < distance) ++norm;
            x = x * 64 / (int)norm;
            y = y * 64 / (int)norm;
        }
        if (x > (int)rx) x = (int)rx;
        if (x < -(int)rx) x = -(int)rx;
        if (y > (int)ry) y = (int)ry;
        if (y < -(int)ry) y = -(int)ry;
        art = 1 + arrow_art(x, y);
        distance_tenths = 0;
    }
    return (GameUiWaypoint){(int16_t)(x + (int)width / 2), (int16_t)(y + (int)height / 2),
                            (uint16_t)(distance_tenths > 9999 ? 9999 : distance_tenths), (uint8_t)art};
}
