#ifndef GAME_HELD_WEAPONS_H
#define GAME_HELD_WEAPONS_H

#include "sprites.h"
#include "viewer_camera.h"

typedef struct {
    const uint8_t *sockets;
    uint8_t poses;
    GameSpriteBank sprites;
    GameSpriteDimensions dimensions;
    uint8_t remap[GAME_SPRITE_PALETTE_MAX];
} GameHeldWeapons;

bool game_held_weapons_open(const uint8_t *packet, uint32_t bytes, const uint16_t *palette,
                            uint16_t colors, GameHeldWeapons *out);
bool game_held_weapon_anchor(const GameHeldWeapons *held, const ViewCamera *actor,
                             const int32_t feet[3], unsigned stance, unsigned sample, int32_t out[3]);

#endif
