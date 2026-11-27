#ifndef GAME_NEEDLER_AMMO_H
#define GAME_NEEDLER_AMMO_H

#include "sprites.h"

enum {
    NEEDLER_WIDTH = 160,
    NEEDLER_HEIGHT = 112,
    NEEDLER_PATCH_MAX = 4096,
    NEEDLER_ROUNDS = 20,
    NEEDLER_PINK_RGB555 = 0x723f
};

typedef struct {
    const uint8_t *data;
    unsigned count;
    uint8_t emissive_index;
} NeedlerAmmo;

typedef struct {
    uint8_t pixels[NEEDLER_PATCH_MAX];
    uint8_t x, y, width, height;
    uint8_t pose, rounds, valid;
} NeedlerView;

bool first_person_open(const uint8_t *data, uint32_t bytes, GameSpriteBank *bank, NeedlerAmmo *ammo);
bool needler_ammo_patch(const NeedlerAmmo *ammo, NeedlerView *view, unsigned pose, unsigned rounds,
                        GameSprite *patch, unsigned *out_x, unsigned *out_y);

#endif
