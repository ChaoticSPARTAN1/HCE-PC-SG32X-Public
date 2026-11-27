#ifndef GAME_UI_H
#define GAME_UI_H

#include <stddef.h>
#include <stdint.h>

enum { GAME_UI_MAPS = 19, GAME_UI_ACTORS = 4, GAME_UI_PORTS = 2, GAME_UI_TRACKER_PHASES = 12,
       GAME_UI_PREVIEW_WIDTH = 128, GAME_UI_PREVIEW_HEIGHT = 104,
       GAME_UI_PREVIEW_HEADER = 36,
       GAME_UI_PREVIEW_BYTES = GAME_UI_PREVIEW_HEADER + GAME_UI_PREVIEW_WIDTH * GAME_UI_PREVIEW_HEIGHT / 2 };
enum { GAME_UI_MENU_BASE = 240, GAME_UI_HUD_INK = 253, GAME_UI_HUD_DIM = 254,
       GAME_UI_HUD_BACK = 255 };
enum { GAME_UI_SILENT = 255, GAME_UI_CURSOR = 0, GAME_UI_FORWARD = 1,
       GAME_UI_BACK = 2, GAME_UI_DENIED = 3, GAME_UI_MUSIC_IN = 4,
       GAME_UI_MUSIC_LOOP = 5, GAME_UI_TITLE_IMPACT = 6 };

typedef enum {
    GAME_UI_TITLE, GAME_UI_LOBBY, GAME_UI_PLAY, GAME_UI_PAUSE, GAME_UI_RESULTS,
    GAME_UI_MAIN_MENU, GAME_UI_MULTIPLAYER, GAME_UI_PROFILES, GAME_UI_MAP_SELECT, GAME_UI_GAME_TYPE,
    GAME_UI_CREDITS, GAME_UI_LOADING
} GameUiScreen;

typedef enum {
    GAME_UI_NO_COMMAND, GAME_UI_START, GAME_UI_RESUME, GAME_UI_RESTART, GAME_UI_QUIT
} GameUiCommand;

enum { GAME_UI_GRENADE_SWAP = 1, GAME_UI_RELOAD = 2, GAME_UI_SWAP = 4, GAME_UI_MELEE = 8,
       GAME_UI_GRENADE = 16, GAME_UI_NEXT_WEAPON = 32, GAME_UI_ZOOM = 64, GAME_UI_CROUCH = 128 };

typedef struct {
    uint16_t held, pressed, released;
    uint8_t detected;
} GameUiPad;

enum { GAME_UI_DETAIL_LOW, GAME_UI_DETAIL_HIGH, GAME_UI_DETAIL_FAST, GAME_UI_DETAIL_COUNT };

typedef struct {
    uint8_t map, humans, bots, score_limit;
    uint8_t color[GAME_UI_PORTS];
    uint8_t textures, detail, narrow_split, minutes;
    uint8_t ctf, teams[GAME_UI_PORTS], weapon_test, team_slayer, oddball, koth;
} GameUiSetup;

typedef struct {
    GameUiSetup setup;
    uint32_t available_maps;
    int16_t scores[GAME_UI_ACTORS];
    uint8_t screen, row, armed, ready, owner, error;
    uint8_t ctf_available, oddball_available, koth_available, pause_owner;
    uint8_t radial_mask[GAME_UI_PORTS], radial_choice[GAME_UI_PORTS];
} GameUi;

typedef struct { GameUiCommand command; uint8_t sound; } GameUiEvent;

typedef struct {
    const uint8_t *data;
    uint32_t bytes;
    uint16_t images;
    uint16_t tracker_range_q8;
    uint8_t packed_images;
    const uint8_t *tracker;
    const uint8_t *waypoints;
} GameUiAssets;

typedef void (*GameUiProgress)(void *context);

typedef struct {
    volatile uint8_t *pixels;
    uint16_t width, height, stride;
    GameUiProgress progress;
    void *context;
} GameUiCanvas;

typedef struct { uint16_t x, y, width, height; } GameUiViewport;

enum { GAME_UI_GOAL_NONE, GAME_UI_GOAL_HOME, GAME_UI_GOAL_FLAG, GAME_UI_GOAL_BALL, GAME_UI_GOAL_HILL };
typedef struct {
    int16_t x, y;
    uint16_t distance_tenths;
    uint8_t art;
} GameUiWaypoint;

typedef struct { int8_t x, y; uint8_t intensity; uint8_t friendly; } GameUiContact;
enum { GAME_UI_WEAPON_HANDHELD, GAME_UI_WEAPON_UNARMED, GAME_UI_WEAPON_MOUNTED };
enum { GAME_UI_RETICLE_NEUTRAL = 0, GAME_UI_RETICLE_ENEMY = 1, GAME_UI_RETICLE_ALLY = 2 };
enum {
    GAME_UI_FLASH_NONE = 0,
    GAME_UI_FLASH_HIT = 1,
    GAME_UI_FLASH_SHIELD_POP = 2,
    GAME_UI_FLASH_RECHARGE = 3,
    GAME_UI_FLASH_OVERSHIELD = 4,
    GAME_UI_FLASH_STUCK = 5
};
enum {
    GAME_UI_HIT_NONE = 0,
    GAME_UI_HIT_CONFIRM = 1,
    GAME_UI_HIT_KILL = 2,
    GAME_UI_HIT_STICK = 3
};
enum {
    GAME_UI_KOTH_NONE = 0,
    GAME_UI_KOTH_EMPTY = 1,
    GAME_UI_KOTH_CONTROLLED = 2,
    GAME_UI_KOTH_CONTESTED = 3
};

typedef struct {
    uint16_t health, shield, overshield, magazine, reserve;
    uint8_t grenades, grenade, weapon, dead, port;
    uint8_t ammo_fill, charge_weapon, low_color, warning_color, overcharge_color, contact_count;
    uint8_t heat, charge, overheated, heat_weapon, pistol_mode, tracker_phase, has_flag, other_weapon;
    uint8_t teleport_blocked, telefragged, mounted_secondary;
    uint8_t weapon_context, mount_kind;
    GameUiContact contacts[GAME_UI_ACTORS - 1];
    GameUiWaypoint waypoint;
    /* Combat feedback & KOTH HUD extensions */
    uint16_t shield_trail;
    uint8_t damage_dir_mask, damage_dir_ticks[4];
    uint8_t screen_flash_kind, screen_flash_ticks;
    uint8_t reticle_state, respawn_seconds, koth_state;
    uint8_t zoom_level, crouched, camo_active, pulse_tick;
    uint8_t ally_color, enemy_color;
    uint8_t shield_hit_ticks, shield_recharge_ticks;
    uint8_t other_grenades;
    uint8_t hit_confirm_ticks, hit_confirm_kind;
} GameUiHud;

/* Map mask uses registry IDs. Human mask bits correspond to physical pad ports. */
int game_ui_init(GameUi *ui, uint32_t available_maps, unsigned default_map);
GameUiEvent game_ui_step(GameUi *ui, const GameUiPad pads[GAME_UI_PORTS]);
int game_ui_uses_menu_music(GameUiScreen screen);
int game_ui_team_mode(const GameUiSetup *setup);
void game_ui_pause(GameUi *ui, unsigned port);
void game_ui_results(GameUi *ui, const int16_t scores[GAME_UI_ACTORS]);
void game_ui_match_failed(GameUi *ui);
void game_ui_radial_open(GameUi *ui, unsigned port, unsigned actions);
void game_ui_radial_select(GameUi *ui, unsigned port, uint16_t held);
unsigned game_ui_radial_close(GameUi *ui, unsigned port, int commit);

/* GUI1 through GUI4 are big-endian. Keep packet storage readable for every draw. */
int game_ui_assets_open(GameUiAssets *assets, const void *data, uint32_t bytes);
void game_ui_menu_palette(const GameUiAssets *assets, volatile uint16_t *palette);
void game_ui_preview_palette(const uint8_t *preview, volatile uint16_t *palette);
void game_ui_hud_palette(const GameUiAssets *assets, volatile uint16_t *palette);
unsigned game_ui_tracker_phase(const GameUiAssets *assets, uint32_t tick);
void game_ui_draw(const GameUi *ui, const GameUiAssets *assets, const GameUiCanvas *canvas);
void game_ui_draw_map(const GameUi *ui, const GameUiAssets *assets, const GameUiCanvas *canvas,
                      const uint8_t *preview);
void game_ui_draw_over_backdrop(const GameUi *ui, const GameUiAssets *assets, const GameUiCanvas *canvas);
/* Health/shield use 0..100. The draw is clipped to the supplied viewport. */
void game_ui_draw_hud(const GameUi *ui, const GameUiAssets *assets,
                      const GameUiCanvas *canvas, GameUiViewport view, const GameUiHud *hud);

#endif
