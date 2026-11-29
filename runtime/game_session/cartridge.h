#ifndef GAME_CARTRIDGE_H
#define GAME_CARTRIDGE_H

#include <stdbool.h>
#include <stdint.h>

enum {
    GAME_PROGRAM_OFFSET = 0x1000,
    GAME_HELD_WEAPONS_OFFSET = 0x18000,
    GAME_DIRECTORY_OFFSET = 0x1f000,
    GAME_COLD_CODE_OFFSET = 0x1f200,
    GAME_DATA_OFFSET = 0x35800,
    GAME_ROM_LIMIT = 0x400000,
    GAME_BANKED_ROM_LIMIT = 0x1000000,
    GAME_FIXED_BYTES = 0x380000,
    GAME_WINDOW_BYTES = 0x80000,
    GAME_STREAM_DATA_END = 0xf00000,
    GAME_STREAM_PREVIEW_PAGE = 30,
    GAME_MAP_COUNT = 19
};

typedef enum {
    GAME_WORLD = 1, GAME_TEXTURES, GAME_HIERARCHY, GAME_COLLISION,
    GAME_SPAWNS, GAME_RULES, GAME_UI, GAME_AUDIO, GAME_SPRITES, GAME_PROFILE, GAME_PICKUPS,
    GAME_SPRITE_DIMENSIONS, GAME_FIRST_PERSON, GAME_POSE_SCHEDULE,
    GAME_VEHICLE_RULES, GAME_VEHICLE_PLACEMENTS,
    GAME_ACTOR_SPRITES, GAME_ACTOR_DIMENSIONS, GAME_ACTOR_SCHEDULE, GAME_SKY, GAME_MENU_RING, GAME_GRENADE_FX, GAME_MUZZLE_FX,
    GAME_TITLE_BADGE, GAME_HELD_WEAPONS, GAME_OBJECTIVES, GAME_MAP_PREVIEW, GAME_TELEPORTERS, GAME_LADDERS,
    GAME_ASSET_COUNT
} GameAsset;

typedef struct {
    const uint8_t *data;
    uint32_t bytes;
    uint8_t page;
} GameSlice;

typedef struct {
    GameSlice assets[GAME_ASSET_COUNT];
    uint32_t map_id;
} GameCartridge;

/* Validates the cartridge directory and bounds. Readers validate payloads. */
bool game_cartridge_open(const uint8_t *rom, uint32_t bytes, GameCartridge *out);

#endif
