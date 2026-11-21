#ifndef GAME_LADDER_H
#define GAME_LADDER_H

#include <stdbool.h>
#include <stdint.h>

enum {
    GAME_LADDER_LIFT = 0,
    GAME_LADDER_CLASSIC = 1
};

typedef struct {
    const uint8_t *rows;
    unsigned count;
} GameLadders;

typedef struct {
    int32_t normal_x, normal_y;
    int32_t distance_q16, lower_feet_q16, upper_feet_q16;
} GameLadderContact;

bool game_ladders_open(const uint8_t *data, uint32_t bytes, GameLadders *out);
bool game_ladder_contact(const GameLadders *ladders, const int32_t eye[3],
                         int32_t feet_q16, uint32_t radius, GameLadderContact *out);

#endif
