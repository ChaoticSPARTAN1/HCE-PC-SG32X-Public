#ifndef GAMEPLAY_SPRITES_H
#define GAMEPLAY_SPRITES_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "raster.h"

enum {
    GAME_SPRITE_WEAPON = 0,
    GAME_SPRITE_PLAYER = 1,
    GAME_SPRITE_PICKUP = 2,
    GAME_SPRITE_VEHICLE = 3,
    GAME_SPRITE_PALETTE_MAX = 67,
    GAME_ARMOR_COLORS = 18,
    GAME_ACTOR_BASE_POSES = 6,
    GAME_ACTOR_MOVE_POSES = 10,
    GAME_ACTOR_MAX_POSES = 18,
    GAME_SPRITE_COUNT_MAX = 512
};

typedef struct {
    const uint8_t *data;
    uint16_t count, colors;
    uint32_t directory;
} GameSpriteBank;

typedef struct {
    const uint8_t *pixels;
    uint16_t width, height;
    uint8_t row_spans;
} GameSprite;

typedef struct {
    const uint8_t *data;
    uint16_t count;
} GameSpriteDimensions;

typedef struct {
    const uint8_t *data;
    uint16_t count;
} GamePoseSchedule;

typedef struct {
    int32_t width_q16, height_q16, center_right_q16, center_up_q16;
} GameSpriteSize;

bool game_sprites_open(const uint8_t *packet, size_t bytes, GameSpriteBank *out);
bool game_sprite_find(const GameSpriteBank *bank, uint8_t kind, uint8_t id,
                      uint8_t angle, GameSprite *out);
void game_sprite_unpack(const GameSprite *sprite, uint8_t *out);
bool game_sprite_dimensions_open(const uint8_t *packet, size_t bytes, const GameSpriteBank *bank,
                                 GameSpriteDimensions *out);
bool game_sprite_size(const GameSpriteDimensions *dimensions, uint8_t kind, uint8_t id,
                      uint8_t angle, GameSpriteSize *out);
bool game_pose_schedule_open(const uint8_t *packet, size_t bytes, const GameSpriteBank *bank,
                             GamePoseSchedule *out);
/* Return a sampled frame key. Idle key zero also covers unavailable/expired clips. */
uint8_t game_pose_frame(const GamePoseSchedule *schedule, uint8_t weapon, uint8_t action,
                        uint32_t elapsed_ticks);
uint8_t game_pose_hot_frame(const GamePoseSchedule *schedule, uint8_t weapon, uint8_t action,
                            uint32_t elapsed_ticks);
bool game_actor_schedule_open(const uint8_t *packet, size_t bytes, const GameSpriteBank *bank,
                              GamePoseSchedule *out);
uint16_t game_actor_duration(const GamePoseSchedule *schedule, uint8_t stance);
uint8_t game_actor_frame(const GamePoseSchedule *schedule, uint8_t stance, uint8_t direction,
                         uint32_t elapsed_ticks);
/* Install-time sprite colors map onto an active scene palette. Index 0 is transparent. */
uint8_t game_sprite_palette_index(uint16_t source, const uint16_t *palette, unsigned count);
bool game_sprite_remap(const GameSpriteBank *bank, const uint16_t *palette,
                       uint16_t count, uint8_t remap[GAME_SPRITE_PALETTE_MAX]);
bool game_actor_remaps(const GameSpriteBank *bank, const GamePoseSchedule *schedule,
                       const uint16_t *palette, uint16_t count,
                       uint8_t remaps[GAME_ARMOR_COLORS][GAME_SPRITE_PALETTE_MAX]);
/* Source index zero is transparent. Optional depth is 65535-clear, near smaller. */
enum {
    GAME_SPRITE_FX_NONE = 0,
    GAME_SPRITE_FX_SHIELD_HIT = 1,
    GAME_SPRITE_FX_OVERSHIELD = 2,
    GAME_SPRITE_FX_SHIELD_RECHARGE = 4,
    GAME_SPRITE_FX_CAMO = 8,
    GAME_SPRITE_FX_ARM_MASK = 16,
    GAME_SPRITE_FX_SHIELD_DEPLETED = 32
};

typedef struct {
    uint8_t flags;
    uint8_t phase;
    uint8_t wipe_y;
    uint8_t armor_min;
    uint8_t armor_max;
    uint8_t shield_ink[3];
    uint8_t overshield_ink[3];
    uint8_t camo_edge_ink;
    const uint8_t *noise_16x16;
} GameSpriteFx;

/* Output-resolution weapon draw into a validated framebuffer viewport. */
void game_sprite_blit_overlay(const GameSprite *sprite, const uint8_t *remap, volatile uint8_t *color,
                              unsigned stride, unsigned width, unsigned height, const RasterHooks *hooks);
void game_sprite_blit_overlay_fx(const GameSprite *sprite, const uint8_t *remap, volatile uint8_t *color,
                                 unsigned stride, unsigned width, unsigned height,
                                 const GameSpriteFx *fx, const RasterHooks *hooks);
void game_sprite_blit(const GameSprite *sprite, const uint8_t *remap,
                      volatile uint8_t *color, uint16_t *depth, unsigned width, unsigned height,
                      int x, int y, unsigned draw_width, unsigned draw_height, uint16_t z);
void game_sprite_blit_serviced(const GameSprite *sprite, const uint8_t *remap,
                              volatile uint8_t *color, uint16_t *depth, unsigned width, unsigned height,
                              int x, int y, unsigned draw_width, unsigned draw_height,
                              uint16_t z, const RasterHooks *hooks);
void game_sprite_blit_fx(const GameSprite *sprite, const uint8_t *remap,
                         volatile uint8_t *color, uint16_t *depth, unsigned width, unsigned height,
                         int x, int y, unsigned draw_width, unsigned draw_height,
                         uint16_t z, const GameSpriteFx *fx, const RasterHooks *hooks);

#endif
