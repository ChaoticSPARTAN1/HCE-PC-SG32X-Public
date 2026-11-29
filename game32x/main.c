#include "bvh.h"
#include "banks.h"
#include "bank_window.h"
#include "cartridge.h"
#include "controls.h"
#include "divide.h"
#include "expand.h"
#include "frame_cache.h"
#include "game_audio.h"
#include "grenade_fx.h"
#include "held_weapons.h"
#include "motion.h"
#include "menu_ring.h"
#include "muzzle_fx.h"
#if GAME_STREAM
#include "map_previews.h"
#include "map_transport.h"
#endif
#include "needler_ammo.h"
#include "ordering.h"
#include "scene-config.h"
#include "sky.h"
#include "sprites.h"
#include "timer.h"
#include "title_badge.h"
#include "vehicles.h"
#include "waypoint.h"
#include "world_weapon_fx.h"

enum { SCREEN_WIDTH = 320, SCREEN_HEIGHT = 224, INTERNAL_PIXELS = 160 * 112,
       LOW_DETAIL_PIXELS = 80 * 56, BLOOD_FX_MAX = 8, SCORCH_FX_MAX = 24,
       FX_PAL_PURPLE_DARK = 246, FX_PAL_PURPLE_MID = 247, FX_PAL_PURPLE_LIGHT = 248,
       FX_PAL_RED = 249, FX_PAL_ORANGE = 250, FX_PAL_GOLD = 251, FX_PAL_GREEN = 252 };

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
#define MAIN_HOT __attribute__((optimize("O2")))
#define MAIN_COLD(tag) __attribute__((noinline, section(".text.start_match_" #tag)))
#else
#define MAIN_HOT
#define MAIN_COLD(tag) __attribute__((noinline))
#endif
extern void game_ui_draw_hud_split(const GameUi *ui, const GameUiAssets *assets,
                                   const GameUiCanvas *canvas, GameUiViewport view,
                                   const GameUiHud *hud, unsigned pass);
static volatile uint16_t *const video = (volatile uint16_t *)0x20004100u;
static volatile uint16_t *const palette = (volatile uint16_t *)0x20004200u;
static volatile uint16_t *const framebuffer = (volatile uint16_t *)0x24000000u;
static volatile uint8_t *const pixels = (volatile uint8_t *)0x24000200u;
static volatile uint16_t *const comm = (volatile uint16_t *)0x20004020u;

typedef struct {
    int32_t position[3];
    uint32_t tick;
    uint16_t seed;
    uint8_t active;
} BloodBurst;

typedef struct {
    int32_t position[3];
    uint32_t tick;
    uint32_t radius_q16;
    uint16_t seed;
    uint8_t dark_color;
    uint8_t ember_color;
    uint8_t kind; /* 0 = explosion scorch, 1 = impact sparks + tiny mark */
    uint8_t active;
} ScorchMark;

typedef struct {
    uint32_t ticks_per_second, pad_sample_interval, sampled, tick_time, tick_credit, audio_sequence, frames;
    uint8_t running, error, bank, palette_kind, music_enabled, frame_cached, effect_visible, muzzle_visible;
    uint8_t frame_steps, sim_defer;
    uint8_t hud_low_color, hud_warning_color, hud_overcharge_color;
    uint8_t shield_ink[3], overshield_ink[3], camo_edge_ink;
    uint8_t blood_bright, blood_dark, scorch_dark, ember_orange;
    uint8_t orb_green, orb_cyan, orb_pink, ally_color, enemy_color;
    uint8_t active_loop_clip, active_loop_l, active_loop_r, pinned_page;
    uint8_t split_row[2];
    int8_t split_dir[2];
    uint8_t blood_head, scorch_head;
#if GAME_STREAM
    uint8_t map_request;
#endif
    BenchTimer timer;
    GameCartridge cart;
    WorldScene scene;
    WorldBvh hierarchy;
    WorldTextures textures;
    GameSky sky;
    GrenadeFx grenade_fx;
    MuzzleFx muzzle_fx;
    TitleBadge title_badge;
    uint8_t title_badge_tick;
    GameMenuRing menu_ring;
    uint32_t menu_tick;
    NavCollision collision;
    GameMotion motion;
    ViewCamera spawns[GAME_SPAWN_CAPACITY];
    uint8_t spawn_teams[GAME_SPAWN_CAPACITY], spawn_mode;
    MatchCtfMap ctf;
    MatchOddballMap oddball;
    MatchKothMap koth;
    MatchTeleporters teleporters;
    MatchPickup pickups[MATCH_MAX_PICKUPS];
    uint16_t spawn_count;
    uint16_t pickup_count;
    GameUi ui;
    GameUiAssets ui_assets;
    GameSpriteBank sprites;
    GameSpriteBank first_person;
    NeedlerAmmo needler_ammo;
    NeedlerView needler_view;
    GameSpriteBank actor_sprites;
    GameHeldWeapons held_weapons;
    GamePoseSchedule pose_schedule;
    GamePoseSchedule actor_schedule;
    GameSpriteDimensions sprite_dimensions;
    GameSpriteDimensions actor_dimensions;
    GameRenderFrameCache world_cache;
    uint8_t sprite_remap[GAME_SPRITE_PALETTE_MAX];
    uint8_t first_person_remap[GAME_SPRITE_PALETTE_MAX];
    uint8_t actor_remap[GAME_ARMOR_COLORS][GAME_SPRITE_PALETTE_MAX];
    uint8_t actor_color[MATCH_ACTORS];
    BloodBurst blood_fx[BLOOD_FX_MAX];
    ScorchMark scorch_fx[SCORCH_FX_MAX];
    GameControls controls;
    uint8_t world_lod_state; /* bits 0..1: lod (0..3), bits 2..7: cool counter (0..6) */
    uint32_t shown_pose[GAME_UI_PORTS];
    uint32_t shown_shot[GAME_UI_PORTS];
    uint32_t shown_actor_action[MATCH_ACTORS];
    uint32_t los_cache_tick[GAME_UI_PORTS][MATCH_ACTORS];
    uint8_t los_cache_val[GAME_UI_PORTS][MATCH_ACTORS];
    MatchState match;
    MatchRules rules;
    MatchConfig profile;
    GameVehicleRule vehicle_rules[GAME_VEHICLE_TYPES];
    GameVehicles garage;
    PadReader reader;
    PadPort pads[2];
} Game;

static Game game;

typedef struct {
    GameRenderFrameEntry bank[2][2], previous[2];
    unsigned bank_views[2];
} HighCache;
static HighCache high_cache;

/* Each writable 128 KiB bank holds the line table, the displayed image, then
   opaque color and depth. The normal framebuffer alias preserves zero bytes
   in aligned longword stores. Both halves have fixed offsets for split view. */
MAIN_COLD(high_cache_copy)
static void high_cache_copy(unsigned view, unsigned count, uint8_t *colors, uint16_t *depths,
                            bool store, const RasterHooks *hooks)
{
    enum { TAIL_START = 512u + SCREEN_WIDTH * SCREEN_HEIGHT };
    _Static_assert(TAIL_START + 3u * INTERNAL_PIXELS <= 0x20000u, "Opaque cache exceeds framebuffer bank");
    unsigned offset = view * (INTERNAL_PIXELS / 2u);
    uintptr_t start = (uintptr_t)framebuffer + TAIL_START;
    volatile uint32_t *color_words = (volatile uint32_t *)(start + offset);
    volatile uint32_t *depth_words = (volatile uint32_t *)(start + INTERNAL_PIXELS + 2u * offset);
    for (unsigned pixel = 0; pixel < count; pixel += 4) {
        uint32_t packed_color, first_depths, last_depths;
        if (store) {
            __builtin_memcpy(&packed_color, __builtin_assume_aligned(colors + pixel, 4), 4);
            __builtin_memcpy(&first_depths, __builtin_assume_aligned(depths + pixel, 4), 4);
            __builtin_memcpy(&last_depths, __builtin_assume_aligned(depths + pixel + 2, 4), 4);
            *color_words = packed_color;
            depth_words[0] = first_depths;
            depth_words[1] = last_depths;
        } else {
            packed_color = *color_words;
            first_depths = depth_words[0];
            last_depths = depth_words[1];
            __builtin_memcpy(__builtin_assume_aligned(colors + pixel, 4), &packed_color, 4);
            __builtin_memcpy(__builtin_assume_aligned(depths + pixel, 4), &first_depths, 4);
            __builtin_memcpy(__builtin_assume_aligned(depths + pixel + 2, 4), &last_depths, 4);
        }
        ++color_words;
        depth_words += 2;
        if (!(pixel & 255u)) hooks->progress(hooks->context);
    }
}

static struct { uint32_t before; uint8_t data[INTERNAL_PIXELS]; uint32_t after; } color;
typedef union {
    uint16_t high[INTERNAL_PIXELS];
    struct {
        uint16_t world[LOW_DETAIL_PIXELS];
        uint16_t owners[LOW_DETAIL_PIXELS];
        uint16_t cached_depth[LOW_DETAIL_PIXELS];
        uint8_t cached_color[LOW_DETAIL_PIXELS];
    } low;
} WorldDepth;
_Static_assert(sizeof(WorldDepth) == INTERNAL_PIXELS * sizeof(uint16_t),
               "Low detail and its world cache must fit the high-detail allocation");
static struct { uint32_t before; WorldDepth data; uint32_t after; } depth;
static const uint32_t canary = UINT32_C(0x5af1c3e7);
static const uint8_t *const cartridge_rom = (const uint8_t *)0x02000000u;
#if GAME_STREAM
static GameMapIndex map_index;
#endif

static int match_vehicle_hit(void *context, const int32_t a[3], const int32_t b[3], int32_t hit_pos[3])
{
    return game_vehicles_segment_hit((const GameVehicles *)context, a, b, 16384, hit_pos);
}

static bool match_vehicle_pos(void *context, unsigned index, int32_t pos[3])
{
    return game_vehicles_position((const GameVehicles *)context, index, pos);
}

static bool start_match(Game *g, uint32_t seed_clock)
{
    MatchConfig config = g->profile;
    unsigned bots = g->ui.setup.bots;
    unsigned teams[2] = {0};
    if (g->ui.setup.map != g->cart.map_id) return false;
    config.mode = g->ui.setup.ctf ? MATCH_CTF :
                  g->ui.setup.oddball ? MATCH_ODDBALL :
                  g->ui.setup.koth ? MATCH_KOTH : MATCH_SLAYER;
    config.weapon_test = g->ui.setup.weapon_test;
    config.team_play = g->ui.setup.team_slayer;
    /* Guarantee full Frag + Plasma Sticky grenade sandbox on all 19 maps. */
    if (!config.weapon_test) {
        if (config.grenades[0] < 2u) config.grenades[0] = 2u;
        if (config.grenades[1] < 2u) config.grenades[1] = 2u;
    }
    if ((config.mode == MATCH_CTF && !g->ui.ctf_available) ||
        (config.mode == MATCH_ODDBALL && !g->ui.oddball_available) ||
        (config.mode == MATCH_KOTH && !g->ui.koth_available)) return false;
    if (g->spawn_mode != config.mode) {
        GameSlice spawns = g->cart.assets[GAME_SPAWNS];
        if (!game_spawns_open_mode(spawns.data, spawns.bytes, &g->motion, g->spawns,
                                   GAME_SPAWN_CAPACITY, &g->spawn_count,
                                   config.mode == MATCH_CTF ? g->spawn_teams : NULL, config.mode)) return false;
        g->spawn_mode = config.mode;
    }
    for (unsigned port = 0; port < 2; ++port) {
        if (!(g->ui.setup.humans & (1u << port))) continue;
        config.roles[port] = MATCH_HUMAN;
        config.teams[port] = g->ui.setup.teams[port];
        ++teams[config.teams[port]];
    }
    for (unsigned slot = 0; slot < MATCH_ACTORS && bots; ++slot) {
        if (config.roles[slot] == MATCH_INACTIVE) {
            config.roles[slot] = MATCH_BOT;
            config.teams[slot] = teams[0] > teams[1];
            ++teams[config.teams[slot]];
            --bots;
        }
    }
    if (bots) return false;
    unsigned used_colors = 0;
    for (unsigned slot = 0; slot < GAME_UI_PORTS; ++slot) {
        if (config.roles[slot] != MATCH_HUMAN) continue;
        g->actor_color[slot] = g->ui.setup.color[slot];
        used_colors |= 1u << g->actor_color[slot];
    }
    for (unsigned slot = 0; slot < MATCH_ACTORS; ++slot) {
        if (config.roles[slot] != MATCH_BOT) continue;
        unsigned color = 2;
        while (used_colors & (1u << color)) ++color;
        g->actor_color[slot] = (uint8_t)color;
        used_colors |= 1u << color;
    }
    config.score_limit = g->ui.setup.score_limit * (config.mode == MATCH_ODDBALL || config.mode == MATCH_KOTH ? 60 : 1);
    config.time_limit_ticks = (uint32_t)g->ui.setup.minutes * 60 * MATCH_HZ;
    config.seed = seed_clock ^ (g->cart.map_id + 1);
    GameSlice vehicles = g->cart.assets[GAME_VEHICLE_PLACEMENTS];
    if (!game_vehicles_open_mode(vehicles.data, vehicles.bytes, g->vehicle_rules, config.mode, false, &g->garage))
        return false;
    g->motion.vertical_physics = 1;
    MatchWorld world = {.spawns = g->spawns, .spawn_count = g->spawn_count,
                        .move = game_motion_move, .blocked = game_motion_blocked,
                        .context = &g->motion, .pickups = g->pickups, .pickup_count = g->pickup_count,
                        .route_clear = game_motion_route_clear, .projectile_contact = game_motion_projectile_contact,
                        .grenade_contact = game_motion_grenade_contact,
                        .tracers = g->grenade_fx.tracer_rules,
                        .pickup_modes = match_pickup_modes(g->cart.assets[GAME_PICKUPS].data),
                        .vehicle_step = game_vehicle_tick, .vehicle_context = &g->garage,
                        .ctf = &g->ctf, .oddball = &g->oddball, .koth = &g->koth,
                        .vertical_step = game_motion_vertical,
                        .move_crouched = game_motion_move_crouched,
                        .can_stand = game_motion_can_stand,
                        .spawn_teams = g->spawn_teams,
                        .teleporters = g->teleporters.count ? &g->teleporters : NULL,
                        .teleport_clear = game_motion_teleport_clear,
                        .set_turn_rate = game_motion_set_turn_rate,
                        .vehicle_hit = match_vehicle_hit,
                        .vehicle_pos = match_vehicle_pos};
    if (!match_start(&g->match, &g->rules, &world, &config)) return false;
    if (match_is_team(&config))
        for (unsigned i = 0; i < MATCH_ACTORS; ++i) g->actor_color[i] = config.teams[i] ? 3 : 2;
    g->audio_sequence = g->match.sequence;
    g->active_loop_clip = g->active_loop_l = g->active_loop_r = g->blood_head = g->scorch_head = 0;
    __builtin_memset(&g->blood_fx, 0, offsetof(Game, match) - offsetof(Game, blood_fx));
    game_audio_service_submit((GameAudioCommand){GAME_AUDIO_CLEAR_EFFECTS, 0, 0});
    return true;
}

MAIN_COLD(play_sound)
static void play_sound(unsigned clip)
{
    if (clip != GAME_UI_SILENT)
        game_audio_service_submit((GameAudioCommand){GAME_AUDIO_PLAY, (uint8_t)clip, 128});
}

static void play_spatial(const Game *g, unsigned clip, const int32_t *pos, unsigned source_actor)
{
    if (clip == GAME_UI_SILENT) return;
    if (source_actor < MATCH_ACTORS && g->match.actors[source_actor].role == MATCH_HUMAN) {
        game_audio_service_play_spatial((uint8_t)clip, 104, 104);
        return;
    }
    const ViewCamera *listener = NULL;
    uint32_t best_d2 = UINT32_MAX;
    for (unsigned i = 0; i < MATCH_ACTORS; ++i) {
        if (g->match.actors[i].role != MATCH_HUMAN) continue;
        const ViewCamera *cam = &g->match.actors[i].flight.current;
        if (!pos) { listener = cam; best_d2 = 0; break; }
        int32_t dx = (pos[0] - cam->position[0]) >> 12;
        int32_t dy = (pos[1] - cam->position[1]) >> 12;
        int32_t dz = (pos[2] - cam->position[2]) >> 12;
        uint32_t d2 = (uint32_t)(dx * dx + dy * dy + dz * dz);
        if (d2 < best_d2) { best_d2 = d2; listener = cam; }
    }
    if (!listener || !pos) {
        game_audio_service_play_spatial((uint8_t)clip, 96, 96);
        return;
    }
    /* Distance attenuation (radius ~24 world units, Q4 = 384). */
    uint32_t dist = game_ui_integer_sqrt(best_d2);
    if (dist >= 384u) return;
    unsigned gain = (unsigned)((384u - dist) * 128u / 384u);
    if (gain < 10u) return;
    int32_t dx = (pos[0] - listener->position[0]) >> 12;
    int32_t dy = (pos[1] - listener->position[1]) >> 12;
    /* Right axis dot product -> stereo pan in [-1, +1]. */
    int32_t right = (int32_t)(((int64_t)listener->basis[0] * dx + (int64_t)listener->basis[1] * dy) >> 30);
    unsigned gl = gain, gr = gain;
    if (dist > 8u) {
        int32_t pan = (right * 64) / (int32_t)dist;
        if (pan > 64) pan = 64;
        if (pan < -64) pan = -64;
        gl = (unsigned)((gain * (unsigned)(128 - pan)) >> 7);
        gr = (unsigned)((gain * (unsigned)(128 + pan)) >> 7);
    }
    if (gl > 128u) gl = 128u;
    if (gr > 128u) gr = 128u;
    game_audio_service_play_spatial((uint8_t)clip, (uint8_t)gl, (uint8_t)gr);
}

MAIN_COLD(announce)
static void announce(unsigned clip)
{
    game_audio_service_submit((GameAudioCommand){GAME_AUDIO_ANNOUNCE, (uint8_t)clip, 0});
}

static void announce_match(const MatchConfig *config)
{
    unsigned clip = GAME_AUDIO_SLAYER;
    if (config->mode == MATCH_CTF) clip = GAME_AUDIO_CTF;
    else if (config->mode == MATCH_ODDBALL) clip = config->team_play ? GAME_AUDIO_TEAM_ODDBALL : GAME_AUDIO_ODDBALL;
    else if (config->mode == MATCH_KOTH) clip = config->team_play ? GAME_AUDIO_TEAM_KOTH : GAME_AUDIO_KOTH;
    else if (config->team_play) clip = GAME_AUDIO_TEAM_SLAYER;
    announce(clip);
}

static void menu_music(Game *g, bool enabled)
{
    if (g->music_enabled == enabled) return;
    if (game_audio_service_submit((GameAudioCommand){GAME_AUDIO_MUSIC, 0, enabled}))
        g->music_enabled = enabled;
}

static void spawn_blood(Game *g, const int32_t pos[3], uint32_t tick, uint16_t seed)
{
    BloodBurst *b = &g->blood_fx[g->blood_head++ % BLOOD_FX_MAX];
    b->position[0] = pos[0]; b->position[1] = pos[1]; b->position[2] = pos[2];
    b->tick = tick;
    b->seed = seed;
    b->active = 1;
}

__attribute__((noinline))
static void spawn_scorch_entry(Game *g, const int32_t pos[3], uint32_t tick, uint32_t radius_q16,
                               uint16_t seed, uint8_t dark_color, uint8_t ember_color, uint8_t kind)
{
    ScorchMark *s = &g->scorch_fx[g->scorch_head++ % SCORCH_FX_MAX];
    s->position[0] = pos[0]; s->position[1] = pos[1]; s->position[2] = pos[2];
    s->tick = tick;
    s->radius_q16 = radius_q16;
    s->seed = seed;
    s->dark_color = dark_color;
    s->ember_color = ember_color;
    s->kind = kind;
    s->active = 1;
}

static void spawn_scorch_colored(Game *g, const int32_t pos[3], uint32_t tick, uint32_t radius_q16,
                                 uint8_t dark_color, uint8_t ember_color)
{
    uint16_t seed = (uint16_t)(tick * 53u + (unsigned)(g->scorch_head + 1u) * 17u);
    spawn_scorch_entry(g, pos, tick, radius_q16, seed, dark_color, ember_color, 0u);
}

static void spawn_impact_sparks(Game *g, const int32_t pos[3], uint32_t tick, uint16_t seed,
                                uint8_t bright_color, uint8_t rim_color)
{
    spawn_scorch_entry(g, pos, tick, 0u, seed, bright_color, rim_color, 1u);
}

static void spawn_supercombine(Game *g, const int32_t pos[3], uint32_t tick)
{
    /* 7-needle pink supercombine shockwave + shard burst */
    uint16_t seed = (uint16_t)(tick * 71u + (unsigned)(g->scorch_head + 1u) * 23u);
    spawn_scorch_entry(g, pos, tick, 0u, seed, g->overshield_ink[2], g->orb_pink, 2u);
}

static void spawn_scorch(Game *g, const int32_t pos[3], uint32_t tick, uint32_t radius_q16)
{
    spawn_scorch_colored(g, pos, tick, radius_q16, g->scorch_dark, g->ember_orange);
}

static void update_loop_audio(Game *g)
{
    uint8_t want_clip = 0, want_l = 0, want_r = 0;
    if (g->ui.screen == GAME_UI_PLAY) {
        for (unsigned port = 0; port < GAME_UI_PORTS; ++port) {
            const MatchActor *a = &g->match.actors[port];
            if (a->role != MATCH_HUMAN || !a->alive) continue;
            if (a->vehicle < g->garage.count) {
                const GameVehicle *v = &g->garage.vehicles[a->vehicle];
                want_clip = (uint8_t)(GAME_AUDIO_ENGINE_BASE + v->kind);
                want_l = want_r = 72u;
                break;
            }
            const MatchInventory *inv = &a->inventory[a->equipped];
            if (inv->weapon == MATCH_WEAPON_PLASMA_PISTOL && inv->charge > 4u) {
                want_clip = GAME_AUDIO_PLASMA_CHARGE_LOOP;
                want_l = want_r = 88u;
                break;
            }
        }
    }
    if (want_clip != g->active_loop_clip || want_l != g->active_loop_l || want_r != g->active_loop_r) {
        game_audio_service_set_loop(want_clip, want_l, want_r);
        g->active_loop_clip = want_clip;
        g->active_loop_l = want_l;
        g->active_loop_r = want_r;
    }
}

__attribute__((noinline))
static void play_match_events(Game *g)
{
    const MatchState *match = &g->match;
    unsigned respawn_sounds = 0;
    unsigned first = (match->event_head + MATCH_EVENTS - match->event_count) % MATCH_EVENTS;
    for (unsigned i = 0; i < match->event_count; ++i) {
        const MatchEvent *event = &match->events[(first + i) % MATCH_EVENTS];
        if (event->sequence <= g->audio_sequence) continue;
        unsigned actor = event->actor;
        unsigned weapon = event->weapon;
        bool is_human = actor < MATCH_ACTORS && match->actors[actor].role == MATCH_HUMAN;
        const int32_t *epos = (event->position[0] || event->position[1] || event->position[2])
                              ? event->position
                              : (actor < MATCH_ACTORS ? match->actors[actor].flight.current.position : NULL);
        unsigned sclip = GAME_UI_SILENT, ssrc = actor;
        switch (event->kind) {
        case MATCH_EVENT_FIRE: sclip = GAME_AUDIO_FIRE_BASE + weapon; break;
        case MATCH_EVENT_PUMP_RACK: sclip = GAME_AUDIO_SHOTGUN_PUMP; break;
        case MATCH_EVENT_MOUNT_FIRE: sclip = GAME_AUDIO_MOUNT_FIRE_BASE + weapon; break;
        case MATCH_EVENT_CHARGED_FIRE: sclip = GAME_AUDIO_PLASMA_CHARGED; break;
        case MATCH_EVENT_THROW: sclip = GAME_AUDIO_GRENADE_THROW; break;
        case MATCH_EVENT_GRENADE_BLAST:
            sclip = GAME_AUDIO_GRENADE_BLAST_BASE + weapon;
            ssrc = MATCH_NONE;
            if (epos) spawn_scorch(g, epos, match->tick, 98304u);
            break;
        case MATCH_EVENT_SUPERCOMBINE:
            sclip = GAME_AUDIO_NEEDLER_SUPERCOMBINE;
            ssrc = MATCH_NONE;
            if (epos) spawn_supercombine(g, epos, match->tick);
            break;
        case MATCH_EVENT_IMPACT:
            if (event->target == MATCH_NONE) {
                uint32_t scorch_rad = 0u;
                uint8_t ember = g->ember_orange;
                uint8_t spark_bright = g->overshield_ink[2];
                uint8_t spark_rim = g->hud_warning_color;
                ssrc = MATCH_NONE;
                if (weapon == MATCH_WEAPON_ROCKET ||
                    weapon == MATCH_MOUNTED_PROJECTILE_BASE + GAME_VEHICLE_ROCKET_HOG) {
                    sclip = GAME_AUDIO_ROCKET_IMPACT;
                    scorch_rad = 114688u;
                } else if (weapon == MATCH_WEAPON_FUEL_ROD ||
                           weapon == MATCH_MOUNTED_PROJECTILE_BASE + MATCH_MOUNTED_BANSHEE_ID) {
                    sclip = weapon == MATCH_WEAPON_FUEL_ROD ? GAME_AUDIO_FUEL_ROD_IMPACT : GAME_AUDIO_BANSHEE_IMPACT;
                    scorch_rad = 98304u;
                    ember = g->orb_green;
                } else if (weapon == MATCH_MOUNTED_PROJECTILE_BASE + GAME_VEHICLE_SCORPION) {
                    sclip = GAME_AUDIO_ROCKET_IMPACT;
                    scorch_rad = 147456u;
                } else if (weapon == MATCH_WEAPON_NEEDLER) {
                    sclip = GAME_AUDIO_NEEDLER_DETONATE;
                    spark_rim = g->orb_pink;
                } else if (weapon == MATCH_CHARGED_PROJECTILE) {
                    spark_rim = g->orb_green;
                } else if (weapon == MATCH_WEAPON_PLASMA_RIFLE ||
                           weapon == MATCH_WEAPON_PLASMA_PISTOL ||
                           weapon == MATCH_MOUNTED_PROJECTILE_BASE + 1u ||
                           weapon == MATCH_MOUNTED_PROJECTILE_BASE + GAME_VEHICLE_BANSHEE ||
                           weapon == MATCH_MOUNTED_PROJECTILE_BASE + GAME_VEHICLE_STATIONARY_TURRET) {
                    spark_rim = GAME_UI_HUD_INK;
                } else if (weapon == MATCH_WEAPON_FLAMETHROWER) {
                    spark_bright = g->hud_warning_color;
                    spark_rim = g->ember_orange;
                }
                if (epos) {
                    if (scorch_rad) spawn_scorch_colored(g, epos, match->tick, scorch_rad, g->scorch_dark, ember);
                    else spawn_impact_sparks(g, epos, match->tick, (uint16_t)(event->sequence * 29u),
                                             spark_bright, spark_rim);
                }
            }
            break;
        case MATCH_EVENT_OVERHEAT:
            sclip = weapon == MATCH_WEAPON_PLASMA_PISTOL ? GAME_AUDIO_PLASMA_PISTOL_OVERHEAT :
                    weapon == MATCH_WEAPON_FUEL_ROD ? GAME_AUDIO_FUEL_ROD_OVERHEAT :
                    GAME_AUDIO_WEAPON_OVERHEAT;
            break;
        case MATCH_EVENT_RELOAD:
            sclip = (event->target ? GAME_AUDIO_EMPTY_RELOAD_BASE : GAME_AUDIO_RELOAD_BASE) + weapon;
            break;
        case MATCH_EVENT_MELEE:
            sclip = GAME_AUDIO_MELEE_BASE + (weapon < MATCH_WEAPONS ? weapon : MATCH_WEAPON_PISTOL);
            break;
        case MATCH_EVENT_GRENADE_STICK:
            sclip = GAME_AUDIO_PLASMA_CHARGE_START;
            ssrc = MATCH_NONE;
            if (is_human) play_sound(GAME_AUDIO_SHIELD_IMPACT_EXT);
            break;
        case MATCH_EVENT_BLOOD:
            if (epos) spawn_blood(g, epos, match->tick, (uint16_t)(event->sequence * 37u + actor));
            play_spatial(g, GAME_AUDIO_FLESH_HIT, epos, MATCH_NONE);
            sclip = GAME_AUDIO_BLOOD_IMPACT;
            break;
        case MATCH_EVENT_SHIELD_HIT:
            if (actor < MATCH_ACTORS) {
                if (is_human) play_sound(GAME_AUDIO_SHIELD_HIT);
                else { sclip = GAME_AUDIO_SHIELD_IMPACT_EXT; ssrc = MATCH_NONE; }
            }
            break;
        case MATCH_EVENT_SHIELD_POP:
            if (actor < MATCH_ACTORS) {
                if (is_human) play_sound(GAME_AUDIO_SHIELD_DEPLETED);
                else { sclip = GAME_AUDIO_SHIELD_DEPLETED; ssrc = MATCH_NONE; }
            }
            break;
        case MATCH_EVENT_SHIELD_RECHARGE:
            if (is_human) play_sound(GAME_AUDIO_SHIELD_RECHARGE);
            break;
        case MATCH_EVENT_PICKUP:
            if (is_human) {
                if (weapon == MATCH_PICKUP_OVERSHIELD) play_sound(GAME_AUDIO_OVERSHIELD_PICKUP);
                else if (weapon == MATCH_PICKUP_CAMO) play_sound(GAME_AUDIO_CAMO_PICKUP);
                else if (weapon == MATCH_PICKUP_HEALTH) play_sound(GAME_AUDIO_HEALTH_PICKUP);
            }
            break;
        case MATCH_EVENT_DEATH:
            /* Play the 5 owned player death grunts ONLY on local human death, never AI death. */
            if (is_human) play_sound(GAME_AUDIO_DEATH_BASE + (event->variant % GAME_AUDIO_DEATH_COUNT));
            break;
        case MATCH_EVENT_RESPAWN_COUNTDOWN: respawn_sounds |= 1; break;
        case MATCH_EVENT_RESPAWN: if (is_human) respawn_sounds |= 2; break;
        case MATCH_EVENT_TELEPORT: if (is_human) play_sound(GAME_AUDIO_TELEPORT); break;
        case MATCH_EVENT_HILL_MOVED: announce(GAME_AUDIO_HILL_MOVE); break;
        case MATCH_EVENT_MULTIKILL: announce(GAME_AUDIO_DOUBLE_KILL + weapon - 2u); break;
        case MATCH_EVENT_KILL_SPREE: announce(weapon ? GAME_AUDIO_RUNNING_RIOT : GAME_AUDIO_KILLING_SPREE); break;
        case MATCH_EVENT_FINISH: announce(GAME_AUDIO_GAME_OVER); break;
        default:
            if (event->kind >= MATCH_EVENT_FLAG_TAKEN && event->kind <= MATCH_EVENT_FLAG_CAPTURED)
                announce((weapon ? GAME_AUDIO_BLUE_FLAG_BASE : GAME_AUDIO_RED_FLAG_BASE) +
                         event->kind - MATCH_EVENT_FLAG_TAKEN);
            break;
        }
        if (sclip != GAME_UI_SILENT) play_spatial(g, sclip, epos, ssrc);
        g->audio_sequence = event->sequence;
    }
    if (respawn_sounds & 1) play_sound(GAME_AUDIO_RESPAWN_COUNTDOWN);
    if (respawn_sounds & 2) play_sound(GAME_AUDIO_PLAYER_RESPAWN);
    update_loop_audio(g);
}

__attribute__((noinline))
static void update_match(Game *g)
{
#if GAME_STREAM
    if (g->map_request) return;
#endif
    if (g->ui.screen != GAME_UI_PLAY) {
        update_loop_audio(g);
        if (g->ui.screen == GAME_UI_TITLE && g->title_badge.pixels) {
            if (g->title_badge_tick < TITLE_BADGE_SETTLED && ++g->title_badge_tick == TITLE_BADGE_IMPACT)
                play_sound(GAME_UI_TITLE_IMPACT);
        } else g->title_badge_tick = 0;
        if (g->menu_ring.frames && game_ui_uses_menu_music(g->ui.screen) && ++g->menu_tick == g->menu_ring.ticks)
            g->menu_tick = 0;
        GameUiPad pads[2];
        for (unsigned i = 0; i < 2; ++i) {
            PadPort pad = g->pads[i];
            pads[i] = (GameUiPad){pad.held, pad.pressed, pad.released, pad.detected};
        }
        GameUiEvent event = game_ui_step(&g->ui, pads);
        bool started = false;
        if (event.command == GAME_UI_START || event.command == GAME_UI_RESTART) {
#if GAME_STREAM
            if (g->ui.setup.map != g->cart.map_id) {
                g->map_request = g->ui.setup.map + 1u;
                return;
            }
#endif
            started = start_match(g, g->tick_time);
            bench_timer_begin_epoch(&g->timer);
            g->sampled = g->tick_time = g->tick_credit = 0;
            if (!started) game_ui_match_failed(&g->ui);
        } else if (event.command == GAME_UI_RESUME) {
            g->controls = (GameControls){0};
            match_set_paused(&g->match, false);
        }
        menu_music(g, game_ui_uses_menu_music(g->ui.screen));
        if (started) announce_match(&g->match.config);
        play_sound(event.sound);
        return;
    }

    MatchCommand commands[MATCH_ACTORS];
    int pause_port = game_controls_step(&g->controls, &g->ui, g->pads, commands);
    if (pause_port >= 0) {
        match_set_paused(&g->match, true);
        game_ui_pause(&g->ui, (unsigned)pause_port);
        return;
    }
    for (unsigned port = 0; port < GAME_UI_PORTS; ++port) {
        if (!(g->ui.setup.humans & (1u << port))) continue;
        const MatchActor *actor = &g->match.actors[port];
        commands[port].turn_rate_q32 = game_controls_angular_rate(
            &g->controls, port, actor->zoom_level,
            actor->reticle_state == MATCH_RETICLE_ENEMY,
            g->motion.rates.angular_turn32_per_second);
    }
    match_step_serviced(&g->match, commands, bench_timer_poll, &g->timer);
    play_match_events(g);
    if (g->match.phase == MATCH_RESULTS) {
        int16_t scores[MATCH_ACTORS];
        for (unsigned i = 0; i < MATCH_ACTORS; ++i) scores[i] = g->match.actors[i].score;
        if (match_is_team(&g->match.config))
            for (unsigned i = 0; i < 2; ++i) {
                int32_t score = match_team_score(&g->match, i);
                scores[i] = (int16_t)(score > INT16_MAX ? INT16_MAX : score < INT16_MIN ? INT16_MIN : score);
            }
        game_ui_results(&g->ui, scores);
    }
}

static bool progress_step(Game *g, bool allow_step)
{
    bench_timer_poll(&g->timer);
    if (!g->running) return false;
    if (g->timer.max_delta >= 192) { g->error = 9; return false; }
    uint32_t now = g->timer.ticks;
    if (now != g->tick_time) {
        if (now - g->sampled >= g->pad_sample_interval) {
            PadSnapshot next;
            g->sampled = now;
            if (pad_mailbox_read(comm, &g->reader, &next) == PAD_SAMPLE_OK && !next.service_error) {
                for (unsigned i = 0; i < 2; ++i) {
                    next.ports[i].pressed |= g->pads[i].pressed;
                    next.ports[i].released |= g->pads[i].released;
                    g->pads[i] = next.ports[i];
                }
            }
        }
        g->tick_credit += (now - g->tick_time) * MATCH_HZ;
        g->tick_time = now;
        uint32_t max_credit = g->ticks_per_second * 6u;
        if (g->tick_credit > max_credit) g->tick_credit = max_credit;
    }
    if ((g->ui.screen == GAME_UI_PLAY ? g->frame_steps >= 6u : g->sim_defer) ||
        g->tick_credit < g->ticks_per_second)
        return false;
    if (!allow_step) return true;
    g->tick_credit -= g->ticks_per_second;
    if (g->ui.screen == GAME_UI_PLAY) ++g->frame_steps;
    update_match(g);
    for (unsigned i = 0; i < 2; ++i) g->pads[i].pressed = g->pads[i].released = 0;
    bench_timer_poll(&g->timer);
    return true;
}

static void progress(void *context)
{
    Game *g = context;
    (void)progress_step(g, !g->sim_defer);
}

static void line_table(void)
{
    for (unsigned y = 0; y < SCREEN_HEIGHT; ++y)
        framebuffer[y] = (uint16_t)(256 + y * SCREEN_WIDTH / 2);
}

static void present(Game *g, unsigned kind, const uint8_t *preview)
{
    if (g->palette_kind != kind || preview) {
        while (video[5] & 0x8000) progress(g);
        while (!(video[5] & 0x8000)) progress(g);
        if (kind != 2) {
            palette[0] = 0;
            game_ui_menu_palette(&g->ui_assets, palette);
            game_menu_ring_palette(&g->menu_ring, palette);
            title_badge_palette(&g->title_badge, palette);
            if (preview) game_ui_preview_palette(preview, palette);
        }
        else {
            for (unsigned i = 0; i < g->textures.palette; ++i)
                palette[i] = world_texture_palette(&g->textures, i);
            if (g->needler_ammo.emissive_index) palette[0] = NEEDLER_PINK_RGB555;
            game_sky_palette(&g->sky, palette);
            if (g->textures.palette + g->sky.color_count <= FX_PAL_PURPLE_DARK) {
                palette[FX_PAL_PURPLE_DARK] = 0x3889u;  /* deep Covenant hull purple */
                palette[FX_PAL_PURPLE_MID] = 0x5510u;   /* iconic Halo CE Ghost/Banshee purple */
                palette[FX_PAL_PURPLE_LIGHT] = 0x6e36u; /* bright Covenant specular lavender */
            }
            if (g->textures.palette + g->sky.color_count <= FX_PAL_RED) {
                palette[FX_PAL_RED] = 0x001fu;    /* vivid crimson red */
                palette[FX_PAL_ORANGE] = 0x01ffu; /* vivid fiery orange */
                palette[FX_PAL_GOLD] = 0x037fu;   /* vivid Overshield gold */
                palette[FX_PAL_GREEN] = 0x03e4u;  /* vivid Halo neon green */
            }
            game_ui_hud_palette(&g->ui_assets, palette);
        }
        g->palette_kind = (uint8_t)kind;
    }
    g->bank ^= 1;
    video[5] = g->bank;
    while ((video[5] & 1) != g->bank) progress(g);
}

/* The terminal font and messages stay resident when cartridge reads are blocked. */
static void diagnostic_text(const char *text, unsigned top, unsigned scale)
{
    static const uint16_t glyphs[37] = {
        0x7b6f, 0x749a, 0x73e7, 0x79e7, 0x49ed, 0x79cf, 0x7bcf, 0x4927,
        0x7bef, 0x79ef, 0x5bea, 0x3aeb, 0x724f, 0x3b6b, 0x72cf, 0x12cf,
        0x7b4f, 0x5bed, 0x7497, 0x7b24, 0x5aed, 0x7249, 0x5bfd, 0x5ffd,
        0x7b6f, 0x13ef, 0x4f6f, 0x5aef, 0x79cf, 0x2497, 0x7b6d, 0x2b6d,
        0x5fed, 0x5aad, 0x24ad, 0x72a7, 0x0000,
    };
    unsigned left = 16;
    while (*text) {
        unsigned c = (uint8_t)*text++;
        unsigned index = c >= 'A' && c <= 'Z' ? c - 'A' + 10u :
                         c >= '0' && c <= '9' ? c - '0' : 36u;
        unsigned glyph = glyphs[index];
        for (unsigned row = 0; row < 5; ++row)
            for (unsigned col = 0; col < 3; ++col, glyph >>= 1) {
                if (!(glyph & 1u)) continue;
                for (unsigned y = 0; y < scale; ++y)
                    for (unsigned x = 0; x < scale; ++x)
                        pixels[(top + row * scale + y) * SCREEN_WIDTH +
                               left + col * scale + x] = 253;
            }
        left += 4u * scale;
    }
}

static _Noreturn void fail(Game *g, unsigned code)
{
    /* A failed transfer can leave RV asserted. Publish the code before touching
       video and keep the entire terminal path independent of cartridge ROM. */
    comm[7] = (uint16_t)(0xf000u | code);
    g->running = 0;
    *(volatile uint16_t *)0x20004030u = 0;
    line_table();
    for (unsigned i = 0; i < SCREEN_WIDTH * SCREEN_HEIGHT; ++i) pixels[i] = 254;
    static const char messages[] =
        "ASSET DATA INVALID\0"
        "TIMER FAILED\0"
        "MENU INIT FAILED\0"
        "FRAME TIMEOUT\0"
        "RENDER FAILED\0"
        "AUDIO TIMEOUT\0"
        "BANK SWITCH FAILED\0"
        "SD MAP LOAD FAILED\0"
        "MAP CHECK FAILED\0"
        "RENDER TIMEOUT\0"
        ;
    static const uint8_t message_offsets[26] = {
        0, 19, 0, 0, 0, 19, 0, 0, 32, 49, 63, 0, 0, 77, 0, 91, 0, 0, 0, 0, 0, 0, 77, 110, 129, 146
    };
    unsigned tens = code >= 20u ? 2u : code >= 10u;
    char number[] = "ERROR 00";
    number[6] = (char)('0' + tens);
    number[7] = (char)('0' + code - tens * 10u);
    diagnostic_text(number, 16, 6);
    diagnostic_text(messages + message_offsets[code < 26u ? code : 0], 64, 3);
    diagnostic_text("RESET CONSOLE", 104, 3);
    for (unsigned tries = 0; tries < 262144u; ++tries) {
        if (video[5] & 0x8000u) {
            palette[253] = 0x7fff;
            palette[254] = 0x001f;
            break;
        }
    }
    video[5] = (uint16_t)((video[5] & 1u) ^ 1u);
    for (;;) {}
}

MAIN_COLD(percent)
static uint16_t percent(uint16_t value, uint16_t maximum)
{
    if (!maximum) return 0;
    if (value >= maximum) return 100;
    return (uint16_t)((uint32_t)value * 100 / maximum);
}

typedef struct {
    ViewCamera pose;
    uint32_t age;
    uint8_t visible, stance, weapon, alive, crouched;
    uint8_t shield_hit_ticks, shield_recharge_ticks, shield_depleted, has_overshield, has_camo;
} ActorFrame;

typedef struct {
    int32_t position[3];
    uint32_t yaw;
    uint8_t kind, visible, turret_heading;
} VehicleFrame;

typedef struct {
    int32_t position[3];
    uint8_t kind, armed, attached, fuse_ticks;
} GrenadeFrame;

typedef struct {
    int32_t position[3], tail[3];
    uint8_t weapon, age_ticks;
} BoltFrame;

typedef struct {
    GrenadeFrame grenades[MATCH_PROJECTILES];
    BoltFrame bolts[MATCH_PROJECTILES];
    MatchGrenadeBlast blasts[MATCH_GRENADE_BLASTS];
    MatchMountedFx mounted_fx[MATCH_MOUNTED_FX];
    MatchTracer tracers[MATCH_TRACERS];
    MatchDrop drops[MATCH_DROPS];
    uint32_t tick;
    unsigned count, bolt_count;
} GrenadeScene;

typedef struct {
    ViewCamera cameras[2];
    ActorFrame actors[MATCH_ACTORS];
    MatchFlag flags[2];
    MatchFlag ball;
    VehicleFrame vehicles[GAME_VEHICLE_MAX];
    GrenadeScene grenades;
    uint8_t occupied[2];
    uint8_t available[(MATCH_MAX_PICKUPS + 7) / 8];
} FrameSnapshot;

static inline void master_cache_purge(void)
{
#ifdef __sh__
    game_bank_purge_sh2();
#endif
}

typedef struct {
    const WorldScene *scene;
    ViewCamera camera;
    unsigned width, height, x0, x1, y0, y1;
    uint8_t *color;
    uint16_t *depth;
    const WorldTextures *textures;
    unsigned mode;
    const WorldBvh *bvh;
    uint8_t pinned_page, stage2;
    const uint8_t *pinned_window;
    void *scratch;
    unsigned scratch_bytes;
    GameRenderDeferred *deferred;
    const uint32_t *master_ticks;
    uint32_t done_ticks;
    int result;
} SlaveWorldJob;

static SlaveWorldJob slave_world_job_data;
static GameRenderDeferred slave_def_buf;
static GameRenderDeferred master_def_buf;
static uint32_t slave_scratch_buf[1412]; /* 5,648 B (>= 5,644 B) aligned Dual-SH-2 world scratch */

typedef struct {
    Game *game;
    uint32_t start;
} RenderWait;

static void poll_render_job(void *context)
{
    const RenderWait *wait = context;
    Game *g = wait->game;
    bench_timer_poll(&g->timer);
    /* A stalled peer can still own the framebuffer or scratch. Stop the match
       before any of those resources can be reused. */
    if (g->timer.ticks - wait->start >= 4u * g->ticks_per_second) fail(g, 25);
}

static void wait_for_render_job(Game *g)
{
    RenderWait wait = {g, g->timer.ticks};
    game_audio_slave_wait_job(poll_render_job, &wait);
}

static void run_slave_world_job(void *ctx, uint32_t arg)
{
    (void)arg;
    const SlaveWorldJob *j = (const SlaveWorldJob *)((uintptr_t)ctx | 0x20000000u);
    SlaveWorldJob local = *j;
    int rc;
    if (local.stage2) {
        rc = game_render_world_rect_stage2(local.scene, &local.camera, local.width, local.height,
                                           local.x0, local.x1, local.y0, local.y1,
                                           local.color, local.depth, NULL,
                                           local.textures, local.mode, local.pinned_page,
                                           local.pinned_window, local.scratch, local.scratch_bytes,
                                           local.deferred);
    } else {
        rc = game_render_world_rect_stage1(local.scene, &local.camera, local.width, local.height,
                                           local.x0, local.x1, local.y0, local.y1,
                                           local.color, local.depth, NULL,
                                           local.textures, local.mode, local.bvh, local.pinned_page,
                                           local.pinned_window, local.scratch, local.scratch_bytes,
                                           local.deferred);
        *(volatile uint32_t *)((uintptr_t)&((SlaveWorldJob *)ctx)->done_ticks | 0x20000000u) =
            *(const volatile uint32_t *)((uintptr_t)local.master_ticks | 0x20000000u);
    }
    *(volatile int *)((uintptr_t)&((SlaveWorldJob *)ctx)->result | 0x20000000u) = rc;
}

__attribute__((noinline))
static bool render_world_dual(Game *g, unsigned view_idx, const WorldScene *scene, const ViewCamera *camera,
                              unsigned width, unsigned height, uint8_t *col, uint16_t *dep,
                              const RasterHooks *hooks, unsigned mode, bool allow_dual)
{
    unsigned scratch_bytes = game_render_scratch_bytes();
    view_idx &= 1u;
    /* Vertical split rounded to 4 pixels for 32-bit aligned clears on both halves. */
    unsigned lo = width >= 128u ? 36u : 24u;
    unsigned hi = width > lo * 2u ? ((width - lo) & ~3u) : ((width >> 1) & ~3u);
    unsigned mid_x = (width >= 48u) ? (unsigned)(g->split_row[view_idx] & ~3u) : ((width >> 1) & ~3u);
    if (mid_x < lo || mid_x > hi) mid_x = (width >> 1) & ~3u;
    game_render_set_pvs_cluster(nav_collision_cluster_at(&g->collision, camera->position));
    if (!allow_dual || !mid_x || mid_x >= width ||
        scratch_bytes > sizeof(slave_scratch_buf)) {
fallback:
        return game_render_world_band(scene, camera, width, height, 0, height, col, dep,
                                      hooks, &g->textures, mode, &g->hierarchy, 0, 0) == 0;
    }
    uint8_t pin = g->pinned_page >= GAME_BANK_FIRST_PAGE ? g->pinned_page : (uint8_t)GAME_BANK_FIRST_PAGE;
    const uint8_t *win = NULL;
#if GAME_BANKED
    win = game_bank_window(pin);
    if (!win) {
        pin = (uint8_t)GAME_BANK_FIRST_PAGE;
        win = game_bank_window(pin);
        if (!win) return false;
    }
#endif
    /* Poll WDT without stalling Slave with update_match during parallel st1/st2; service progress right after. */
    RasterHooks timing = {bench_timer_poll, &g->timer};
    void *slave_scratch = slave_scratch_buf;
    GameRenderDeferred *slave_def = &slave_def_buf;
    GameRenderDeferred *master_def = &master_def_buf;
    bench_timer_poll(&g->timer);
    uint32_t w_t0 = g->timer.ticks;
    slave_world_job_data = (SlaveWorldJob){
        scene, *camera, width, height, mid_x, width, 0, height, col, dep, &g->textures, mode,
        &g->hierarchy, pin, 0, win, slave_scratch, scratch_bytes, slave_def, &g->timer.ticks, w_t0, 0
    };
    if (!game_audio_slave_submit_job(run_slave_world_job, &slave_world_job_data, 0)) goto fallback;
    int mrc = game_render_world_rect_stage1(scene, camera, width, height,
                                            0, mid_x, 0, height,
                                            col, dep, &timing, &g->textures, mode, &g->hierarchy,
                                            pin, win, NULL, 0, master_def);
    bench_timer_poll(&g->timer);
    uint32_t master_st1 = g->timer.ticks - w_t0;
    wait_for_render_job(g);
    master_cache_purge();
    uint32_t all_st1 = g->timer.ticks - w_t0;
    if (width >= 48u && all_st1 > 8u) {
        uint32_t wait_ticks = all_st1 - master_st1;
        uint32_t diff = 0;
        int8_t dir = 0;
        if (wait_ticks > 3u) {
            diff = wait_ticks;
            dir = 1;
        } else if (wait_ticks <= 2u && master_st1 > 10u) {
            uint32_t s_done = slave_world_job_data.done_ticks - w_t0;
            if (s_done < master_st1 && master_st1 - s_done > 4u) {
                diff = master_st1 - s_done;
                dir = -1;
            }
        }
        if (dir) {
            int mag = diff > (master_st1 >> 2) ? 12 : diff > (master_st1 >> 3) ? 8 : 4;
            if (dir + g->split_dir[view_idx] == 0 && mag > 4) mag -= 4;
            int next_x = (int)mid_x + (dir > 0 ? mag : -mag);
            if (next_x < (int)lo) next_x = (int)lo;
            if (next_x > (int)hi) next_x = (int)hi;
            g->split_row[view_idx] = (uint8_t)next_x;
        }
        g->split_dir[view_idx] = dir;
    }
    if (mrc || slave_world_job_data.result) return false;
    if (master_def->overflow || slave_def->overflow) goto fallback;
#if GAME_BANKED
    uint32_t mask = master_def->page_mask | slave_def->page_mask;
    uint32_t bit = 1u << GAME_BANK_FIRST_PAGE;
    for (unsigned p = GAME_BANK_FIRST_PAGE; mask && p < 32u; ++p, bit <<= 1) {
        if (!(mask & bit)) continue;
        mask &= ~bit;
        win = game_bank_window(p);
        if (!win) return false;
        bool s_has = (slave_def->page_mask & bit) != 0;
        bool m_has = (master_def->page_mask & bit) != 0;
        bool s_ran = false;
        if (s_has) {
            slave_world_job_data.pinned_page = (uint8_t)p;
            slave_world_job_data.pinned_window = win;
            slave_world_job_data.stage2 = 1;
            slave_world_job_data.result = 0;
            s_ran = game_audio_slave_submit_job(run_slave_world_job, &slave_world_job_data, 0) != 0;
            if (!s_ran) return false;
        }
        if (m_has) {
            if (game_render_world_rect_stage2(scene, camera, width, height,
                                              0, mid_x, 0, height,
                                              col, dep, &timing, &g->textures, mode,
                                              (uint8_t)p, win, NULL, 0, master_def)) {
                if (s_ran) wait_for_render_job(g);
                return false;
            }
        }
        if (s_ran) {
            wait_for_render_job(g);
            master_cache_purge();
            if (slave_world_job_data.result) return false;
        }
    }
#endif
    /* Defer progress(g) to draw_world so Master simulation overlaps Slave sky. */
    unsigned m_def = (unsigned)master_def->tri_count + master_def->spill_count;
    unsigned s_def = (unsigned)slave_def->tri_count + slave_def->spill_count;
    if (m_def + s_def > 0u) {
        uint8_t m_dom = master_def->dominant_page;
        uint8_t s_dom = slave_def->dominant_page;
        if (s_def > m_def + 16u && s_dom >= GAME_BANK_FIRST_PAGE)
            g->pinned_page = s_dom;
        else if (m_dom >= GAME_BANK_FIRST_PAGE && (s_dom != pin || m_def > s_def + 32u))
            g->pinned_page = m_dom;
        else if (s_dom >= GAME_BANK_FIRST_PAGE)
            g->pinned_page = s_dom;
    }
    g->world_lod_state = 0;
    return true;
}

typedef struct {
    const GameSky *sky;
    ViewCamera camera;
    unsigned width, height, x0, x1, y0, y1;
    int32_t tan_x;
    uint8_t *color;
    const uint16_t *depth;
} SlaveSkyJob;

static SlaveSkyJob slave_sky_job_data;

static void run_slave_sky_job(void *ctx, uint32_t arg)
{
    (void)arg;
    SlaveSkyJob j = *(const SlaveSkyJob *)((uintptr_t)ctx | 0x20000000u);
    game_sky_draw_rect(j.sky, &j.camera, j.width, j.height, j.x0, j.x1, j.y0, j.y1,
                       j.tan_x, j.color, j.depth, NULL);
}

typedef struct {
    const uint8_t *src;
    volatile uint32_t *dst;
    unsigned y0, y1;
    unsigned is_expand2;
} SlaveExpandJob;

static SlaveExpandJob slave_expand_job_data;

MAIN_HOT static void expand_band(const uint8_t *source, volatile uint32_t *destination,
                                 unsigned y0, unsigned y1, unsigned is_expand2, const RasterHooks *hooks)
{
    if (is_expand2) {
        for (unsigned y = y0; y < y1; ++y) {
            volatile uint32_t *r0 = destination + y * 160u;
            volatile uint32_t *r1 = r0 + 80u;
            const uint8_t *in = source + y * 160u;
            const uint8_t *end = in + 160u;
            while (in < end) {
                uint32_t a0 = in[0], b0 = in[1];
                uint32_t p0 = (((a0 << 8) | a0) << 16) | (b0 << 8) | b0;
                uint32_t a1 = in[2], b1 = in[3];
                uint32_t p1 = (((a1 << 8) | a1) << 16) | (b1 << 8) | b1;
                in += 4;
                r0[0] = p0; r0[1] = p1; r0 += 2;
                r1[0] = p0; r1[1] = p1; r1 += 2;
            }
            if (hooks && hooks->progress && !(y & 3u)) hooks->progress(hooks->context);
        }
    } else {
        const uint32_t rep = UINT32_C(0x01010101);
        for (unsigned y = y0; y < y1; ++y) {
            volatile uint32_t *r0 = destination + y * 320u;
            volatile uint32_t *r1 = r0 + 80u;
            volatile uint32_t *r2 = r0 + 160u;
            volatile uint32_t *r3 = r0 + 240u;
            const uint8_t *in = source + y * 80u;
            const uint8_t *end = in + 80u;
            while (in < end) {
                uint32_t p0 = (uint32_t)in[0] * rep;
                uint32_t p1 = (uint32_t)in[1] * rep;
                uint32_t p2 = (uint32_t)in[2] * rep;
                uint32_t p3 = (uint32_t)in[3] * rep;
                in += 4;
                r0[0] = p0; r0[1] = p1; r0[2] = p2; r0[3] = p3; r0 += 4;
                r1[0] = p0; r1[1] = p1; r1[2] = p2; r1[3] = p3; r1 += 4;
                r2[0] = p0; r2[1] = p1; r2[2] = p2; r2[3] = p3; r2 += 4;
                r3[0] = p0; r3[1] = p1; r3[2] = p2; r3[3] = p3; r3 += 4;
            }
            if (hooks && hooks->progress && !(y & 3u)) hooks->progress(hooks->context);
        }
    }
}

static void run_slave_expand_job(void *ctx, uint32_t arg)
{
    (void)arg;
    SlaveExpandJob j = *(const SlaveExpandJob *)((uintptr_t)ctx | 0x20000000u);
    expand_band(j.src, j.dst, j.y0, j.y1, j.is_expand2, NULL);
}

typedef struct {
    const GameUi *ui;
    const GameUiAssets *assets;
    GameUiCanvas canvas;
    GameUiViewport view;
    const GameUiHud *hud;
    unsigned full;
} SlaveHudJob;

static SlaveHudJob slave_hud_job_data;

static void run_slave_hud_job(void *ctx, uint32_t arg)
{
    (void)arg;
    SlaveHudJob j = *(const SlaveHudJob *)((uintptr_t)ctx | 0x20000000u);
    j.canvas.progress = NULL;
    j.canvas.context = NULL;
    if (j.full) game_ui_draw_hud(j.ui, j.assets, &j.canvas, j.view, j.hud);
    else game_ui_draw_hud_split(j.ui, j.assets, &j.canvas, j.view, j.hud, 1u);
}

static unsigned octant(int64_t x, int64_t y)
{
    uint64_t ax = x < 0 ? (uint64_t)-x : (uint64_t)x;
    uint64_t ay = y < 0 ? (uint64_t)-y : (uint64_t)y;
    if (ay <= (ax >> 1)) return x < 0 ? 4u : 0u;
    if (ax <= (ay >> 1)) return y < 0 ? 6u : 2u;
    if (x < 0) return y < 0 ? 5u : 3u;
    return y < 0 ? 7u : 1u;
}

__attribute__((noinline))
static unsigned vehicle_sprite_angle(int64_t dx, int64_t dy, uint32_t yaw)
{
    /* Continuous 64-step trig rotation into vehicle local frame before single octant():
       eliminates 22.5-deg double-quantization snapping when driving or circling vehicles. */
    static const uint8_t qsin[17] = {
        0, 25, 50, 74, 98, 121, 142, 162, 181, 198, 213, 226, 237, 245, 251, 255, 255
    };
    unsigned a = (yaw + 0x02000000u) >> 26;
    unsigned q = (a >> 4) & 3u, i = a & 15u;
    int32_t s = q == 0 ? qsin[i] : q == 1 ? qsin[16u - i] : q == 2 ? -(int32_t)qsin[i] : -(int32_t)qsin[16u - i];
    int32_t c = q == 0 ? qsin[16u - i] : q == 1 ? -(int32_t)qsin[i] : q == 2 ? -(int32_t)qsin[16u - i] : qsin[i];
    int32_t sx = (int32_t)(dx >> 8), sy = (int32_t)(dy >> 8);
    return octant((int64_t)sx * s - (int64_t)sy * c, (int64_t)sx * c + (int64_t)sy * s);
}

static uint32_t read_be32(const uint8_t *p)
{
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | p[3];
}

MAIN_COLD(draw_teleporter_portal)
static void draw_teleporter_portal(const Game *g, const ViewPrepared *view, const int32_t cam_pos[3],
                                   const int32_t pad_pos[3], uint8_t *colors, const uint16_t *depth_view, uint32_t tick)
{
    /* Glowing animated Halo CE emerald-green teleporter energy curtain, strictly LOS & Z-tested. */
    int32_t tp_mid[3] = {pad_pos[0], pad_pos[1], pad_pos[2] + 36045};
    int32_t tp_hi[3] = {pad_pos[0], pad_pos[1], pad_pos[2] + 52428};
    if (!nav_collision_los_clear(&g->collision, cam_pos, tp_mid) &&
        !nav_collision_los_clear(&g->collision, cam_pos, tp_hi)) return;
    ViewVertex w = {.x = tp_mid[0], .y = tp_mid[1], .z = tp_mid[2]};
    ViewVertex c;
    ViewProjectedVertex proj;
    if (view_transform(view, &w, &c) != VIEW_OK ||
        c.z < view->frustum.near_z || c.z > view->frustum.far_z) return;
    if (view_project_vertex(view, &c, c.z, &proj) != VIEW_OK) return;
    uint32_t cz = (uint32_t)c.z;
    if (!cz) return;
    /* Tight doorway aperture matching Halo CE teleporter_shield width (0.66u) x height (1.06u). */
    unsigned rw = (unsigned)(((uint32_t)view->focal_x_q16 >> 12) * 84u / cz);
    unsigned rh = (unsigned)(((uint32_t)view->focal_y_q16 >> 12) * 136u / cz);
    int vw = (int)view->viewport.width, vh = (int)view->viewport.height;
    if (rw < 2u || rh < 3u || (int)rw > vw || (int)rh > vh) return;
    int cx = proj.raster.x / 16, cy = proj.raster.y / 16;
    int x0 = cx - (int)rw, x1 = cx + (int)rw, y0 = cy - (int)rh, y1 = cy + (int)rh;
    if (x0 < 0) x0 = 0;
    if (x1 > vw) x1 = vw;
    if (y0 < 0) y0 = 0;
    if (y1 > vh) y1 = vh;
    if (x0 >= x1 || y0 >= y1) return;
    /* Exact hyperbolic depth with zero pull-forward bias so portals never bleed in front of geometry. */
    uint16_t pz = proj.raster.depth;
    uint8_t bright = g->overshield_ink[2] ? g->overshield_ink[2] : GAME_UI_HUD_INK;
    uint8_t green = g->orb_green;
    const uint8_t *noise = game_grenade_fx_shield_noise(&g->grenade_fx);
    unsigned phase = (tick * 3u) & 15u;
    unsigned inv_w = (16u << 8) / rw, inv_h = (16u << 8) / rh;
    for (int py = y0; py < y1; ++py) {
        int dy = py < cy ? cy - py : py - cy;
        unsigned yn = ((unsigned)dy * inv_h) >> 8;
        unsigned y2 = (yn * yn) >> 1;
        unsigned row = (unsigned)py * (unsigned)vw;
        const uint8_t *nrow = noise ? noise + ((((unsigned)py + phase) & 15u) << 4) : NULL;
        for (int px = x0; px < x1; ++px) {
            if (pz >= depth_view[row + (unsigned)px]) continue;
            int dx = px < cx ? cx - px : px - cx;
            unsigned xn = ((unsigned)dx * inv_w) >> 8;
            if (xn * xn + y2 > 256u) continue;
            unsigned n = nrow ? nrow[((unsigned)px + (tick >> 1)) & 15u] : 128u;
            if ((xn >= 12u || n < 78u) && ((px ^ py ^ (int)tick) & 1)) continue;
            colors[row + (unsigned)px] = (n > 175u && xn < 11u) ? bright : green;
        }
    }
}

static unsigned sprite_angle(const ViewCamera *viewer, const ViewCamera *actor)
{
    int64_t dx = (int64_t)viewer->position[0] - actor->position[0];
    int64_t dy = (int64_t)viewer->position[1] - actor->position[1];
    int64_t x = dx * actor->basis[0] + dy * actor->basis[1];
    int64_t y = -dx * actor->basis[1] + dy * actor->basis[0];
    return octant(x, y);
}

typedef struct {
    uint8_t *color;
    uint16_t *depth;
} WorldPixels;

typedef struct {
    int32_t cam[3];
    int32_t rx, ry, rz;
    int32_t ux, uy, uz;
    int32_t fx, fy, fz;
    int32_t near_q14, far_q14;
    int32_t tan_x_q8, tan_y_q8;
} PropCone;

static inline int32_t shift_right_16(int32_t v)
{
    return (int32_t)(int16_t)((uint32_t)v >> 16);
}

static inline PropCone prop_cone_init(const ViewCamera *camera, const ViewFrustum *frustum)
{
    return (PropCone){
        .cam = {camera->position[0], camera->position[1], camera->position[2]},
        .rx = shift_right_16(camera->basis[0]), .ry = shift_right_16(camera->basis[1]), .rz = shift_right_16(camera->basis[2]),
        .ux = shift_right_16(camera->basis[3]), .uy = shift_right_16(camera->basis[4]), .uz = shift_right_16(camera->basis[5]),
        .fx = shift_right_16(camera->basis[6]), .fy = shift_right_16(camera->basis[7]), .fz = shift_right_16(camera->basis[8]),
        .near_q14 = (int32_t)((uint32_t)frustum->near_z >> 2),
        .far_q14 = (int32_t)((uint32_t)frustum->far_z >> 2),
        .tan_x_q8 = (int32_t)((uint32_t)frustum->tan_x >> 8) + 8,
        .tan_y_q8 = (int32_t)((uint32_t)frustum->tan_y >> 8) + 8
    };
}

__attribute__((noinline))
static bool prop_in_cone(const PropCone *c, const int32_t pos[3], int32_t margin_q16)
{
    int32_t margin = (int32_t)((uint32_t)margin_q16 >> 2);
    int32_t dx = shift_right_16(pos[0] - c->cam[0]);
    int32_t dy = shift_right_16(pos[1] - c->cam[1]);
    int32_t dz = shift_right_16(pos[2] - c->cam[2]);
    int32_t z = dx * c->fx + dy * c->fy + dz * c->fz;
    if (z < c->near_q14 - margin || z > c->far_q14 + margin) return false;
    uint32_t z_q6 = z > 0 ? ((uint32_t)z >> 8) : 0u;
    if (z_q6 > 65536u) return true;
    int32_t x = dx * c->rx + dy * c->ry + dz * c->rz;
    int32_t ax = x < 0 ? -x : x;
    if (ax > (int32_t)z_q6 * c->tan_x_q8 + margin) return false;
    int32_t y = dx * c->ux + dy * c->uy + dz * c->uz;
    int32_t ay = y < 0 ? -y : y;
    if (ay > (int32_t)z_q6 * c->tan_y_q8 + margin) return false;
    return true;
}

__attribute__((noinline))
static void draw_prop_fx(Game *g, const ViewPrepared *view, const int32_t position[3],
                         const GameSpriteBank *bank, const GameSpriteDimensions *dimensions, const uint8_t *remap,
                         unsigned kind, unsigned id, unsigned angle, WorldPixels target, const GameSpriteFx *fx)
{
    unsigned width = view->viewport.width, height = view->viewport.height;
    ViewVertex origin = {.x = position[0], .y = position[1], .z = position[2]};
    ViewVertex center;
    GameSprite sprite;
    GameSpriteSize size;
    ViewProjectedVertex projected;
    if (view_transform(view, &origin, &center) != VIEW_OK ||
        center.z < view->frustum.near_z || center.z > view->frustum.far_z) return;
    if (!game_sprite_size(dimensions, kind, id, angle, &size)) return;
    center.x += size.center_right_q16;
    center.y += size.center_up_q16;
    int64_t ax = center.x < 0 ? -(int64_t)center.x : (int64_t)center.x;
    if ((ax << 16) > (int64_t)center.z * view->frustum.tan_x) return;
    int64_t ay = center.y < 0 ? -(int64_t)center.y : (int64_t)center.y;
    if ((ay << 16) > (int64_t)center.z * view->frustum.tan_y) return;
    if (view_project_vertex(view, &center, center.z, &projected) != VIEW_OK) return;
    /* Projected screen coordinates have four fractional pixel bits. */
    uint64_t scaled_w = ((uint64_t)view->focal_x_q16 * (uint32_t)size.width_q16) >> 20;
    uint64_t scaled_h = ((uint64_t)view->focal_y_q16 * (uint32_t)size.height_q16) >> 20;
    uint32_t cz = (uint32_t)center.z;
    if (scaled_w < cz || scaled_h < cz) return;
    unsigned w = (scaled_w > UINT32_MAX ? UINT32_MAX : (uint32_t)scaled_w) / cz;
    unsigned h = (scaled_h > UINT32_MAX ? UINT32_MAX : (uint32_t)scaled_h) / cz;
    if (w > 4 * width || h > 4 * height) return;
    int draw_x = projected.raster.x / 16 - (int)(w / 2);
    int draw_y = projected.raster.y / 16 - (int)(h / 2);
    int x0 = draw_x < 0 ? 0 : draw_x;
    int y0 = draw_y < 0 ? 0 : draw_y;
    int x1 = draw_x + (int)w > (int)width ? (int)width : draw_x + (int)w;
    int y1 = draw_y + (int)h > (int)height ? (int)height : draw_y + (int)h;
    if (x0 >= x1 || y0 >= y1) return;
    if (target.depth) {
        uint16_t pz = projected.raster.depth;
        if (pz >= target.depth[(unsigned)((y0 + y1) >> 1) * width + (unsigned)((x0 + x1) >> 1)] &&
            pz >= target.depth[(unsigned)y0 * width + (unsigned)x0] &&
            pz >= target.depth[(unsigned)(y1 - 1) * width + (unsigned)(x1 - 1)]) {
            const uint16_t *drow = target.depth + (unsigned)y0 * width;
            bool visible = false;
            for (int py = y0; py < y1 && !visible; ++py, drow += width)
                for (int px = x0; px < x1; ++px)
                    if (pz < drow[px]) { visible = true; break; }
            if (!visible) return;
        }
    }
    if (!game_sprite_find(bank, kind, id, angle, &sprite)) return;
    RasterHooks timing = {bench_timer_poll, &g->timer};
    if (fx && fx->flags)
        game_sprite_blit_fx(&sprite, remap, target.color, target.depth, width, height,
                            draw_x, draw_y, w, h, projected.raster.depth, fx, &timing);
    else
        game_sprite_blit_serviced(&sprite, remap, target.color, target.depth, width, height,
                                  draw_x, draw_y, w, h, projected.raster.depth, &timing);
}

static void draw_prop(Game *g, const ViewPrepared *view, const int32_t position[3],
                      const GameSpriteBank *bank, const GameSpriteDimensions *dimensions, const uint8_t *remap,
                      unsigned kind, unsigned id, unsigned angle, WorldPixels target)
{
    draw_prop_fx(g, view, position, bank, dimensions, remap, kind, id, angle, target, NULL);
}

typedef struct {
    Game *g;
    const ViewPrepared *view;
    const PropCone *cone;
    WorldPixels target;
    bool sprites_ready;
} SourcePropCtx;

__attribute__((noinline))
static bool draw_source_prop(SourcePropCtx *ctx, const int32_t position[3],
                             unsigned kind_id, unsigned angle, int32_t margin_q16)
{
    if (margin_q16 >= 0 && !prop_in_cone(ctx->cone, position, margin_q16)) return true;
    Game *g = ctx->g;
    if (!ctx->sprites_ready) {
        if (!game_asset_access(g->cart.assets[GAME_SPRITES])) return false;
        ctx->sprites_ready = true;
    }
    draw_prop(g, ctx->view, position, &g->sprites, &g->sprite_dimensions, g->sprite_remap,
              kind_id >> 8, kind_id & 255u, angle, ctx->target);
    return true;
}

/* Fast zero-radius BSP LOS occlusion check with stance height, close-range
   lateral corner-peek probes, and staggered per-actor caching so 3P Spartans
   and shield FX never bleed through walls without synchronized raycast spikes. */
__attribute__((noinline))
static bool actor_los_visible(Game *g, unsigned port, unsigned actor_idx,
                              const ViewCamera *camera, const ActorFrame *actor,
                              bool *raycast_done)
{
    uint32_t tick = g->match.tick;
    if (port < GAME_UI_PORTS && actor_idx < MATCH_ACTORS &&
        g->los_cache_tick[port][actor_idx]) {
        uint32_t age = tick - g->los_cache_tick[port][actor_idx];
        uint32_t ttl = 5u + (actor_idx & 3u);
        if (age < ttl || (*raycast_done && age < ttl + 2u))
            return g->los_cache_val[port][actor_idx] != 0;
    }
    *raycast_done = true;
    int32_t target[3] = {actor->pose.position[0], actor->pose.position[1], actor->pose.position[2]};
    if (!actor->alive) target[2] -= (int32_t)(g->motion.eye_to_center >> 1);
    int32_t torso[3] = {target[0], target[1], target[2] - (int32_t)(g->motion.eye_to_center >> 1)};
    bool visible = nav_collision_los_clear(&g->collision, camera->position, torso) ||
                   nav_collision_los_clear(&g->collision, camera->position, target);
    if (!visible) {
        /* Close-range lateral corner-peek probes within ~6 world units (Q16 = 393216). */
        int32_t dx = target[0] - camera->position[0], dy = target[1] - camera->position[1];
        if (dx > -393216 && dx < 393216 && dy > -393216 && dy < 393216) {
            int32_t rx = (int32_t)(((int64_t)camera->basis[0] * (int32_t)(g->motion.radius >> 1)) >> 30);
            int32_t ry = (int32_t)(((int64_t)camera->basis[1] * (int32_t)(g->motion.radius >> 1)) >> 30);
            int32_t side_l[3] = {torso[0] - rx, torso[1] - ry, torso[2]};
            int32_t side_r[3] = {torso[0] + rx, torso[1] + ry, torso[2]};
            visible = nav_collision_los_clear(&g->collision, camera->position, side_l) ||
                      nav_collision_los_clear(&g->collision, camera->position, side_r);
        }
    }
    if (port < GAME_UI_PORTS && actor_idx < MATCH_ACTORS) {
        g->los_cache_tick[port][actor_idx] = tick ? tick : 1u;
        g->los_cache_val[port][actor_idx] = (uint8_t)visible;
    }
    return visible;
}

__attribute__((noinline))
static GameSpriteFx build_actor_fx(const Game *g, uint8_t hit_ticks, uint8_t recharge_ticks,
                                   uint8_t shield_depleted, uint8_t has_overshield,
                                   uint8_t has_camo, bool arm_only)
{
    GameSpriteFx fx = {0};
    if (hit_ticks) fx.flags |= GAME_SPRITE_FX_SHIELD_HIT;
    if (shield_depleted) fx.flags |= GAME_SPRITE_FX_SHIELD_DEPLETED;
    if (has_overshield) fx.flags |= GAME_SPRITE_FX_OVERSHIELD;
    if (recharge_ticks && recharge_ticks <= 18u) {
        fx.flags |= GAME_SPRITE_FX_SHIELD_RECHARGE;
        /* One-shot 18-tick bottom-to-top wipe (sentinel 255 = done until next damage). */
        unsigned progress_q8 = (unsigned)recharge_ticks * 14u;
        fx.wipe_y = (uint8_t)(progress_q8 > 255u ? 255u : progress_q8);
    }
    if (has_camo) fx.flags |= GAME_SPRITE_FX_CAMO;
    if (!fx.flags) return fx;
    if (arm_only && g->first_person.colors >= 4u) {
        uint8_t arm_end = g->needler_ammo.emissive_index
                          ? (uint8_t)(g->first_person.colors - 2u)
                          : (uint8_t)(g->first_person.colors - 1u);
        fx.flags |= GAME_SPRITE_FX_ARM_MASK;
        fx.armor_min = (uint8_t)(arm_end - 2u);
        fx.armor_max = arm_end;
    }
    fx.phase = (uint8_t)(g->match.tick & 255u);
    /* Guarantee crisp high-contrast Halo cyan/white base shield & golden-white Overshield Fresnel inks. */
    fx.shield_ink[0] = g->shield_ink[0];
    fx.shield_ink[1] = GAME_UI_HUD_INK;
    fx.shield_ink[2] = g->overshield_ink[2] ? g->overshield_ink[2] : GAME_UI_HUD_INK;
    fx.overshield_ink[0] = g->overshield_ink[0] ? g->overshield_ink[0] : g->hud_warning_color;
    fx.overshield_ink[1] = g->overshield_ink[1] ? g->overshield_ink[1] : g->hud_warning_color;
    fx.overshield_ink[2] = g->overshield_ink[2] ? g->overshield_ink[2] : GAME_UI_HUD_INK;
    fx.camo_edge_ink = GAME_UI_HUD_INK;
    fx.noise_16x16 = game_grenade_fx_shield_noise(&g->grenade_fx);
    return fx;
}

typedef struct {
    unsigned pose, shot_age, shot_variant;
    uint32_t shot_started;
    int8_t offset_x, offset_y;
    GameSpriteFx fx;
} WeaponFrame;

__attribute__((noinline))
static GameUiWaypoint goal_waypoint(const ViewPrepared *view, WorldPixels target, unsigned scale,
                                     unsigned kind, const int32_t position[3])
{
    ViewVertex world = {.x = position[0], .y = position[1], .z = position[2] + 41288};
    if (kind == GAME_UI_GOAL_HOME) world.y += 32768;
    ViewVertex point;
    if (view_transform(view, &world, &point) != VIEW_OK) return (GameUiWaypoint){0};
    unsigned width = view->viewport.width, height = view->viewport.height;
    ViewProjectedVertex projection;
    if (view_project_vertex(view, &point, point.z, &projection) != VIEW_OK)
        return game_ui_place_waypoint(kind, point.x / 4096, -point.y / 4096, 0, 0,
                                      width * scale, height * scale, 0);
    int x = projection.raster.x / 16, y = projection.raster.y / 16;
    bool occluded = x >= 0 && y >= 0 && x < (int)width && y < (int)height &&
                   target.depth[y * width + x] < projection.raster.depth;
    int dx = point.x / 1024, dy = point.y / 1024, dz = point.z / 1024;
    uint64_t square = (uint64_t)((int64_t)dx * dx + (int64_t)dy * dy + (int64_t)dz * dz);
    unsigned decimeters = square > UINT32_MAX ? 9999 :
                          game_ui_integer_sqrt((uint32_t)square) * 3048u / 6400u;
    return game_ui_place_waypoint(kind, x * (int)scale - (int)(width * scale / 2),
                                  y * (int)scale - (int)(height * scale / 2), 1, occluded,
                                  width * scale, height * scale, decimeters);
}

static ViewPrepared sprite_view_cache[GAME_UI_PORTS];

__attribute__((noinline))
static const ViewPrepared *prepare_sprite_view(unsigned port, const ViewCamera *camera,
                                               const ViewFrustum *frustum, const ViewViewport *viewport,
                                               ViewPrepared *fallback)
{
    ViewPrepared *dst = port < GAME_UI_PORTS ? &sprite_view_cache[port] : fallback;
    if (port < GAME_UI_PORTS && dst->tag &&
        dst->frustum.near_z == frustum->near_z && dst->frustum.far_z == frustum->far_z &&
        dst->frustum.tan_x == frustum->tan_x && dst->frustum.tan_y == frustum->tan_y &&
        dst->viewport.x == viewport->x && dst->viewport.y == viewport->y &&
        dst->viewport.width == viewport->width && dst->viewport.height == viewport->height) {
        unsigned i;
        for (i = 0; i < 9u && dst->camera.basis[i] == camera->basis[i]; ++i) {}
        if (i == 9u) {
            dst->camera.position[0] = camera->position[0];
            dst->camera.position[1] = camera->position[1];
            dst->camera.position[2] = camera->position[2];
            return dst;
        }
    }
    if (view_prepare(camera, frustum, viewport, dst) != VIEW_OK) return NULL;
    return dst;
}

typedef struct {
    const FrameSnapshot *snap;
    WorldPixels target;
    unsigned view_idx, width, height, port, scale;
    int32_t tan_x;
    uint8_t has_ctf, has_oddball;
} SpritePass;

__attribute__((noinline))
static void draw_sprites(Game *g, const SpritePass *pass, GameUiWaypoint *waypoint)
{
    static const uint8_t bit8[8] = {1u, 2u, 4u, 8u, 16u, 32u, 64u, 128u};
    const FrameSnapshot *snap = pass->snap;
    unsigned view_idx = pass->view_idx;
    const ViewCamera *camera = &snap->cameras[view_idx];
    const ActorFrame *actors = snap->actors;
    const VehicleFrame *vehicles = snap->vehicles;
    unsigned occupied_vehicle = snap->occupied[view_idx];
    const uint8_t *available = snap->available;
    const GrenadeScene *grenades = &snap->grenades;
    const MatchFlag *flags = pass->has_ctf ? snap->flags : NULL;
    const MatchFlag *ball = pass->has_oddball ? &snap->ball : NULL;
    unsigned port = pass->port, width = pass->width, height = pass->height, scale = pass->scale;
    int32_t tan_x = pass->tan_x;
    WorldPixels target = pass->target;
    ViewPrepared fallback_view;
    ViewViewport viewport = {0, 0, (uint16_t)width, (uint16_t)height};
    ViewFrustum frustum = {g->scene.near_z, g->scene.far_z, tan_x, (int32_t)((uint32_t)tan_x * height / width)};
    uint8_t *colors = target.color;
    const ViewPrepared *prepared = prepare_sprite_view(port, camera, &frustum, &viewport, &fallback_view);
    if (!prepared) return;
    const int32_t *wp_pos = NULL;
    unsigned wp_kind = 0;
    if (flags) {
        unsigned team = g->match.config.teams[port];
        if (flags[team ^ 1u].carrier == port) {
            wp_kind = GAME_UI_GOAL_HOME;
            wp_pos = g->ctf.home[team];
        } else {
            wp_kind = GAME_UI_GOAL_FLAG;
            wp_pos = flags[team ^ 1u].position;
        }
    } else if (ball && ball->carrier != port) {
        wp_kind = GAME_UI_GOAL_BALL;
        wp_pos = ball->position;
    } else if (g->match.config.mode == MATCH_KOTH && g->koth.count) {
        wp_kind = GAME_UI_GOAL_HILL;
        wp_pos = g->match.hill.position;
    }
    if (wp_pos) *waypoint = goal_waypoint(prepared, target, scale, wp_kind, wp_pos);
    PropCone cone = prop_cone_init(camera, &frustum);
    bool actor_sprites_ready = false;
    bool raycast_done = false;
    for (unsigned i = 0; i < MATCH_ACTORS; ++i) {
        if (i == port || !actors[i].visible) continue;
        const ViewCamera *actor = &actors[i].pose;
        /* Frustum-cone pre-check skips BSP LOS raycasts for bots outside FOV. */
        if (!prop_in_cone(&cone, actor->position, 393216)) {
            if (port < GAME_UI_PORTS) {
                g->los_cache_tick[port][i] = 0;
                g->los_cache_val[port][i] = 0;
            }
            continue;
        }
        if (!actor_los_visible(g, port, i, camera, &actors[i], &raycast_done)) continue;
        if (!actor_sprites_ready) {
            if (!game_asset_access(g->cart.assets[GAME_ACTOR_SPRITES])) return;
            actor_sprites_ready = true;
        }
        int32_t feet[3] = {actor->position[0], actor->position[1], actor->position[2] -
                          (int32_t)(g->motion.eye_to_center + g->motion.radius + g->motion.half_segment)};
        if (actors[i].crouched) feet[2] += (int32_t)g->motion.eye_to_center;
        unsigned stance = actors[i].stance;
        unsigned angle = game_actor_frame(&g->actor_schedule, (uint8_t)stance,
                                           (uint8_t)sprite_angle(camera, actor), actors[i].age);
        GameSpriteFx fx = build_actor_fx(g, actors[i].shield_hit_ticks, actors[i].shield_recharge_ticks,
                                         actors[i].shield_depleted, actors[i].has_overshield,
                                         actors[i].has_camo, false);
        draw_prop_fx(g, prepared, feet, &g->actor_sprites, &g->actor_dimensions, g->actor_remap[g->actor_color[i]],
                     GAME_SPRITE_PLAYER, stance, angle, target, fx.flags ? &fx : NULL);
        int32_t hand[3];
        if (actors[i].weapon < MATCH_WEAPONS &&
            game_held_weapon_anchor(&g->held_weapons, actor, feet, stance, angle / 8, hand))
            draw_prop(g, prepared, hand, &g->held_weapons.sprites, &g->held_weapons.dimensions, g->held_weapons.remap,
                      GAME_SPRITE_WEAPON, actors[i].weapon, angle & 7u, target);
    }
    progress(g);
    SourcePropCtx spc = {g, prepared, &cone, target, false};
    if (ball && ball->carrier != port) {
        const int32_t *position = ball->position;
        int32_t hand[3];
        if (ball->carrier < MATCH_ACTORS) {
            const ActorFrame *carrier = &actors[ball->carrier];
            unsigned stance = carrier->stance;
            unsigned frame = game_actor_frame(&g->actor_schedule, (uint8_t)stance,
                                               (uint8_t)sprite_angle(camera, &carrier->pose), carrier->age);
            if (game_held_weapon_anchor(&g->held_weapons, &carrier->pose, position, stance, frame / 8, hand))
                position = hand;
        }
        if (!draw_source_prop(&spc, position, (GAME_SPRITE_PICKUP << 8) | MATCH_BALL_SPRITE, 0, 393216))
            return;
    }
    if (flags)
        for (unsigned team = 0; team < 2; ++team)
            if (flags[team].carrier != port &&
                !draw_source_prop(&spc, flags[team].position,
                                  (GAME_SPRITE_PICKUP << 8) | (MATCH_PICKUP_KINDS + team), 0, 393216))
                return;
    for (unsigned i = 0; i < g->pickup_count; ++i) {
        if (!(available[i >> 3] & bit8[i & 7u])) continue;
        const MatchPickup *item = &g->pickups[i];
        if (!draw_source_prop(&spc, item->position, (GAME_SPRITE_PICKUP << 8) | item->weapon, 0, 393216))
            return;
    }
    for (unsigned i = 0; i < MATCH_DROPS; ++i) {
        const MatchDrop *drop = &grenades->drops[i];
        if (!drop->active) continue;
        if (!draw_source_prop(&spc, drop->position,
                              (GAME_SPRITE_PICKUP << 8) | (MATCH_PICKUP_FRAG + drop->kind), 0, 393216))
            return;
    }
    unsigned own_veh = g->match.actors[port].vehicle;
    bool own_turret = false;
    if (own_veh < g->garage.count) {
        const GameVehicle *ov = &g->garage.vehicles[own_veh];
        const GameVehicleRule *orule = &g->garage.rules[ov->kind];
        unsigned oseat = g->match.actors[port].seat;
        own_turret = ov->kind == GAME_VEHICLE_SCORPION || ov->kind == GAME_VEHICLE_STATIONARY_TURRET ||
                     (oseat < orule->seat_count && (orule->seats[oseat].flags & GAME_VEHICLE_SEAT_GUNNER) &&
                      !(orule->seats[oseat].flags & 4u));
    }
    for (unsigned i = 0; i < g->garage.count; ++i) {
        const VehicleFrame *vehicle = &vehicles[i];
        if (!vehicle->visible || i == occupied_vehicle ||
            !prop_in_cone(&cone, vehicle->position, 589824)) continue;
        int64_t dx = (int64_t)camera->position[0] - vehicle->position[0];
        int64_t dy = (int64_t)camera->position[1] - vehicle->position[1];
        /* Lock own driven Ghost/Banshee/Warthog to exact centered rear view (6);
           use continuous body-frame trig for all other vehicles to stop 22.5-deg snapping. */
        unsigned angle = (i == own_veh && !own_turret) ? 6u : vehicle_sprite_angle(dx, dy, vehicle->yaw);
        if (vehicle->kind == GAME_VEHICLE_BANSHEE) {
            int64_t elevation = (int64_t)camera->position[2] - vehicle->position[2];
            uint64_t horizontal = (uint64_t)(dx < 0 ? -dx : dx) + (uint64_t)(dy < 0 ? -dy : dy);
            if ((uint64_t)(elevation < 0 ? -elevation : elevation) * 8u > horizontal)
                angle += elevation < 0 ? 8u : 16u;
        }
        angle += vehicle->turret_heading * 8u;
        if (!draw_source_prop(&spc, vehicle->position, (GAME_SPRITE_VEHICLE << 8) | vehicle->kind, angle, -1))
            return;
    }
    progress(g);
    const uint16_t *depth_view = target.depth;
    /* Render glowing animated green Halo CE teleporter curtains at all authored portal pads. */
    if (g->teleporters.rows && g->teleporters.count) {
        const uint8_t *trow = g->teleporters.rows;
        for (unsigned ti = 0; ti < g->teleporters.count; ++ti, trow += 36u) {
            int32_t p_from[3] = {(int32_t)read_be32(trow), (int32_t)read_be32(trow + 4), (int32_t)read_be32(trow + 8)};
            if (prop_in_cone(&cone, p_from, 393216))
                draw_teleporter_portal(g, prepared, camera->position, p_from, colors, depth_view, grenades->tick);
        }
    }
    RasterHooks hooks = {progress, g};
    uint8_t fx_vis = 0;
    for (unsigned i = 0; i < grenades->count; ++i) {
        const GrenadeFrame *grenade = &grenades->grenades[i];
        int32_t gpos[3] = {grenade->position[0], grenade->position[1], grenade->position[2]};
        if (grenade->attached < MATCH_ACTORS) {
            if (grenade->attached == port) continue;
            if (port < GAME_UI_PORTS && !g->los_cache_val[port][grenade->attached]) continue;
            /* Bias stuck plasma slightly toward camera so it renders cleanly in front of the flat Spartan billboard. */
            for (unsigned k = 0; k < 3u; ++k)
                gpos[k] -= (int32_t)(((int64_t)camera->basis[6u + k] * 18350) >> 30);
        }
        if (!prop_in_cone(&cone, gpos, 393216)) continue;
        if (!draw_source_prop(&spc, gpos,
                              (GAME_SPRITE_PICKUP << 8) | (MATCH_PICKUP_FRAG + grenade->kind - 1u), 0, -1))
            return;
        if (grenade->armed) {
            fx_vis |= grenade_fx_draw(&g->grenade_fx, FX_PLASMA_ARMING, 0, gpos,
                                      prepared, colors, depth_view, &hooks);
            /* Pulsing cyan-white stuck/armed plasma beacon (accelerates in final 24 ticks). */
            unsigned fast_pulse = grenade->fuse_ticks <= 24u ? ((grenades->tick >> 1) & 1u)
                                                             : ((grenades->tick >> 2) & 1u);
            uint32_t rad = (grenade->attached != MATCH_NONE ? 14746u : 10240u) + (fast_pulse ? 4096u : 0u);
            fx_vis |= world_weapon_fx_draw_orb(
                gpos, rad, g->shield_ink[2], fast_pulse ? g->shield_ink[2] : g->orb_cyan,
                NULL, g->orb_cyan, prepared, colors, depth_view);
        }
    }
    for (unsigned i = 0; i < MATCH_GRENADE_BLASTS; ++i) {
        const MatchGrenadeBlast *blast = &grenades->blasts[i];
        if (!blast->grenade || !prop_in_cone(&cone, blast->position, 524288)) continue;
        unsigned age = grenades->tick - blast->tick;
        unsigned layer = blast->grenade == 1 ? FX_FRAG_FLASH : FX_PLASMA_BLAST;
        if (blast->grenade == 1)
            fx_vis |= grenade_fx_draw(&g->grenade_fx, FX_FRAG_SMOKE, age, blast->position,
                                      prepared, colors, depth_view, &hooks);
        fx_vis |= grenade_fx_draw(&g->grenade_fx, layer, age, blast->position, prepared, colors, depth_view, &hooks);
    }
    for (unsigned i = 0; i < grenades->bolt_count; ++i) {
        const BoltFrame *b = &grenades->bolts[i];
        if (!prop_in_cone(&cone, b->position, 393216)) continue;
        const int32_t *tail = (b->age_ticks || b->weapon == MATCH_WEAPON_FLAMETHROWER) ? b->tail : NULL;
        if (b->weapon == MATCH_WEAPON_ROCKET ||
            b->weapon == MATCH_MOUNTED_PROJECTILE_BASE + GAME_VEHICLE_ROCKET_HOG) {
            fx_vis |= world_weapon_fx_draw_rocket(
                b->position, tail, 9830u, g->ember_orange, g->overshield_ink[2],
                g->scorch_dark, prepared, colors, depth_view);
        } else if (b->weapon == MATCH_WEAPON_NEEDLER) {
            /* Crisp, slender glowing pink Needler crystal shard + short tapered tail. */
            fx_vis |= world_weapon_fx_draw_needle(
                b->position, tail, g->overshield_ink[2], g->orb_pink, prepared, colors, depth_view);
        } else {
            uint32_t rad = 7373u;
            uint8_t core = g->overshield_ink[2], mid = g->ember_orange, tr = g->scorch_dark;
            if (b->weapon == MATCH_MOUNTED_PROJECTILE_BASE + GAME_VEHICLE_SCORPION) {
                rad = 14746u;
            } else if (b->weapon == MATCH_CHARGED_PROJECTILE ||
                       b->weapon == MATCH_WEAPON_FUEL_ROD ||
                       b->weapon == MATCH_MOUNTED_PROJECTILE_BASE + MATCH_MOUNTED_BANSHEE_ID) {
                rad = b->weapon == MATCH_CHARGED_PROJECTILE ? 11469u : 13107u;
                mid = tr = g->orb_green;
            } else if (b->weapon == MATCH_WEAPON_FLAMETHROWER) {
                unsigned age_c = b->age_ticks > 20u ? 20u : b->age_ticks;
                rad = 6554u + age_c * 594u;
                tr = g->blood_bright;
            } else {
                core = g->shield_ink[2];
                mid = g->orb_cyan;
                tr = g->shield_ink[0];
            }
            fx_vis |= world_weapon_fx_draw_orb(
                b->position, rad, core, mid, tail, tr, prepared, colors, depth_view);
        }
    }
    for (unsigned i = 0; i < BLOOD_FX_MAX; ++i) {
        BloodBurst *b = &g->blood_fx[i];
        if (!b->active || grenades->tick < b->tick) continue;
        unsigned age = grenades->tick - b->tick;
        if (age >= 8u) { b->active = 0; continue; }
        if (!prop_in_cone(&cone, b->position, 262144)) continue;
        /* Every droplet pixel is strictly Z-tested against world depth_view. */
        fx_vis |= world_weapon_fx_draw_blood_droplets(
            b->position, age, b->seed, g->blood_bright, g->blood_dark, prepared, colors, depth_view);
    }
    static const uint8_t scorch_max_age[3] = {90u, 45u, 14u};
    for (unsigned i = 0; i < SCORCH_FX_MAX; ++i) {
        ScorchMark *s = &g->scorch_fx[i];
        if (!s->active || grenades->tick < s->tick) continue;
        unsigned age = grenades->tick - s->tick;
        if (age >= scorch_max_age[s->kind]) { s->active = 0; continue; }
        if (!prop_in_cone(&cone, s->position, (int32_t)(s->kind ? 262144u : s->radius_q16 + 262144u))) continue;
        if (s->kind == 2u) {
            fx_vis |= world_weapon_fx_draw_supercombine(
                s->position, age, 14u, s->dark_color, s->ember_color,
                prepared, colors, depth_view);
        } else if (s->kind == 1u) {
            /* Depth-tested against world depth_view so wall marks never bleed through walls. */
            world_weapon_fx_draw_impact_sparks(
                s->position, age, s->seed, s->dark_color, s->ember_color, g->scorch_dark,
                prepared, colors, depth_view);
        } else {
            world_weapon_fx_draw_scorch(
                s->position, s->radius_q16, age, 90u, s->dark_color, s->ember_color,
                prepared, colors, depth_view);
        }
    }
    for (unsigned i = 0; i < MATCH_TRACERS; ++i)
        if (grenades->tracers[i].kind)
            fx_vis |= game_tracer_draw(&g->grenade_fx, &grenades->tracers[i], grenades->tick,
                                       prepared, colors, depth_view);
    for (unsigned i = 0; i < MATCH_MOUNTED_FX; ++i) {
        const MatchMountedFx *fx = &grenades->mounted_fx[i];
        if (fx->layer) fx_vis |= mounted_fx_draw(&g->grenade_fx, fx->layer - 1u,
            grenades->tick - fx->tick, fx->position, prepared, colors, depth_view, &hooks, fx->actor == port);
    }
    g->effect_visible |= fx_vis;
    progress(g);
}

MAIN_COLD(blit_weapon_span_clipped)
static void blit_weapon_span_clipped(const uint8_t *p, const uint8_t *remap, uint8_t *dst,
                                     unsigned stride, int px, unsigned rem, unsigned bits)
{
    if (bits == 7u) {
        while (rem) {
            uint8_t q[8];
            unsigned take = rem >= 8u ? 8u : rem;
            unsigned b0 = p[0], b1 = take >= 2u ? p[1] : 0u, b2 = take >= 3u ? p[2] : 0u;
            unsigned b3 = take >= 4u ? p[3] : 0u, b4 = take >= 5u ? p[4] : 0u;
            unsigned b5 = take >= 6u ? p[5] : 0u, b6 = take >= 7u ? p[6] : 0u;
            p += 7;
            q[0] = remap[b0 & 127u];
            q[1] = remap[((b0 >> 7) | (b1 << 1)) & 127u];
            q[2] = remap[((b1 >> 6) | (b2 << 2)) & 127u];
            q[3] = remap[((b2 >> 5) | (b3 << 3)) & 127u];
            q[4] = remap[((b3 >> 4) | (b4 << 4)) & 127u];
            q[5] = remap[((b4 >> 3) | (b5 << 5)) & 127u];
            q[6] = remap[((b5 >> 2) | (b6 << 6)) & 127u];
            q[7] = remap[b6 >> 1];
            for (unsigned k = 0; k < take; ++k, ++px)
                if ((unsigned)px < stride) dst[px] = q[k];
            rem -= take;
        }
        return;
    }
    while (rem) {
        uint8_t q[4];
        unsigned take = rem >= 4u ? 4u : rem;
        unsigned b0 = p[0], b1 = take >= 2u ? p[1] : 0u, b2 = take >= 3u ? p[2] : 0u;
        p += 3;
        q[0] = remap[b0 & 63u];
        q[1] = remap[((b0 >> 6) | (b1 << 2)) & 63u];
        q[2] = remap[((b1 >> 4) | (b2 << 4)) & 63u];
        q[3] = remap[b2 >> 2];
        for (unsigned k = 0; k < take; ++k, ++px)
            if ((unsigned)px < stride) dst[px] = q[k];
        rem -= take;
    }
}

MAIN_HOT static void blit_weapon_sdram_1to1(const GameSprite *sprite, const uint8_t *remap,
                                            uint8_t *dst_base, unsigned stride, unsigned height,
                                            int x_off, int y_off)
{
    int y0 = y_off < 0 ? -y_off : 0;
    int y1 = y_off + (int)sprite->height > (int)height ? (int)height - y_off : (int)sprite->height;
    if (y0 >= y1) return;
    unsigned bits = sprite->row_spans == 3u ? 7u : 6u;
    uint8_t *dst = dst_base + (unsigned)(y_off + y0) * stride;
    /* Fast zero-variable-shift unpack for both 6-bit (4 px / 3 B) and 7-bit (8 px / 7 B) spans. */
    for (int sy = y0; sy < y1; ++sy, dst += stride) {
        unsigned off0 = ((unsigned)sprite->pixels[2u * (unsigned)sy] << 8) | sprite->pixels[2u * (unsigned)sy + 1u];
        unsigned off1 = ((unsigned)sprite->pixels[2u * (unsigned)sy + 2u] << 8) | sprite->pixels[2u * (unsigned)sy + 3u];
        const uint8_t *cursor = sprite->pixels + off0;
        const uint8_t *end = sprite->pixels + off1;
        while (cursor < end) {
            unsigned begin = cursor[0], count = cursor[1];
            const uint8_t *p = cursor + 2;
            cursor = p + ((count * bits + 7u) >> 3);
            int px = x_off + (int)begin;
            if (px >= (int)stride || px + (int)count <= 0) continue;
            unsigned rem = count;
            if (bits == 7u && px >= 0 && px + (int)count <= (int)stride) {
                uint8_t *out = dst + px;
                while (rem >= 8u) {
                    unsigned b0 = p[0], b1 = p[1], b2 = p[2], b3 = p[3];
                    unsigned b4 = p[4], b5 = p[5], b6 = p[6];
                    p += 7;
                    out[0] = remap[b0 & 127u];
                    out[1] = remap[((b0 >> 7) | (b1 << 1)) & 127u];
                    out[2] = remap[((b1 >> 6) | (b2 << 2)) & 127u];
                    out[3] = remap[((b2 >> 5) | (b3 << 3)) & 127u];
                    out[4] = remap[((b3 >> 4) | (b4 << 4)) & 127u];
                    out[5] = remap[((b4 >> 3) | (b5 << 5)) & 127u];
                    out[6] = remap[((b5 >> 2) | (b6 << 6)) & 127u];
                    out[7] = remap[b6 >> 1];
                    out += 8;
                    rem -= 8u;
                }
                if (rem) blit_weapon_span_clipped(p, remap, out, rem, 0, rem, 7u);
            } else {
                blit_weapon_span_clipped(p, remap, dst, stride, px, rem, bits);
            }
        }
    }
}

static void blit_weapon_vram_2x2(const GameSprite *sprite, const uint8_t *remap,
                                 volatile uint8_t *dst_base, unsigned stride, unsigned height,
                                 int x_off, int y_off)
{
    /* 2x2 VRAM blitter for 160x112 1P weapons onto 320x224 framebuffer using aligned 16-bit writes. */
    unsigned bits = sprite->row_spans == 3u ? 7u : 6u;
    int sx_off = x_off >> 1;
    unsigned dst_w16 = stride >> 1;
    volatile uint16_t *base16 = (volatile uint16_t *)(uintptr_t)dst_base;
    uint8_t tmp_row[160];
    for (unsigned sy = 0; sy < sprite->height; ++sy) {
        int dy0 = y_off + (int)(sy << 1);
        if (dy0 >= (int)height) break;
        if (dy0 + 1 < 0) continue;
        unsigned off0 = ((unsigned)sprite->pixels[2u * sy] << 8) | sprite->pixels[2u * sy + 1u];
        unsigned off1 = ((unsigned)sprite->pixels[2u * sy + 2u] << 8) | sprite->pixels[2u * sy + 3u];
        const uint8_t *cursor = sprite->pixels + off0;
        const uint8_t *end = sprite->pixels + off1;
        if (cursor == end) continue;
        volatile uint16_t *r0 = dy0 >= 0 ? base16 + (unsigned)dy0 * dst_w16 : NULL;
        volatile uint16_t *r1 = (dy0 + 1 < (int)height) ? base16 + (unsigned)(dy0 + 1) * dst_w16 : NULL;
        while (cursor < end) {
            unsigned begin = cursor[0], count = cursor[1];
            const uint8_t *p = cursor + 2;
            cursor = p + ((count * bits + 7u) >> 3);
            int px = sx_off + (int)begin;
            if (px >= (int)dst_w16 || px + (int)count <= 0) continue;
            unsigned n = count <= 160u ? count : 160u;
            blit_weapon_span_clipped(p, remap, tmp_row, n, 0, n, bits);
            for (unsigned k = 0; k < n; ++k, ++px) {
                if ((unsigned)px < dst_w16) {
                    uint16_t c = tmp_row[k];
                    c |= (uint16_t)(c << 8);
                    if (r0) r0[px] = c;
                    if (r1) r1[px] = c;
                }
            }
        }
    }
}

static __attribute__((noinline)) void draw_ar_display(
    const Game *g, const GameUiHud *hud, const ViewCamera *cam,
    volatile uint8_t *colors, unsigned stride, unsigned width, unsigned height,
    int x_base, int y_base, unsigned weapon_width, unsigned draw_h, unsigned pose)
{
    /* Source-grounded Halo CE MA5B transparent LCD readout directly over baked tapered display_fp:
       pitch-invariant 8-dir compass_plate arrow + Xbox numbers_plate 2-digit counter, recoil-tracked. */
    if (weapon_width < 120u || draw_h < 80u) return;
    bool hi = (weapon_width >= 240u && draw_h >= 160u);
    int rx_off = (pose == 16u) ? 5 : (pose == 17u) ? 3 : 0;
    int ry_off = (pose == 16u || pose == 17u) ? -1 : 0;
    /* Pitch-invariant horizontal forward (-R_y, R_x) mapped to Xbox compass_plate[0..7] (0=N, 2=W, 4=S, 6=E). */
    unsigned dir = (2u - octant(-cam->basis[1], cam->basis[0])) & 7u;
    if (hi) {
        /* Low detail 320x224: native 7x7 hollow ring + arrowhead matching Xbox compass_plate[0..7]. */
        static const uint8_t comp7[8][7] = {
            {0x08u, 0x1Cu, 0x3Eu, 0x22u, 0x22u, 0x1Cu, 0x00u},
            {0x70u, 0x78u, 0x74u, 0x22u, 0x22u, 0x1Cu, 0x00u},
            {0x00u, 0x1Cu, 0x3Au, 0x71u, 0x3Au, 0x1Cu, 0x00u},
            {0x00u, 0x1Cu, 0x22u, 0x22u, 0x74u, 0x78u, 0x70u},
            {0x00u, 0x1Cu, 0x22u, 0x22u, 0x3Eu, 0x1Cu, 0x08u},
            {0x00u, 0x1Cu, 0x22u, 0x22u, 0x17u, 0x0Fu, 0x07u},
            {0x00u, 0x1Cu, 0x2Eu, 0x47u, 0x2Eu, 0x1Cu, 0x00u},
            {0x07u, 0x0Fu, 0x17u, 0x22u, 0x22u, 0x1Cu, 0x00u},
        };
        int cx0 = x_base + 231 + rx_off * 2;
        int cy0 = y_base + 138 + ry_off * 2;
        for (int ry = 0; ry < 7; ++ry) {
            int py = cy0 + ry;
            if ((unsigned)py >= height) continue;
            volatile uint8_t *row = colors + (unsigned)py * stride;
            uint8_t bits = comp7[dir][ry];
            for (int rx = 0; rx < 7; ++rx)
                if ((bits & (0x40u >> rx)) && (unsigned)(cx0 + rx) < width)
                    row[cx0 + rx] = GAME_UI_HUD_INK;
        }
    } else {
        /* High detail 160x112 & 2P split: 5x5 hollow ring + arrowhead matching Xbox compass_plate[0..7]. */
        static const uint8_t comp5[8][5] = {
            {0x04u, 0x0Eu, 0x11u, 0x11u, 0x0Eu},
            {0x1Cu, 0x1Au, 0x11u, 0x09u, 0x06u},
            {0x06u, 0x0Du, 0x19u, 0x0Du, 0x06u},
            {0x06u, 0x09u, 0x11u, 0x1Au, 0x1Cu},
            {0x0Eu, 0x11u, 0x11u, 0x0Eu, 0x04u},
            {0x0Cu, 0x12u, 0x11u, 0x0Bu, 0x07u},
            {0x0Cu, 0x16u, 0x13u, 0x16u, 0x0Cu},
            {0x07u, 0x0Bu, 0x11u, 0x12u, 0x0Cu},
        };
        int cx0 = x_base + 115 + rx_off;
        int cy0 = y_base + 68 + ry_off;
        for (int ry = 0; ry < 5; ++ry) {
            int py = cy0 + ry;
            if ((unsigned)py >= height) continue;
            volatile uint8_t *row = colors + (unsigned)py * stride;
            uint8_t bits = comp5[dir][ry];
            for (int rx = 0; rx < 5; ++rx)
                if ((bits & (0x10u >> rx)) && (unsigned)(cx0 + rx) < width)
                    row[cx0 + rx] = GAME_UI_HUD_INK;
        }
    }
    /* Live 2-digit 3x5 ammo counter matching Xbox numbers_plate[0..9] (straight '1' & flat-top '7'). */
    static const uint16_t dfont[10] = {
        0x7B6Fu, 0x2492u, 0x73E7u, 0x73CFu, 0x5BC9u,
        0x79CFu, 0x79EFu, 0x7249u, 0x7BEFu, 0x7BCFu
    };
    unsigned mag = hud->magazine > 99u ? 99u : hud->magazine;
    uint8_t ink = mag <= 6u ? g->hud_low_color : mag <= 15u ? g->hud_warning_color : GAME_UI_HUD_INK;
    unsigned digs[2] = {mag / 10u, mag % 10u};
    unsigned sc = hi ? 2u : 1u;
    int nx0 = x_base + (hi ? 230 + rx_off * 2 : 115 + rx_off);
    int ny0 = y_base + (hi ? 148 + ry_off * 2 : 74 + ry_off);
    int dstride = hi ? 7 : 4;
    for (unsigned d = 0; d < 2u; ++d) {
        uint16_t bits = dfont[digs[d]];
        int ox = nx0 + (int)d * dstride;
        for (int ry = 0; ry < 5; ++ry) {
            for (unsigned sy = 0; sy < sc; ++sy) {
                int py = ny0 + ry * (int)sc + (int)sy;
                if ((unsigned)py >= height) continue;
                volatile uint8_t *row = colors + (unsigned)py * stride;
                for (int rx = 0; rx < 3; ++rx) {
                    if (!(bits & (0x4000u >> (ry * 3 + rx)))) continue;
                    int px = ox + rx * (int)sc;
                    if ((unsigned)px < width) row[px] = ink;
                    if (hi && (unsigned)(px + 1) < width) row[px + 1] = ink;
                }
            }
        }
    }
}

__attribute__((noinline))
static void draw_weapon(Game *g, unsigned port, unsigned occupied_vehicle, const GameUiHud *hud,
                        const WeaponFrame *weapon_frame, volatile uint8_t *colors,
                        unsigned stride, unsigned width, unsigned height)
{
    RasterHooks hooks = {progress, g};
    GameSprite weapon;
    if (hud->dead || hud->zoom_level || occupied_vehicle != MATCH_NONE || !game_asset_access(g->cart.assets[GAME_FIRST_PERSON]) ||
        !game_sprite_find(&g->first_person, GAME_SPRITE_WEAPON, hud->weapon,
                                      (uint8_t)weapon_frame->pose, &weapon)) return;
    unsigned weapon_width = height == weapon.height ? weapon.width : height * weapon.width / weapon.height;
    if (weapon_width > width) weapon_width = width;
    int weapon_left = (int)(width - weapon_width) / 2;
    /* Apply procedural recoil kick, Shotgun pump rack, reload dip, melee lunge, subtle overheat tremor & walk bob. */
    bool double_scale = stride == SCREEN_WIDTH || width >= 160u;
    int dx = double_scale ? (int)weapon_frame->offset_x * 2 : (int)weapon_frame->offset_x;
    int dy = double_scale ? (int)weapon_frame->offset_y * 2 : (int)weapon_frame->offset_y;
    if (hud->overheated) dx += ((g->match.tick & 2u) ? 1 : -1) * (double_scale ? 2 : 1);
    if (dy < 0) dy = 0;
    if (dy > (int)(height / 3u)) dy = (int)(height / 3u);
    unsigned draw_h = height - (unsigned)dy;
    const GameSpriteFx *wfx = weapon_frame->fx.flags ? &weapon_frame->fx : NULL;
    int muzzle_left = weapon_left + dx;
    if (muzzle_left < 0) muzzle_left = 0;
    if (muzzle_left + (int)weapon_width > (int)width) muzzle_left = (int)width - (int)weapon_width;

    const MatchActor *actor = &g->match.actors[port];
    const MatchInventory *current = &actor->inventory[actor->equipped];
    unsigned shot_age = weapon_frame->shot_age;
    const uint8_t *shn_noise = game_grenade_fx_shield_noise(&g->grenade_fx);
    /* Align 1P muzzle, charge orb & vent FX with the exact rendered weapon rect in both Low & High detail. */
    int fx_left = stride == SCREEN_WIDTH ? muzzle_left : weapon_left + dx;
    unsigned fx_h = stride == SCREEN_WIDTH ? draw_h : height;
    unsigned muzzle_pose = weapon_frame->pose;
    if (hud->weapon == MATCH_WEAPON_PLASMA_RIFLE && muzzle_pose >= 80u && muzzle_pose < 96u)
        muzzle_pose = 16u; /* Avoid top-edge ry=0 clip from overheated pose on the triggering shot. */
    unsigned orb_charge = (hud->charge > 0 && hud->weapon == MATCH_WEAPON_PLASMA_PISTOL) ? hud->charge : 0u;

    /* Anchored 1P Flamethrower nozzle flame jet sorted BEHIND the barrel/nozzle tip. */
    if (hud->weapon == MATCH_WEAPON_FLAMETHROWER && shot_age <= 3u && actor->alive &&
        actor->vehicle == MATCH_NONE && current->fired && current->weapon == hud->weapon &&
        !hud->overheated) {
        world_weapon_fx_draw_1p_flame_jet(
            colors, stride, (width << 16) | height, fx_left, dy, (weapon_width << 16) | fx_h,
            (g->match.tick << 2) | (shot_age & 3u),
            (uint32_t)g->overshield_ink[2] | ((uint32_t)g->ember_orange << 8) | ((uint32_t)g->blood_bright << 16));
        g->muzzle_visible = 1;
    }
    /* Depth-sort 1P muzzle flash BEHIND the weapon barrel/receiver so flashes burst cleanly out from the muzzle tip! */
    if (shot_age < MUZZLE_FX_TICKS && actor->alive && actor->vehicle == MATCH_NONE && current->fired &&
        current->weapon == hud->weapon && current->shot_started == weapon_frame->shot_started &&
        !hud->overheated &&
        game_asset_access(g->cart.assets[GAME_MUZZLE_FX])) {
        bool drew = muzzle_fx_draw(&g->muzzle_fx, hud->weapon, muzzle_pose,
                                   weapon_frame->shot_variant, shot_age,
                                   colors + (unsigned)dy * stride + (unsigned)muzzle_left,
                                   weapon_width, draw_h, stride, &hooks);
        if (hud->weapon == MATCH_WEAPON_PLASMA_PISTOL && weapon_frame->shot_variant) {
            orb_charge = 100u;
            drew = true;
        }
        g->muzzle_visible |= drew;
        /* Re-acquire GAME_FIRST_PERSON bank window after GAME_MUZZLE_FX access. */
        if (!game_asset_access(g->cart.assets[GAME_FIRST_PERSON])) return;
    }

    if (stride == SCREEN_WIDTH) {
        if (!wfx && (weapon.row_spans == 2u || weapon.row_spans == 3u) &&
            weapon_width == ((unsigned)weapon.width << 1) && height == ((unsigned)weapon.height << 1)) {
            blit_weapon_vram_2x2(&weapon, g->first_person_remap, colors, stride, height, weapon_left + dx, dy);
        } else {
            game_sprite_blit_overlay_fx(&weapon, g->first_person_remap,
                                        colors + (unsigned)dy * stride + (unsigned)muzzle_left, stride,
                                        weapon_width, draw_h, wfx, &hooks);
        }
    } else if (!wfx && (weapon.row_spans == 2u || weapon.row_spans == 3u) &&
               weapon_width == weapon.width && height == weapon.height) {
        blit_weapon_sdram_1to1(&weapon, g->first_person_remap, (uint8_t *)(uintptr_t)colors,
                               stride, height, weapon_left + dx, dy);
    } else {
        /* 1P / internal buffer blitter safely clips horizontal dx past viewport edges! */
        RasterHooks timing = {bench_timer_poll, &g->timer};
        if (wfx)
            game_sprite_blit_fx(&weapon, g->first_person_remap, colors, 0, stride, height,
                                weapon_left + dx, dy, weapon_width, height, 0, wfx, &timing);
        else
            game_sprite_blit_serviced(&weapon, g->first_person_remap, colors, 0, stride, height,
                                      weapon_left + dx, dy, weapon_width, height, 0, &timing);
    }
    if (hud->weapon == MATCH_WEAPON_ASSAULT_RIFLE && weapon_frame->pose < 32u) {
        draw_ar_display(g, hud, &actor->flight.current, colors, stride, width, height,
                        weapon_left + dx, dy, weapon_width, height, weapon_frame->pose);
    }
    if (hud->weapon == MATCH_WEAPON_NEEDLER) {
        GameSprite patch;
        unsigned px = 0, py = 0;
        if (needler_ammo_patch(&g->needler_ammo, &g->needler_view, weapon_frame->pose, hud->magazine,
                               &patch, &px, &py) && weapon.width && weapon.height) {
            unsigned dst_x = (unsigned)px * weapon_width / weapon.width;
            unsigned dst_y = (unsigned)py * height / weapon.height;
            unsigned dst_w = (unsigned)patch.width * weapon_width / weapon.width;
            unsigned dst_h = (unsigned)patch.height * height / weapon.height;
            if (!dst_w) dst_w = 1u;
            if (!dst_h) dst_h = 1u;
            if (stride == SCREEN_WIDTH) {
                unsigned oy = (unsigned)dy + dst_y;
                unsigned ox = (unsigned)muzzle_left + dst_x;
                if (oy < height && ox < width) {
                    if (oy + dst_h > height) dst_h = height - oy;
                    if (ox + dst_w > width) dst_w = width - ox;
                    game_sprite_blit_overlay_fx(&patch, g->first_person_remap,
                                                colors + oy * stride + ox, stride,
                                                dst_w, dst_h, wfx, &hooks);
                }
            } else {
                RasterHooks timing = {bench_timer_poll, &g->timer};
                if (wfx)
                    game_sprite_blit_fx(&patch, g->first_person_remap, colors, 0, stride, height,
                                        weapon_left + dx + (int)dst_x, dy + (int)dst_y, dst_w, dst_h, 0, wfx, &timing);
                else
                    game_sprite_blit_serviced(&patch, g->first_person_remap, colors, 0, stride, height,
                                              weapon_left + dx + (int)dst_x, dy + (int)dst_y, dst_w, dst_h, 0, &timing);
            }
        }
    }
    progress(g);
    /* 1P Plasma Pistol overcharge glow orb right between front claws (65%, 73%) with crackling tendrils. */
    if (orb_charge) {
        world_weapon_fx_draw_1p_charge_orb(
            colors, stride, width, height, fx_left, dy, weapon_width, fx_h,
            orb_charge, g->match.tick, g->overshield_ink[2], g->orb_green, shn_noise);
    }
    /* 1P Dual-vent overheat vapor plumes + pre-vent heat wisps (heat >= 70%) on Plasma Rifle / PP / Fuel Rod. */
    if ((hud->weapon == MATCH_WEAPON_PLASMA_RIFLE || hud->weapon == MATCH_WEAPON_PLASMA_PISTOL ||
         hud->weapon == MATCH_WEAPON_FUEL_ROD) &&
        (hud->overheated || (hud->heat_weapon && hud->heat >= 70u))) {
        uint8_t hot = g->overshield_ink[2] ? g->overshield_ink[2] : GAME_UI_HUD_INK;
        uint8_t mid = (hud->weapon == MATCH_WEAPON_PLASMA_PISTOL || hud->weapon == MATCH_WEAPON_FUEL_ROD)
                      ? g->orb_green : g->orb_cyan;
        uint8_t dim = (hud->weapon == MATCH_WEAPON_PLASMA_PISTOL || hud->weapon == MATCH_WEAPON_FUEL_ROD)
                      ? g->hud_overcharge_color : g->shield_ink[0];
        world_weapon_fx_draw_1p_overheat_vent(
            colors, stride, width, height, fx_left, dy, weapon_width, fx_h,
            hud->weapon, g->match.tick, hud->heat, hud->overheated != 0,
            hot, mid, dim, shn_noise);
    }
    progress(g);
}

MAIN_COLD(hud_motion)
static void hud_motion(const Game *g, const ViewCamera *camera, unsigned port, GameUiHud *hud)
{
    int32_t range = g->ui_assets.tracker_range_q8;
    if (!range) return;
    uint32_t seen_vehicles[2] = {0};
    bool team_play = match_is_team(&g->match.config);
    unsigned my_team = g->match.config.teams[port];
    for (unsigned i = 0; i < MATCH_ACTORS; ++i) {
        const MatchActor *actor = &g->match.actors[i];
        if (i == port || !actor->alive || !actor->tracker_motion ||
            (actor->vehicle != MATCH_NONE && actor->vehicle == g->match.actors[port].vehicle)) continue;
        if (actor->vehicle < GAME_VEHICLE_MAX) {
            uint32_t bit = 1u << (actor->vehicle & 31);
            uint32_t *seen = &seen_vehicles[actor->vehicle >> 5];
            if (*seen & bit) continue;
            *seen |= bit;
        }
        const int32_t *position = actor->flight.current.position;
        int32_t dx = (position[0] - camera->position[0]) / 256;
        int32_t dy = (position[1] - camera->position[1]) / 256;
        if (dx <= -range || dx >= range || dy <= -range || dy >= range ||
            (uint32_t)(dx * dx) + (uint32_t)(dy * dy) >= (uint32_t)range * range) continue;
        /* The right axis stays horizontal when the player pitches. */
        int32_t side = (int32_t)(((int64_t)camera->basis[0] * dx + (int64_t)camera->basis[1] * dy) / (1L << 30));
        int32_t behind = (int32_t)(((int64_t)camera->basis[1] * dx - (int64_t)camera->basis[0] * dy) / (1L << 30));
        uint8_t friendly = (uint8_t)(team_play && g->match.config.teams[i] == my_team);
        hud->contacts[hud->contact_count++] = (GameUiContact){
            (int8_t)(side * 14 / range), (int8_t)(behind * 14 / range), actor->tracker_motion, friendly};
    }
}

__attribute__((noinline))
static void snapshot_world_state(Game *g, const GameUi *ui, unsigned views, const unsigned ports[2],
                                 FrameSnapshot *snap)
{
    static const uint8_t bit8[8] = {1u, 2u, 4u, 8u, 16u, 32u, 64u, 128u};
    GrenadeScene *grenades = &snap->grenades;
    snap->flags[0] = g->match.flags[0];
    snap->flags[1] = g->match.flags[1];
    snap->ball = g->match.ball;
    grenades->tick = g->match.tick;
    grenades->count = 0;
    grenades->bolt_count = 0;
    __builtin_memcpy(grenades->mounted_fx, g->match.mounted_fx, sizeof(grenades->mounted_fx));
    __builtin_memcpy(grenades->tracers, g->match.tracers, sizeof(grenades->tracers));
    __builtin_memcpy(grenades->blasts, g->match.grenade_blasts, sizeof(grenades->blasts));
    __builtin_memcpy(grenades->drops, g->match.drops, sizeof(grenades->drops));
    for (unsigned i = 0; i < MATCH_PROJECTILES; ++i) {
        const MatchProjectile *p = &g->match.projectiles[i];
        if (!p->active) continue;
        if (p->grenade) {
            uint8_t stuck = p->attached != MATCH_NONE ? p->attached :
                            (p->attached_vehicle != MATCH_NONE ? (uint8_t)(MATCH_ACTORS + p->attached_vehicle) : (uint8_t)MATCH_NONE);
            grenades->grenades[grenades->count++] = (GrenadeFrame){
                {p->position[0], p->position[1], p->position[2]}, p->grenade,
                (uint8_t)(p->grenade == 2 && (p->settled || stuck != MATCH_NONE)),
                stuck,
                (uint8_t)(p->remaining_ticks > 255u ? 255u : p->remaining_ticks)};
        } else {
            BoltFrame *bf = &grenades->bolts[grenades->bolt_count++];
            int32_t tail_mul = p->weapon == MATCH_WEAPON_FLAMETHROWER ? 2 : 1;
            for (unsigned k = 0; k < 3u; ++k) {
                bf->position[k] = p->position[k];
                bf->tail[k] = p->position[k] - p->velocity[k] * tail_mul;
            }
            bf->weapon = p->weapon;
            bf->age_ticks = (uint8_t)(p->age_ticks > 255u ? 255u : p->age_ticks);
        }
    }
    for (unsigned i = 0; i < g->garage.count; ++i) {
        const GameVehicle *vehicle = &g->garage.vehicles[i];
        snap->vehicles[i] = (VehicleFrame){{vehicle->position[0], vehicle->position[1], vehicle->position[2]},
                                           vehicle->yaw, vehicle->kind, vehicle->available, vehicle->turret_heading};
    }
    __builtin_memset(snap->available, 0, sizeof(snap->available));
    for (unsigned i = 0; i < g->pickup_count; ++i)
        if (match_pickup_available(&g->match, i)) snap->available[i >> 3] |= bit8[i & 7u];
    for (unsigned i = 0; i < MATCH_ACTORS; ++i) {
        const MatchActor *actor = &g->match.actors[i];
        unsigned action = actor->body_action;
        uint32_t age = g->match.tick - actor->body_action_started;
        unsigned duration = game_actor_duration(&g->actor_schedule, (uint8_t)action);
        bool new_action = action != MATCH_NONE && actor->body_action_started != g->shown_actor_action[i];
        bool acting = duration && (age < duration || !actor->alive || new_action);
        if (acting && new_action) {
            g->shown_actor_action[i] = actor->body_action_started;
            if (actor->alive && age >= duration) age = duration / 2;
        }
        unsigned stance = acting ? action : actor->body_pose;
        if (stance >= g->actor_schedule.count) stance -= MATCH_BODY_PISTOL_FORWARD - MATCH_BODY_MOVE_FORWARD;
        bool carrying = (ui->setup.ctf && snap->flags[g->match.config.teams[i] ^ 1u].carrier == i) ||
                        (ui->setup.oddball && snap->ball.carrier == i);
        snap->actors[i] = (ActorFrame){.pose = actor->flight.current,
                                .age = acting ? age : g->match.tick - actor->body_pose_started,
                                .visible = (actor->alive || acting) && actor->role != MATCH_INACTIVE &&
                                           actor->vehicle == MATCH_NONE,
                                .stance = (uint8_t)stance,
                                .weapon = actor->alive && !carrying ? actor->inventory[actor->equipped].weapon : MATCH_NONE,
                                .alive = actor->alive,
                                .crouched = actor->crouched,
                                .shield_hit_ticks = actor->shield_hit_ticks,
                                .shield_recharge_ticks = actor->shield_recharge_ticks,
                                .shield_depleted = (uint8_t)(actor->alive && !actor->shield_q8 && !actor->overshield_q8),
                                .has_overshield = actor->overshield_q8 > 0,
                                .has_camo = actor->camo_ticks > 0};
    }
    for (unsigned i = 0; i < views; ++i) {
        const MatchActor *viewer = &g->match.actors[ports[i]];
        bool show_own = false;
        if (!game_vehicle_view_camera(&g->garage, &g->match, ports[i], &snap->cameras[i], &show_own))
            snap->cameras[i] = viewer->flight.current;
        /* In 3P chase camera, render the player's own vehicle cleanly ahead when clear of walls. */
        snap->occupied[i] = show_own ? MATCH_NONE : viewer->vehicle;
    }
}

__attribute__((noinline))
static void build_view_hud(Game *g, const GameUi *ui, unsigned port, const MatchFlag *ball,
                           const GameUiWaypoint *waypoint, GameUiHud *out_hud, WeaponFrame *out_weapon)
{
    const MatchActor *actor = &g->match.actors[port];
    const MatchInventory *weapon = &actor->inventory[actor->equipped];
    const MatchWeaponRule *rule = weapon->weapon < MATCH_WEAPONS ? &g->rules.weapons[weapon->weapon] : 0;
    bool battery = rule && rule->age_q16 && !rule->capacity;
    uint32_t pose_age = g->match.tick - weapon->pose_started;
    uint8_t pose = weapon->pose_action;
    if (rule && rule->charge_ticks && weapon->charge == rule->charge_ticks) {
        pose = MATCH_POSE_CHARGE_HOLD;
        pose_age = weapon->charge_pose_age;
    }
    unsigned shot_age = weapon->fired ? g->match.tick - weapon->shot_started : MUZZLE_FX_TICKS;
    unsigned carrying = ui->setup.ctf && g->match.flags[g->match.config.teams[port] ^ 1u].carrier == port;
    if (actor->alive && actor->vehicle == MATCH_NONE && !carrying) {
        /* A long terrain render may span the whole opening animation or muzzle flash.
           Guarantee each new action & shot shows on at least one rendered frame. */
        if (pose != MATCH_POSE_IDLE && pose != MATCH_POSE_CHARGE_HOLD &&
            g->shown_pose[port] != weapon->pose_started) {
            g->shown_pose[port] = weapon->pose_started;
            pose_age = 0;
        }
        if (weapon->fired && g->shown_shot[port] != weapon->shot_started) {
            g->shown_shot[port] = weapon->shot_started;
            shot_age = 0;
        }
    }
    /* Compute procedural 1P screen-space recoil kick, Shotgun chamber_wait pump-rack
       dip/snap, Sniper bolt cycle, reload dip + shell bump, melee thrust, and walk bob. */
    int proc_x = 0, proc_y = 0;
    if (actor->recoil_kick) {
        proc_y += (int)((actor->recoil_kick + 1u) >> 1);
        proc_x += (int)(actor->recoil_kick >> 2);
    }
    if (actor->pump_rack_ticks) {
        /* Shotgun pump-action rack: crisp downward dip then upward snap. */
        proc_y += actor->pump_rack_ticks > 4u ? 5 : 2;
        proc_x -= actor->pump_rack_ticks > 4u ? 2 : 0;
    }
    if (actor->bolt_ticks) {
        proc_y += 3;
        proc_x += 2;
    }
    if (actor->reload_dip_ticks) {
        int dip = (int)(actor->reload_dip_ticks > 8u ? 8u : actor->reload_dip_ticks);
        if (weapon->weapon == MATCH_WEAPON_SHOTGUN && (g->match.tick & 7u) < 3u) dip -= 2;
        proc_y += dip;
    }
    if (actor->melee_lunge_ticks) {
        static const int8_t mx[8] = {-1, -3, -6, -9, -10, -8, -5, -2};
        static const int8_t my[8] = {1, 2, 3, 4, 5, 4, 2, 1};
        unsigned mt = actor->melee_lunge_ticks > 8u ? 7u : (actor->melee_lunge_ticks - 1u);
        proc_x += mx[mt];
        proc_y += my[mt];
    }
    if (actor->walk_bob_phase && actor->grounded) {
        static const int8_t bob_x[8] = {0, 1, 2, 1, 0, -1, -2, -1};
        static const int8_t bob_y[8] = {0, 1, 2, 1, 0, 1, 2, 1};
        unsigned bp = (actor->walk_bob_phase >> 2) & 7u;
        proc_x += bob_x[bp];
        proc_y += bob_y[bp];
    }
    if (proc_x < -12) proc_x = -12;
    if (proc_x > 12) proc_x = 12;
    if (proc_y < 0) proc_y = 0;
    if (proc_y > 16) proc_y = 16;
    *out_weapon = (WeaponFrame){
        weapon->overheated ? game_pose_hot_frame(&g->pose_schedule, weapon->weapon, pose, pose_age) :
                             game_pose_frame(&g->pose_schedule, weapon->weapon, pose, pose_age),
        shot_age, weapon->shot_variant, weapon->shot_started,
        (int8_t)proc_x, (int8_t)proc_y,
        build_actor_fx(g, actor->shield_hit_ticks, actor->shield_recharge_ticks,
                       (uint8_t)(actor->alive && !actor->shield_q8 && !actor->overshield_q8),
                       actor->overshield_q8 > 0, actor->camo_ticks > 0, true)};
    uint8_t koth_state = GAME_UI_KOTH_NONE;
    if (g->match.config.mode == MATCH_KOTH) {
        koth_state = g->match.hill.status == MATCH_HILL_CONTESTED ? GAME_UI_KOTH_CONTESTED :
                     g->match.hill.status == MATCH_HILL_CONTROLLED ? GAME_UI_KOTH_CONTROLLED :
                     GAME_UI_KOTH_EMPTY;
    }
    uint8_t respawn_sec = actor->alive ? 0 : (uint8_t)((actor->respawn_ticks + MATCH_HZ - 1u) / MATCH_HZ);
    uint16_t max_shield = g->rules.shield_q8;
    uint32_t tick = g->match.tick;
    __builtin_memset(out_hud, 0, sizeof(*out_hud));
    out_hud->health = percent(actor->health_q8, g->rules.health_q8);
    out_hud->shield = percent(actor->shield_q8, max_shield);
    out_hud->overshield = (uint16_t)((actor->overshield_q8 * 100u) / max_shield);
    out_hud->magazine = weapon->loaded;
    out_hud->reserve = weapon->reserve;
    out_hud->grenades = actor->grenades[actor->grenade];
    out_hud->grenade = actor->grenade;
    out_hud->teleport_blocked = actor->teleport_blocked;
    out_hud->telefragged = actor->telefragged;
    out_hud->mounted_secondary = game_vehicle_has_secondary(&g->garage, actor);
    out_hud->weapon = weapon->weapon;
    out_hud->other_weapon = actor->inventory[actor->equipped ^ 1u].weapon;
    out_hud->dead = (uint8_t)!actor->alive;
    out_hud->port = (uint8_t)port;
    out_hud->ammo_fill = battery ? (uint8_t)(((UINT16_MAX - weapon->age) * 100u + 32767) / 65535u) :
                                   rule ? percent(weapon->loaded, rule->capacity) : 0;
    out_hud->charge_weapon = battery;
    out_hud->heat_weapon = rule && (rule->flags & MATCH_W_HEAT);
    out_hud->heat = rule ? percent(weapon->heat, rule->heat_limit) : 0;
    out_hud->charge = rule ? percent(weapon->charge, rule->charge_ticks) : 0;
    out_hud->overheated = weapon->overheated;
    out_hud->pistol_mode = weapon->weapon == MATCH_WEAPON_PISTOL && actor->pistol_mode_ticks ?
                           actor->pistol_semi + 1 : 0;
    out_hud->low_color = g->hud_low_color;
    out_hud->warning_color = g->hud_warning_color;
    out_hud->overcharge_color = g->hud_overcharge_color;
    out_hud->waypoint = *waypoint;
    out_hud->shield_trail = percent(actor->shield_trail, max_shield);
    out_hud->damage_dir_mask = actor->damage_dir_mask;
    __builtin_memcpy(out_hud->damage_dir_ticks, actor->damage_dir_ticks, 4u);
    out_hud->screen_flash_kind = actor->screen_flash_kind;
    out_hud->screen_flash_ticks = actor->screen_flash_ticks;
    out_hud->reticle_state = actor->reticle_state;
    out_hud->respawn_seconds = respawn_sec;
    out_hud->koth_state = koth_state;
    out_hud->zoom_level = actor->zoom_level;
    out_hud->crouched = actor->crouched;
    out_hud->camo_active = actor->camo_ticks > 0;
    out_hud->pulse_tick = (uint8_t)(tick & 255u);
    out_hud->ally_color = g->ally_color;
    out_hud->enemy_color = g->enemy_color;
    out_hud->shield_hit_ticks = actor->shield_hit_ticks;
    out_hud->shield_recharge_ticks = actor->shield_recharge_ticks;
    out_hud->other_grenades = actor->grenades[actor->grenade ^ 1u];
    out_hud->hit_confirm_ticks = actor->hit_confirm_ticks;
    out_hud->hit_confirm_kind = actor->hit_confirm_kind;
    if (actor->vehicle < g->garage.count) {
        const GameVehicle *vehicle = &g->garage.vehicles[actor->vehicle];
        const GameVehicleRule *mount = &g->garage.rules[vehicle->kind];
        unsigned seat_flags = actor->seat < mount->seat_count && vehicle->occupants[actor->seat] == port ?
                              mount->seats[actor->seat].flags : 0;
        if ((seat_flags & GAME_VEHICLE_SEAT_GUNNER) && mount->gun_damage_q8) {
            out_hud->weapon_context = GAME_UI_WEAPON_MOUNTED;
            out_hud->mount_kind = vehicle->kind;
        } else if (!(seat_flags & GAME_VEHICLE_SEAT_PERSONAL_WEAPONS)) {
            out_hud->weapon_context = GAME_UI_WEAPON_UNARMED;
        }
    }
    out_hud->tracker_phase = (uint8_t)game_ui_tracker_phase(&g->ui_assets, tick);
    if (carrying) {
        out_hud->weapon = MATCH_NONE;
        out_hud->has_flag = 1;
    }
    if (ui->setup.oddball && ball->carrier == port) {
        out_hud->weapon = MATCH_BALL_SPRITE;
        out_weapon->pose = game_pose_frame(&g->pose_schedule, MATCH_BALL_SPRITE, MATCH_POSE_MELEE,
                                           tick - g->match.ball_melee_started);
        out_weapon->shot_age = MUZZLE_FX_TICKS;
    }
    if (actor->alive) hud_motion(g, &actor->flight.current, port, out_hud);
}

__attribute__((noinline))
static bool draw_world(Game *g, const GameUi *ui, const GameUiCanvas *canvas)
{
    unsigned views = ui->setup.humans == 3 ? 2 : 1;
    bool high = ui->setup.detail == GAME_UI_DETAIL_HIGH;
    bool fast = ui->setup.detail == GAME_UI_DETAIL_FAST;
    game_render_set_lod_bias(0);
    game_render_set_fast_mode(fast);
    unsigned frame_width = high ? 160u : 80u;
    unsigned scale = high ? 2u : 4u;
    unsigned width = views == 2 && ui->setup.narrow_split ? (frame_width * 5u) >> 3 : frame_width;
    unsigned pad = (frame_width - width) >> 1;
    unsigned pane_height = (high ? 112u : 56u) / views;
    unsigned height = views == 2 && ui->setup.narrow_split == 2 ? (pane_height * 3u) >> 2 : pane_height;
    unsigned top_pad = (pane_height - height) >> 1;
    WorldScene scene = g->scene;
    if (pad) scene.tan_x = (int32_t)(((uint32_t)scene.tan_x * 5u) >> 3);
    unsigned mode = ui->setup.textures ? WORLD_BAKED : WORLD_FLAT;
    unsigned ports[2] = {(ui->setup.humans & 1) ? 0u : 1u, 1};
    GameUiHud hud[2];
    GameUiWaypoint waypoints[2] = {{0}};
    WeaponFrame overlay_weapon[2];
    uint8_t overlay_vehicle[2];
    /* 1P weapon & arm art is baked at crisp 160x112: draw 1:1 into cached SDRAM in 1P High,
       and draw via crisp 320-wide overlay in Low/Fast/2P Split-Screen so 1P weapons never drop to 80x56. */
    bool native_weapon = !high || views == 2u;
    FrameSnapshot snap;
    snapshot_world_state(g, ui, views, ports, &snap);
    RasterHooks hooks = {progress, g};
    /* High detail occupies the same storage as the low-detail cache. */
    uint16_t *world_depth = high ? depth.data.high : depth.data.low.world;
    if (high) {
        if (high_cache.bank_views[g->bank] != views) {
            high_cache.bank[g->bank][0].valid = 0;
            high_cache.bank[g->bank][1].valid = 0;
            high_cache.bank_views[g->bank] = views;
        }
        g->world_cache.views = 0;
    } else if (g->world_cache.views != views && !game_render_frame_cache_init(&g->world_cache,
                   depth.data.low.cached_color, depth.data.low.cached_depth, LOW_DETAIL_PIXELS, views)) {
        return false;
    }
    /* Defer progress(g) ticks across all Dual-SH-2 passes (Low/Fast and High) so
       Slave sky/expand/HUD never race with update_match(). */
    g->sim_defer = 1u;
    RasterHooks timing = {bench_timer_poll, &g->timer};
    g->frame_cached = 1;
    for (unsigned i = 0; i < views; ++i) {
        unsigned offset = i * width * height;
        WorldPixels target = {color.data + offset, world_depth + offset};
        uint8_t zfactor = match_actor_zoom_factor(&g->match.actors[ports[i]]);
        WorldScene view_scene = scene;
        if (zfactor > 1u) {
            int32_t min_tan_x = (int32_t)((4096u * width + height - 1u) / height);
            if (min_tan_x < 4096) min_tan_x = 4096;
            view_scene.tan_x = (int32_t)(view_scene.tan_x / zfactor);
            if (view_scene.tan_x < min_tan_x) view_scene.tan_x = min_tan_x;
        }
        GameRenderFrameKey key = {.camera = snap.cameras[i], .map_revision = g->cart.map_id + 1,
                                  .asset_revision = zfactor, .width = (uint16_t)width,
                                  .height = (uint16_t)height, .profile = (uint8_t)(mode + (fast ? WORLD_BAKED + 1 : 0))};
        GameRenderFrameEntry *cache_entry = &high_cache.bank[g->bank][i];
        bool restore, high_save = false;
        if (high) {
            unsigned count = width * height;
            bool eligible = count && count <= INTERNAL_PIXELS / views && !(count & 3u) &&
                            !(((uintptr_t)target.color | (uintptr_t)target.depth) & 3u);
            restore = eligible && cache_entry->valid && game_render_frame_key_equal(&cache_entry->key, &key);
            /* Admit a pose on its second presentation to avoid a VRAM write while moving. */
            high_save = eligible && !restore && high_cache.previous[i].valid &&
                        game_render_frame_key_equal(&high_cache.previous[i].key, &key);
            high_cache.previous[i].key = key;
            high_cache.previous[i].valid = 1;
            if (restore) high_cache_copy(i, count, target.color, target.depth, false, &hooks);
        } else {
            restore = game_render_frame_cache_restore(&g->world_cache, i, &key, target.color, target.depth, &hooks);
        }
        if (!restore) {
            g->frame_cached = 0;
            /* Cooperative Dual-SH-2 Pinned-Page + Deferred-Bucket world render in BOTH High (160x112) & Low (80x56). */
            if (!render_world_dual(g, i, &view_scene, &snap.cameras[i], width, height, target.color,
                                   target.depth, &hooks, mode, true)) { g->sim_defer = 0; return false; }
            if (g->sky.pixels) {
                bool overlap_sky = progress_step(g, false);
                unsigned master_x = overlap_sky ? ((width >> 2) & ~3u)
                                                : ((width >> 1) & ~3u);
                slave_sky_job_data = (SlaveSkyJob){
                    &g->sky, snap.cameras[i], width, height, master_x, width, 0, height,
                    view_scene.tan_x, target.color, target.depth
                };
                bool dual_sky = master_x < width &&
                                game_audio_slave_submit_job(run_slave_sky_job, &slave_sky_job_data, 0);
                if (dual_sky && overlap_sky) progress_step(g, true);
                if (!dual_sky || master_x)
                    game_sky_draw_rect(&g->sky, &snap.cameras[i], width, height,
                                       0, dual_sky ? master_x : width, 0, height,
                                       view_scene.tan_x, target.color, target.depth, &timing);
                if (dual_sky) {
                    wait_for_render_job(g);
                    master_cache_purge();
                }
            } else {
                progress_step(g, true);
            }
            if (high_save) {
                high_cache_copy(i, width * height, target.color, target.depth, true, &hooks);
                cache_entry->key = key;
                cache_entry->valid = 1;
            }
            if (!high)
                game_render_frame_cache_store(&g->world_cache, i, &key, target.color,
                                              target.depth, &hooks);
        }
        SpritePass sp = {&snap, target, i, width, height, ports[i], scale,
                         view_scene.tan_x, ui->setup.ctf, ui->setup.oddball};
        draw_sprites(g, &sp, &waypoints[i]);
    }
    for (unsigned i = 0; i < views; ++i) {
        WeaponFrame weapon_frame;
        unsigned port = ports[i];
        build_view_hud(g, ui, port, &snap.ball, &waypoints[i], &hud[i], &weapon_frame);
        uint8_t veh = g->match.actors[port].vehicle;
        if (native_weapon) {
            overlay_weapon[i] = weapon_frame;
            overlay_vehicle[i] = veh;
        } else draw_weapon(g, port, veh, &hud[i], &weapon_frame,
                           color.data + i * width * height, width, width, height);
    }
    if (pad) {
        /* Move packed rows from the end so the centered image can share its
           buffer with the full-width frame. The world cache holds packed rows. */
        for (unsigned i = views; i-- > 0;)
            for (unsigned y = pane_height; y-- > 0;) {
                uint8_t *output_row = color.data + (i * pane_height + y) * frame_width;
                if (y >= top_pad && y < top_pad + height) {
                    const uint8_t *input_row = color.data + (i * height + y - top_pad) * width;
                    for (unsigned x = width; x-- > 0;) output_row[pad + x] = input_row[x];
                    for (unsigned x = 0; x < pad; ++x) {
                        output_row[x] = GAME_UI_HUD_BACK;
                        output_row[frame_width - 1 - x] = GAME_UI_HUD_BACK;
                    }
                } else for (unsigned x = 0; x < frame_width; ++x) output_row[x] = GAME_UI_HUD_BACK;
                progress(g);
            }
    }
    if (color.before != canary || color.after != canary || depth.before != canary || depth.after != canary) {
        g->sim_defer = 0;
        return false;
    }
    volatile uint32_t *destination = (volatile uint32_t *)pixels;
    unsigned rows = high ? 112u : 56u;
    unsigned half_rows = rows >> 1;
    bool overlap_exp = progress_step(g, false);
    unsigned master_rows = overlap_exp ? (high ? 32u : (g->ui.setup.bots ? 12u : 16u)) : half_rows;
    slave_expand_job_data = (SlaveExpandJob){
        color.data, destination, master_rows, rows, high
    };
    bool dual_exp = game_audio_slave_submit_job(run_slave_expand_job, &slave_expand_job_data, 0) != 0;
    if (dual_exp && overlap_exp) progress_step(g, true);
    expand_band(color.data, destination, 0, dual_exp ? master_rows : rows, high, &timing);
    if (dual_exp) wait_for_render_job(g);
    GameUiViewport viewports[2];
    for (unsigned i = 0; i < views; ++i) {
        viewports[i] = (GameUiViewport){(uint16_t)(pad * scale),
                                        (uint16_t)((i * pane_height + top_pad) * scale),
                                        (uint16_t)(width * scale),
                                        (uint16_t)(height * scale)};
        if (native_weapon)
            draw_weapon(g, ports[i], overlay_vehicle[i], &hud[i], &overlay_weapon[i],
                        pixels + viewports[i].y * SCREEN_WIDTH + viewports[i].x,
                        SCREEN_WIDTH, viewports[i].width, viewports[i].height);
    }
    /* Zero SSF bank switches occur from here on: safe for Dual-SH-2 parallel HUD. */
    if (views == 2u || (viewports[0].width >= 256u && viewports[0].height >= 160u)) {
        bool full = views == 2u;
        if (!full) game_ui_draw_hud_split(ui, &g->ui_assets, canvas, viewports[0], &hud[0], 0u);
        slave_hud_job_data = (SlaveHudJob){ui, &g->ui_assets, *canvas, viewports[full ? 1 : 0],
                                           &hud[full ? 1 : 0], full ? 1u : 0u};
        bool dual_hud = game_audio_slave_submit_job(run_slave_hud_job, &slave_hud_job_data, 0) != 0;
        if (full) game_ui_draw_hud(ui, &g->ui_assets, canvas, viewports[0], &hud[0]);
        else game_ui_draw_hud_split(ui, &g->ui_assets, canvas, viewports[0], &hud[0], 2u);
        if (dual_hud) wait_for_render_job(g);
        else if (full) game_ui_draw_hud(ui, &g->ui_assets, canvas, viewports[1], &hud[1]);
        else game_ui_draw_hud_split(ui, &g->ui_assets, canvas, viewports[0], &hud[0], 1u);
        g->sim_defer = 0;
        if (!full) game_ui_draw_hud_split(ui, &g->ui_assets, canvas, viewports[0], &hud[0], 3u);
        else progress(g);
    } else {
        g->sim_defer = 0;
        game_ui_draw_hud(ui, &g->ui_assets, canvas, viewports[0], &hud[0]);
    }
    return true;
}

static unsigned bind_map(Game *g, GameCartridge cartridge, const RasterHooks *hooks, GameAudioBank *audio_bank)
{
    g->cart = cartridge;
    g->pinned_page = GAME_BANK_FIRST_PAGE;
    g->split_row[0] = g->split_row[1] = 40u;
    g->split_dir[0] = g->split_dir[1] = 0;
    g->world_lod_state = 0;
    game_render_set_pvs_cluster(-1);
    high_cache = (HighCache){0};
    sprite_view_cache[0].tag = sprite_view_cache[1].tag = 0;
#if GAME_STREAM
    __builtin_memset(&g->sky, 0, offsetof(Game, collision) - offsetof(Game, sky));
    __builtin_memset(&g->held_weapons, 0, sizeof(g->held_weapons));
    __builtin_memset(&g->world_cache, 0, sizeof(g->world_cache));
    g->palette_kind = 0;
#endif
    const GameSlice *a = g->cart.assets;
    if (!world_open(a[GAME_WORLD].data, a[GAME_WORLD].bytes, &g->scene) ||
        !world_bvh_open(a[GAME_HIERARCHY].data, a[GAME_HIERARCHY].bytes, &g->scene, &g->hierarchy, hooks) ||
        !world_textures_open(a[GAME_TEXTURES].data, a[GAME_TEXTURES].bytes, g->scene.triangles, &g->textures, hooks)) return 3;
    if (a[GAME_SKY].data && !game_sky_open(a[GAME_SKY].data, a[GAME_SKY].bytes, g->textures.palette, &g->sky)) return 16;
    if (a[GAME_MENU_RING].data && !game_menu_ring_open(game_asset_access(a[GAME_MENU_RING]), a[GAME_MENU_RING].bytes,
                                                       &g->menu_ring, hooks)) return game_bank_faulted() ? 15 : 17;
    if (nav_collision_open_serviced(a[GAME_COLLISION].data, a[GAME_COLLISION].bytes, &g->collision, bench_timer_poll, &g->timer) != NAV_COLLISION_OK) return 4;
    if (!match_rules_open(a[GAME_RULES].data, a[GAME_RULES].bytes, &g->rules) ||
        !match_profile_open(a[GAME_PROFILE].data, a[GAME_PROFILE].bytes, &g->profile, &g->motion.rates.linear_q16_per_second) ||
        !match_pickups_open(a[GAME_PICKUPS].data, a[GAME_PICKUPS].bytes, g->pickups, MATCH_MAX_PICKUPS,
                            &g->pickup_count)) return 6;
    if (!game_vehicle_rules_open(a[GAME_VEHICLE_RULES].data, a[GAME_VEHICLE_RULES].bytes, g->vehicle_rules) ||
        !game_vehicles_open(a[GAME_VEHICLE_PLACEMENTS].data, a[GAME_VEHICLE_PLACEMENTS].bytes, g->vehicle_rules, false, &g->garage)) return 14;
    /* Source biped dimensions verified for all maps. Turn and settle rates are controller tuning. */
    GameMotion *m = &g->motion;
    m->tree = &g->collision;
    m->radius = 13108;
    m->half_segment = 9831;
    m->eye_to_center = 17695;
    m->step_time_q16 = 65536 / MATCH_HZ;
    m->settle_q16 = 65536 / MATCH_HZ;
    m->rates.angular_turn32_per_second = 536870912;
    m->rates.pitch_limit_turn32 = 954437177;
    m->ladders = (GameLadders){0};
    if (a[GAME_LADDERS].data && !game_ladders_open(a[GAME_LADDERS].data, a[GAME_LADDERS].bytes, &g->motion.ladders)) return 7;
    if (!game_spawns_open(a[GAME_SPAWNS].data, a[GAME_SPAWNS].bytes, &g->motion, g->spawns,
                          GAME_SPAWN_CAPACITY, &g->spawn_count, NULL)) return 7;
    g->spawn_mode = MATCH_SLAYER;
    g->oddball = (MatchOddballMap){0};
    g->koth = (MatchKothMap){0};
    if (a[GAME_OBJECTIVES].data && !match_objectives_open_koth(a[GAME_OBJECTIVES].data, a[GAME_OBJECTIVES].bytes,
                                                               &g->ctf, &g->oddball, &g->koth)) return 7;
    g->ui.oddball_available = g->oddball.count != 0;
    g->ui.koth_available = g->koth.count != 0;
    g->teleporters = (MatchTeleporters){0};
    if (a[GAME_TELEPORTERS].data && !match_teleporters_open(a[GAME_TELEPORTERS].data, a[GAME_TELEPORTERS].bytes, &g->teleporters)) return 7;
    g->ui.ctf_available = a[GAME_OBJECTIVES].data != NULL;
    if (!game_ui_assets_open(&g->ui_assets, a[GAME_UI].data, a[GAME_UI].bytes)) return 8;
    if (a[GAME_MAP_PREVIEW].data && (a[GAME_MAP_PREVIEW].bytes != GAME_UI_PREVIEW_BYTES ||
        a[GAME_MAP_PREVIEW].data[0] != 'M' || a[GAME_MAP_PREVIEW].data[1] != 'P' ||
        a[GAME_MAP_PREVIEW].data[2] != 'V' || a[GAME_MAP_PREVIEW].data[3] != '1')) return 8;
    if (!game_audio_open(audio_bank, a[GAME_AUDIO].data, a[GAME_AUDIO].bytes)) return 11;
    uint16_t world_pal = (uint16_t)g->textures.palette;
    uint16_t palette_words[255];
    for (unsigned i = 0; i < world_pal; ++i)
        palette_words[i] = world_texture_palette(&g->textures, i);
    for (unsigned i = 0; i < g->sky.color_count; ++i)
        palette_words[world_pal + i] = (uint16_t)(g->sky.colors[i * 2] * 256u + g->sky.colors[i * 2 + 1]);
    unsigned pal_total = world_pal + g->sky.color_count;
    uint16_t sprite_pal = (uint16_t)pal_total;
    if (pal_total <= FX_PAL_PURPLE_DARK) {
        for (unsigned i = pal_total; i < FX_PAL_PURPLE_DARK; ++i) palette_words[i] = palette_words[1];
        palette_words[FX_PAL_PURPLE_DARK] = 0x3889u;
        palette_words[FX_PAL_PURPLE_MID] = 0x5510u;
        palette_words[FX_PAL_PURPLE_LIGHT] = 0x6e36u;
        palette_words[FX_PAL_RED] = 0x001fu;
        palette_words[FX_PAL_ORANGE] = 0x01ffu;
        palette_words[FX_PAL_GOLD] = 0x037fu;
        palette_words[FX_PAL_GREEN] = 0x03e4u;
        palette_words[GAME_UI_HUD_INK] = 0x7e6eu; /* HUD cyan */
        palette_words[GAME_UI_HUD_DIM] = 0x4167u; /* HUD blue */
        sprite_pal = 255u;
    }
    if (!game_sprites_open(game_asset_access(a[GAME_SPRITES]), a[GAME_SPRITES].bytes, &g->sprites) ||
        !game_sprite_dimensions_open(a[GAME_SPRITE_DIMENSIONS].data, a[GAME_SPRITE_DIMENSIONS].bytes, &g->sprites, &g->sprite_dimensions) ||
        !game_sprite_remap(&g->sprites, palette_words, sprite_pal, g->sprite_remap) ||
        !first_person_open(game_asset_access(a[GAME_FIRST_PERSON]), a[GAME_FIRST_PERSON].bytes, &g->first_person, &g->needler_ammo) ||
        !game_pose_schedule_open(a[GAME_POSE_SCHEDULE].data, a[GAME_POSE_SCHEDULE].bytes, &g->first_person, &g->pose_schedule) ||
        !game_sprite_remap(&g->first_person, palette_words, sprite_pal, g->first_person_remap))
        return game_bank_faulted() ? 15 : 12;
    if (g->needler_ammo.emissive_index) g->first_person_remap[g->needler_ammo.emissive_index] = 0;
    if (!game_sprites_open(game_asset_access(a[GAME_ACTOR_SPRITES]), a[GAME_ACTOR_SPRITES].bytes, &g->actor_sprites) ||
        !game_sprite_dimensions_open(a[GAME_ACTOR_DIMENSIONS].data, a[GAME_ACTOR_DIMENSIONS].bytes, &g->actor_sprites,
                                     &g->actor_dimensions) ||
        !game_actor_schedule_open(a[GAME_ACTOR_SCHEDULE].data, a[GAME_ACTOR_SCHEDULE].bytes, &g->actor_sprites,
                                  &g->actor_schedule) ||
        !game_actor_remaps(&g->actor_sprites, &g->actor_schedule, palette_words,
                           sprite_pal, g->actor_remap)) return 12;
    if (a[GAME_HELD_WEAPONS].data &&
        (!game_held_weapons_open(a[GAME_HELD_WEAPONS].data, a[GAME_HELD_WEAPONS].bytes, palette_words,
                                 sprite_pal, &g->held_weapons) ||
         g->held_weapons.poses != g->actor_schedule.count)) return 21;
    static const uint16_t fx_rgb[11] = {
        0x7fff, 0x000c, 0x0842,
        0x001f, 0x037f, 0x03e0, 0x02be, 0x277f, 0x001c, 0x01ff, 0x13e4
    };
    uint8_t idx[11];
    unsigned fx_n = pal_total <= FX_PAL_RED ? 3u : 11u;
    for (unsigned i = 0; i < fx_n; ++i)
        idx[i] = game_sprite_palette_index(fx_rgb[i], palette_words, pal_total);
    g->shield_ink[0] = GAME_UI_HUD_DIM;
    g->shield_ink[1] = g->camo_edge_ink = g->orb_cyan = GAME_UI_HUD_INK;
    g->shield_ink[2] = g->overshield_ink[2] = idx[0];
    g->blood_dark = idx[1];
    g->scorch_dark = idx[2];
    if (pal_total <= FX_PAL_RED) {
        g->hud_low_color = g->blood_bright = FX_PAL_RED;
        g->hud_warning_color = g->overshield_ink[0] = g->overshield_ink[1] = FX_PAL_GOLD;
        g->hud_overcharge_color = g->orb_green = FX_PAL_GREEN;
        g->ember_orange = FX_PAL_ORANGE;
    } else {
        g->hud_low_color = idx[3];
        g->hud_warning_color = idx[4];
        g->hud_overcharge_color = idx[5];
        g->overshield_ink[0] = idx[6];
        g->overshield_ink[1] = idx[7];
        g->blood_bright = idx[8];
        g->ember_orange = idx[9];
        g->orb_green = idx[10];
    }
    g->orb_pink = g->needler_ammo.emissive_index ? 0 : game_sprite_palette_index(0x723f, palette_words, pal_total);
    g->ally_color = g->hud_overcharge_color;
    g->enemy_color = g->hud_low_color;
    if (g->needler_ammo.emissive_index) palette_words[0] = NEEDLER_PINK_RGB555;
    if (a[GAME_GRENADE_FX].data && !grenade_fx_open(a[GAME_GRENADE_FX].data, a[GAME_GRENADE_FX].bytes, palette_words,
                                                    pal_total, &g->grenade_fx)) return 18;
    if (a[GAME_MUZZLE_FX].data && !muzzle_fx_open(game_asset_access(a[GAME_MUZZLE_FX]), a[GAME_MUZZLE_FX].bytes, palette_words,
                                                  pal_total, &g->muzzle_fx))
        return game_bank_faulted() ? 15 : 19;
    if (a[GAME_TITLE_BADGE].data && !title_badge_open(a[GAME_TITLE_BADGE].data, a[GAME_TITLE_BADGE].bytes, &g->title_badge)) return 20;
    return 0;
}

#if GAME_STREAM
__attribute__((noinline))
static const uint8_t *stream_preview(unsigned map)
{
    const uint8_t *window = game_bank_window(GAME_STREAM_PREVIEW_PAGE);
    GameUiPreviewCatalog catalog = {window ? window + GAME_UI_PREVIEW_CATALOG_HEADER : NULL};
    return game_ui_preview_catalog_at(&catalog, map);
}

__attribute__((noinline))
static void switch_map(Game *g, const RasterHooks *hooks, const GameUiCanvas *canvas)
{
    unsigned map = g->map_request - 1u;
    uint32_t seed_clock = g->tick_time;
    g->running = 0;
    GameUi loading = g->ui;
    loading.screen = GAME_UI_LOADING;
    const uint8_t *preview = stream_preview(map);
    line_table();
    game_ui_draw_map(&loading, &g->ui_assets, canvas, preview);
    present(g, preview ? 3 : 1, preview);
    comm[7] = (uint16_t)(0x7000u | (unsigned)loading.screen << 8 | (++g->frames & 31u));
    if (!game_audio_service_hold_map()) fail(g, 22);

    GameCartridge cartridge;
    GameAudioBank audio;
    unsigned result = game_map_transport_open(&map_index, map, cartridge_rom,
                                               &g->timer, g->ticks_per_second, &cartridge);
    if (result) fail(g, result);
    result = bind_map(g, cartridge, hooks, &audio);
    if (result) fail(g, result);
    if (!game_audio_service_bind_map(&audio)) fail(g, 22);

    g->music_enabled = 0;
    bench_timer_begin_epoch(&g->timer);
    g->sampled = g->tick_time = g->tick_credit = 0;
    for (unsigned port = 0; port < 2; ++port) {
        g->pads[port].pressed = 0;
        g->pads[port].released = 0;
    }
    g->map_request = 0;
    bool started = start_match(g, seed_clock);
    if (!started) game_ui_match_failed(&g->ui);
    menu_music(g, game_ui_uses_menu_music(g->ui.screen));
    if (started) announce_match(&g->match.config);
    g->running = 1;
}
#endif

void benchmark_main(void)
{
    Game *g = &game;
    RasterHooks hooks = {progress, g};
    uint32_t calibration;
    unsigned ntsc = !!(video[0] & 0x8000);
    video[0] = 1;
    g->bank = (uint8_t)(video[5] & 1);
#if GAME_STREAM
    /* The host keeps RV asserted if an earlier DMA cannot be quiesced. */
    if (comm[6] == 0xa004u) fail(g, GAME_MAP_IO_ERROR);
#endif
    comm[7] = 0x1357;
    if (!bench_timer_start(&g->timer)) fail(g, 1);
    GameCartridge cartridge;
    GameAudioBank audio_bank;
#if !GAME_STREAM
    if (!game_cartridge_open(cartridge_rom, GAME_ROM_BYTES, &cartridge)) fail(g, 2);
    unsigned result = bind_map(g, cartridge, &hooks, &audio_bank);
    if (result) fail(g, result);
#endif
    if (!bench_timer_calibrate(&g->timer, ntsc, &calibration)) fail(g, 5);
    g->ticks_per_second = (calibration * (ntsc ? 60u : 50u) + 16) / 32;
    g->pad_sample_interval = g->ticks_per_second / 120u;
#if GAME_STREAM
    /* A reset may interrupt an in-place overlay write. Rebuild the first map
       from the sidecar before executing a cartridge parser or binding assets. */
    if (!game_map_transport_index(&map_index, &g->timer, g->ticks_per_second)) fail(g, GAME_MAP_IO_ERROR);
    unsigned loaded = game_map_transport_open(&map_index, 0, cartridge_rom, &g->timer, g->ticks_per_second, &cartridge);
    if (loaded) fail(g, loaded);
    if (!game_map_transport_previews(map_index.preview_crc32, &g->timer, g->ticks_per_second)) fail(g, GAME_MAP_IO_ERROR);
    uint32_t available_maps = (1u << GAME_MAP_COUNT) - 1;
    unsigned result = bind_map(g, cartridge, &hooks, &audio_bank);
    if (result) fail(g, result);
#else
    uint32_t available_maps = 1u << cartridge.map_id;
#endif
    if (!game_ui_init(&g->ui, available_maps, cartridge.map_id)) fail(g, 8);
    g->ui.ctf_available = cartridge.assets[GAME_OBJECTIVES].data != NULL;
    g->ui.oddball_available = g->oddball.count != 0;
    g->ui.koth_available = g->koth.count != 0;
    game_audio_service_prepare(&audio_bank, ntsc);
    uint32_t audio_wait = g->timer.ticks;
    while (!game_audio_service_ready()) {
        bench_timer_poll(&g->timer);
        if (g->timer.ticks - audio_wait > g->ticks_per_second) fail(g, 13);
    }
    bench_timer_begin_epoch(&g->timer);
    menu_music(g, true);
    g->running = 1;
    color.before = color.after = depth.before = depth.after = canary;
    GameUiCanvas canvas = {pixels, SCREEN_WIDTH, SCREEN_HEIGHT, SCREEN_WIDTH, progress, g};
    for (;;) {
#if GAME_STREAM
        if (g->map_request) switch_map(g, &hooks, &canvas);
#endif
        GameUi ui_snapshot = g->ui;
        g->frame_cached = 0;
        g->effect_visible = 0;
        g->muzzle_visible = 0;
        g->frame_steps = 0;
        line_table();
        if (ui_snapshot.screen == GAME_UI_PLAY) {
            if (!draw_world(g, &ui_snapshot, &canvas)) fail(g, game_bank_faulted() ? 15 : 10);
            if (game_bank_faulted()) fail(g, 15);
            present(g, 2, NULL);
        } else {
            GameSlice menu_ring = g->cart.assets[GAME_MENU_RING];
            const uint8_t *preview = ui_snapshot.screen == GAME_UI_MAP_SELECT &&
                ui_snapshot.setup.map == g->cart.map_id ? g->cart.assets[GAME_MAP_PREVIEW].data : NULL;
#if GAME_STREAM
            if (ui_snapshot.screen == GAME_UI_MAP_SELECT && g->ui.available_maps == (1u << GAME_MAP_COUNT) - 1)
                preview = stream_preview(ui_snapshot.setup.map);
#endif
            if (g->menu_ring.frames && (ui_snapshot.screen == GAME_UI_TITLE || ui_snapshot.screen == GAME_UI_MAIN_MENU)) {
                if (!game_menu_ring_draw(&g->menu_ring, game_asset_access(menu_ring), g->menu_tick,
                                        (volatile uint32_t *)pixels, &hooks)) fail(g, game_bank_faulted() ? 15 : 17);
                game_ui_draw_over_backdrop(&ui_snapshot, &g->ui_assets, &canvas);
            } else if (preview) game_ui_draw_map(&ui_snapshot, &g->ui_assets, &canvas, preview);
            else game_ui_draw(&ui_snapshot, &g->ui_assets, &canvas);
            if (ui_snapshot.screen == GAME_UI_TITLE)
                title_badge_draw(&g->title_badge, g->title_badge_tick, &canvas);
            present(g, preview ? 3 : 1, preview);
        }
        if (g->error) fail(g, g->error);
        comm[7] = (uint16_t)(0x7000u | (unsigned)ui_snapshot.screen << 8 |
                             (unsigned)g->frame_cached << 7 | (unsigned)g->effect_visible << 6 |
                             (unsigned)g->muzzle_visible << 5 | (++g->frames & 31u));
    }
}
