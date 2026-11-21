#include "bvh.h"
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

enum { SCREEN_WIDTH = 320, SCREEN_HEIGHT = 224, INTERNAL_PIXELS = 160 * 112,
       LOW_DETAIL_PIXELS = 80 * 56 };
static volatile uint16_t *const video = (volatile uint16_t *)0x20004100u;
static volatile uint16_t *const palette = (volatile uint16_t *)0x20004200u;
static volatile uint16_t *const framebuffer = (volatile uint16_t *)0x24000000u;
static volatile uint8_t *const pixels = (volatile uint8_t *)0x24000200u;
static volatile uint16_t *const comm = (volatile uint16_t *)0x20004020u;

typedef struct {
    GameCartridge cart;
#if GAME_STREAM
    uint8_t map_request;
#endif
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
    MatchTeleporters teleporters;
    MatchPickup pickups[MATCH_MAX_PICKUPS];
    uint16_t spawn_count;
    uint16_t pickup_count;
    GameUi ui;
    GameUiAssets ui_assets;
    GameSpriteBank sprites;
    GameSpriteBank first_person;
    NeedlerAmmo needler_ammo;
    NeedlerView needler_views[GAME_UI_PORTS];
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
    uint8_t actor_color[MATCH_ACTORS], hud_low_color, hud_warning_color, hud_overcharge_color;
    GameControls controls;
    uint32_t shown_shot[GAME_UI_PORTS], shown_pose[GAME_UI_PORTS];
    uint32_t shown_actor_action[MATCH_ACTORS];
    MatchState match;
    MatchRules rules;
    MatchConfig profile;
    GameVehicleRule vehicle_rules[GAME_VEHICLE_TYPES];
    GameVehicles garage;
    BenchTimer timer;
    PadReader reader;
    PadPort pads[2];
    uint32_t ticks_per_second, sampled, tick_time, tick_credit, audio_sequence, frames;
    uint8_t running, error, bank, palette_kind, music_enabled, frame_cached, effect_visible, muzzle_visible;
} Game;

static Game game;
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
static const uint8_t *const cartridge_rom = (const uint8_t *)0x22000000u;
#if GAME_STREAM
static GameMapIndex map_index;
#endif

static bool start_match(Game *g)
{
    MatchConfig config = g->profile;
    unsigned bots = g->ui.setup.bots;
    unsigned teams[2] = {0};
    if (g->ui.setup.map != g->cart.map_id) return false;
    config.mode = g->ui.setup.ctf ? MATCH_CTF :
                  g->ui.setup.oddball ? MATCH_ODDBALL : MATCH_SLAYER;
    config.weapon_test = g->ui.setup.weapon_test;
    config.team_play = g->ui.setup.team_slayer;
    if ((config.mode == MATCH_CTF && !g->ui.ctf_available) ||
        (config.mode == MATCH_ODDBALL && !g->ui.oddball_available)) return false;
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
    config.score_limit = g->ui.setup.score_limit * (config.mode == MATCH_ODDBALL ? 60 : 1);
    config.time_limit_ticks = (uint32_t)g->ui.setup.minutes * 60 * MATCH_HZ;
    config.seed = g->tick_time ^ (g->cart.map_id + 1);
    GameSlice vehicles = g->cart.assets[GAME_VEHICLE_PLACEMENTS];
    if (!game_vehicles_open_mode(vehicles.data, vehicles.bytes, g->vehicle_rules, config.mode, false, &g->garage))
        return false;
    MatchWorld world = {.spawns = g->spawns, .spawn_count = g->spawn_count,
                        .move = game_motion_move, .blocked = game_motion_blocked,
                        .context = &g->motion, .pickups = g->pickups, .pickup_count = g->pickup_count,
                        .route_clear = game_motion_route_clear, .projectile_contact = game_motion_projectile_contact,
                        .tracers = g->grenade_fx.tracer_rules,
                        .pickup_modes = match_pickup_modes(g->cart.assets[GAME_PICKUPS].data),
                        .vehicle_step = game_vehicle_tick, .vehicle_context = &g->garage,
                        .ctf = &g->ctf, .oddball = &g->oddball, .spawn_teams = g->spawn_teams,
                        .teleporters = g->teleporters.count ? &g->teleporters : NULL,
                        .teleport_clear = game_motion_teleport_clear};
    if (!match_start(&g->match, &g->rules, &world, &config)) return false;
    if (match_is_team(&config))
        for (unsigned i = 0; i < MATCH_ACTORS; ++i) g->actor_color[i] = config.teams[i] ? 3 : 2;
    g->controls = (GameControls){0};
    g->audio_sequence = g->match.sequence;
    for (unsigned i = 0; i < MATCH_ACTORS; ++i) g->shown_actor_action[i] = 0;
    for (unsigned port = 0; port < GAME_UI_PORTS; ++port)
        g->shown_shot[port] = g->shown_pose[port] = 0;
    game_audio_service_submit((GameAudioCommand){GAME_AUDIO_CLEAR_EFFECTS, 0, 0});
    return true;
}

static void play_sound(unsigned clip)
{
    if (clip != GAME_UI_SILENT)
        game_audio_service_submit((GameAudioCommand){GAME_AUDIO_PLAY, (uint8_t)clip, 128});
}

static void announce(unsigned clip)
{
    game_audio_service_submit((GameAudioCommand){GAME_AUDIO_ANNOUNCE, (uint8_t)clip, 0});
}

static void announce_match(const MatchConfig *config)
{
    unsigned clip = GAME_AUDIO_SLAYER;
    if (config->mode == MATCH_CTF) clip = GAME_AUDIO_CTF;
    else if (config->mode == MATCH_ODDBALL) clip = GAME_AUDIO_ODDBALL;
    else if (config->team_play) clip = GAME_AUDIO_TEAM_SLAYER;
    announce(clip);
}

static void menu_music(Game *g, bool enabled)
{
    if (g->music_enabled == enabled) return;
    if (game_audio_service_submit((GameAudioCommand){GAME_AUDIO_MUSIC, 0, enabled}))
        g->music_enabled = enabled;
}

static void play_match_events(Game *g)
{
    const MatchState *match = &g->match;
    unsigned respawn_sounds = 0;
    unsigned first = (match->event_head + MATCH_EVENTS - match->event_count) % MATCH_EVENTS;
    for (unsigned i = 0; i < match->event_count; ++i) {
        const MatchEvent *event = &match->events[(first + i) % MATCH_EVENTS];
        if (event->sequence <= g->audio_sequence) continue;
        if (event->kind == MATCH_EVENT_FIRE)
            play_sound(GAME_AUDIO_FIRE_BASE + event->weapon);
        if (event->kind == MATCH_EVENT_MOUNT_FIRE)
            play_sound(GAME_AUDIO_MOUNT_FIRE_BASE + event->weapon);
        if (event->kind == MATCH_EVENT_CHARGED_FIRE)
            play_sound(GAME_AUDIO_PLASMA_CHARGED);
        if (event->kind == MATCH_EVENT_THROW)
            play_sound(GAME_AUDIO_GRENADE_THROW);
        if (event->kind == MATCH_EVENT_GRENADE_BLAST)
            play_sound(GAME_AUDIO_GRENADE_BLAST_BASE + event->weapon);
        if (event->kind == MATCH_EVENT_IMPACT && event->target == MATCH_NONE) {
            if (event->weapon == MATCH_WEAPON_ROCKET) play_sound(GAME_AUDIO_GRENADE_BLAST_BASE);
            if (event->weapon == MATCH_WEAPON_FUEL_ROD) play_sound(GAME_AUDIO_FUEL_ROD_IMPACT);
            if (event->weapon == MATCH_MOUNTED_PROJECTILE_BASE + MATCH_MOUNTED_BANSHEE_ID)
                play_sound(GAME_AUDIO_BANSHEE_IMPACT);
        }
        if (event->kind == MATCH_EVENT_OVERHEAT &&
            (event->weapon == MATCH_WEAPON_PLASMA_RIFLE || event->weapon == MATCH_WEAPON_FLAMETHROWER))
            play_sound(GAME_AUDIO_WEAPON_OVERHEAT);
        if (event->kind == MATCH_EVENT_RELOAD)
            play_sound((event->target ? GAME_AUDIO_EMPTY_RELOAD_BASE : GAME_AUDIO_RELOAD_BASE) + event->weapon);
        if (event->kind == MATCH_EVENT_MELEE)
            play_sound(GAME_AUDIO_MELEE_BASE + event->weapon);
        if (event->kind == MATCH_EVENT_DEATH)
            play_sound(GAME_AUDIO_DEATH_QUIET + event->weapon);
        if (event->kind == MATCH_EVENT_RESPAWN_COUNTDOWN)
            respawn_sounds |= 1;
        if (event->kind == MATCH_EVENT_RESPAWN && match->actors[event->actor].role == MATCH_HUMAN)
            respawn_sounds |= 2;
        if (event->kind == MATCH_EVENT_TELEPORT && match->actors[event->actor].role == MATCH_HUMAN)
            play_sound(GAME_AUDIO_TELEPORT);
        if (event->kind == MATCH_EVENT_MULTIKILL || event->kind == MATCH_EVENT_KILL_SPREE ||
            event->kind == MATCH_EVENT_FINISH) {
            unsigned clip = GAME_AUDIO_GAME_OVER;
            if (event->kind == MATCH_EVENT_MULTIKILL) clip = GAME_AUDIO_DOUBLE_KILL + event->weapon - 2;
            if (event->kind == MATCH_EVENT_KILL_SPREE)
                clip = event->weapon ? GAME_AUDIO_RUNNING_RIOT : GAME_AUDIO_KILLING_SPREE;
            announce(clip);
        }
        if (event->kind >= MATCH_EVENT_FLAG_TAKEN && event->kind <= MATCH_EVENT_FLAG_CAPTURED)
            announce((event->weapon ? GAME_AUDIO_BLUE_FLAG_BASE : GAME_AUDIO_RED_FLAG_BASE) +
                     event->kind - MATCH_EVENT_FLAG_TAKEN);
        g->audio_sequence = event->sequence;
    }
    if (respawn_sounds & 1) play_sound(GAME_AUDIO_RESPAWN_COUNTDOWN);
    if (respawn_sounds & 2) play_sound(GAME_AUDIO_PLAYER_RESPAWN);
}

static void update_match(Game *g)
{
#if GAME_STREAM
    if (g->map_request) return;
#endif
    if (g->ui.screen != GAME_UI_PLAY) {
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
            started = start_match(g);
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
    match_step(&g->match, commands);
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

static void progress(void *context)
{
    Game *g = context;
    bench_timer_poll(&g->timer);
    if (!g->running) return;
    if (g->timer.max_delta >= 192) { g->error = 9; return; }
    uint32_t now = g->timer.ticks;
    if (now == g->tick_time) return;
    if (now - g->sampled >= g->ticks_per_second / 500) {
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
    while (g->tick_credit >= g->ticks_per_second) {
        g->tick_credit -= g->ticks_per_second;
        update_match(g);
        for (unsigned i = 0; i < 2; ++i) g->pads[i].pressed = g->pads[i].released = 0;
    }
    bench_timer_poll(&g->timer);
}

static void line_table(void)
{
    for (unsigned y = 0; y < SCREEN_HEIGHT; ++y)
        framebuffer[y] = (uint16_t)(256 + y * SCREEN_WIDTH / 2);
}

static void present(Game *g, unsigned kind, const uint8_t *preview)
{
    while (video[5] & 0x8000) progress(g);
    while (!(video[5] & 0x8000)) progress(g);
    if (g->palette_kind != kind || preview) {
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
            game_ui_hud_palette(&g->ui_assets, palette);
        }
        g->palette_kind = (uint8_t)kind;
    }
    g->bank ^= 1;
    video[5] = g->bank;
    while ((video[5] & 1) != g->bank) progress(g);
}

static void fail(Game *g, unsigned code)
{
    g->running = 0;
    menu_music(g, false);
    game_audio_service_submit((GameAudioCommand){GAME_AUDIO_CLEAR_EFFECTS, 0, 0});
    comm[7] = (uint16_t)(0xf000u | code);
    palette[253] = 0x7fff;
    palette[254] = 0x001f;
    line_table();
    for (unsigned i = 0; i < SCREEN_WIDTH * SCREEN_HEIGHT; ++i) pixels[i] = 254;
    for (unsigned bit = 0; bit < 12; ++bit) {
        if (!(code & (1u << bit))) continue;
        for (unsigned y = 8; y < 16; ++y)
            for (unsigned x = 0; x < 8; ++x) pixels[y * SCREEN_WIDTH + 8 + bit * 12 + x] = 253;
    }
    g->palette_kind = 0;
    present(g, 0, NULL);
    for (;;) bench_timer_poll(&g->timer);
}

static uint16_t percent(uint16_t value, uint16_t maximum)
{
    if (!maximum) return 0;
    if (value >= maximum) return 100;
    return (uint16_t)((uint32_t)value * 100 / maximum);
}

typedef struct {
    ViewCamera pose;
    uint32_t age;
    uint8_t visible, stance, weapon;
} ActorFrame;

typedef struct {
    int32_t position[3];
    uint32_t yaw;
    uint8_t kind, visible, turret_heading;
} VehicleFrame;

typedef struct {
    int32_t position[3];
    uint8_t kind, armed;
} GrenadeFrame;

typedef struct {
    GrenadeFrame grenades[MATCH_PROJECTILES];
    MatchGrenadeBlast blasts[MATCH_GRENADE_BLASTS];
    MatchMountedFx mounted_fx[MATCH_MOUNTED_FX];
    MatchTracer tracers[MATCH_TRACERS];
    uint32_t tick;
    unsigned count;
} GrenadeScene;

static unsigned octant(int64_t x, int64_t y)
{
    uint64_t ax = x < 0 ? (uint64_t)-x : (uint64_t)x;
    uint64_t ay = y < 0 ? (uint64_t)-y : (uint64_t)y;
    if (ay <= (ax >> 1)) return x < 0 ? 4u : 0u;
    if (ax <= (ay >> 1)) return y < 0 ? 6u : 2u;
    if (x < 0) return y < 0 ? 5u : 3u;
    return y < 0 ? 7u : 1u;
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

static void draw_prop(Game *g, const ViewPrepared *view, const int32_t position[3],
                      const GameSpriteBank *bank, const GameSpriteDimensions *dimensions, const uint8_t *remap,
                      unsigned kind, unsigned id, unsigned angle, WorldPixels target)
{
    unsigned width = view->viewport.width, height = view->viewport.height;
    ViewVertex origin = {.x = position[0], .y = position[1], .z = position[2]};
    ViewVertex center;
    GameSprite sprite;
    GameSpriteSize size;
    ViewProjectedVertex projected;
    if (view_transform(view, &origin, &center) != VIEW_OK || center.z < view->frustum.near_z ||
        !game_sprite_size(dimensions, kind, id, angle, &size) ||
        !game_sprite_find(bank, kind, id, angle, &sprite)) return;
    center.x += size.center_right_q16;
    center.y += size.center_up_q16;
    if (view_project_vertex(view, &center, center.z, &projected) != VIEW_OK) return;
    /* Projected screen coordinates have four fractional pixel bits. */
    unsigned w = (unsigned)(((uint64_t)view->focal_x_q16 * (uint32_t)size.width_q16 /
                             (uint32_t)center.z) >> 20);
    unsigned h = (unsigned)(((uint64_t)view->focal_y_q16 * (uint32_t)size.height_q16 /
                             (uint32_t)center.z) >> 20);
    if (!w || !h || w > 4 * width || h > 4 * height) return;
    game_sprite_blit(&sprite, remap, target.color, target.depth, width, height,
                     projected.raster.x / 16 - (int)(w / 2), projected.raster.y / 16 - (int)(h / 2),
                     w, h, projected.raster.depth);
    progress(g);
}

static void draw_source_prop(Game *g, const ViewPrepared *view, const int32_t position[3],
                             unsigned kind, unsigned id, unsigned angle, WorldPixels target)
{
    draw_prop(g, view, position, &g->sprites, &g->sprite_dimensions, g->sprite_remap, kind, id, angle, target);
}

typedef struct {
    unsigned pose, shot_age, shot_variant;
} WeaponFrame;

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

static void draw_sprites(Game *g, const ViewCamera *camera, const ActorFrame actors[MATCH_ACTORS],
                         const VehicleFrame *vehicles, unsigned occupied_vehicle,
                         const uint8_t *available, const GrenadeScene *grenades, const MatchFlag *flags, const MatchFlag *ball,
                         unsigned port, WorldPixels target, unsigned width, unsigned height, int32_t tan_x,
                         unsigned scale, GameUiWaypoint *waypoint)
{
    ViewPrepared prepared;
    ViewViewport viewport = {0, 0, (uint16_t)width, (uint16_t)height};
    ViewFrustum frustum = {g->scene.near_z, g->scene.far_z, tan_x, (int32_t)((uint32_t)tan_x * height / width)};
    uint8_t *colors = target.color;
    if (view_prepare(camera, &frustum, &viewport, &prepared) != VIEW_OK ||
        !game_asset_access(g->cart.assets[GAME_ACTOR_SPRITES])) return;
    if (flags) {
        unsigned team = g->match.config.teams[port];
        if (flags[team ^ 1u].carrier == port)
            *waypoint = goal_waypoint(&prepared, target, scale, GAME_UI_GOAL_HOME, g->ctf.home[team]);
        else
            *waypoint = goal_waypoint(&prepared, target, scale, GAME_UI_GOAL_FLAG, flags[team ^ 1u].position);
    } else if (ball && ball->carrier != port) {
        *waypoint = goal_waypoint(&prepared, target, scale, GAME_UI_GOAL_BALL, ball->position);
    }
    for (unsigned i = 0; i < MATCH_ACTORS; ++i) {
        if (i == port || !actors[i].visible) continue;
        const ViewCamera *actor = &actors[i].pose;
        int32_t feet[3] = {actor->position[0], actor->position[1], actor->position[2] -
                          (int32_t)(g->motion.eye_to_center + g->motion.radius + g->motion.half_segment)};
        unsigned stance = actors[i].stance;
        unsigned angle = game_actor_frame(&g->actor_schedule, (uint8_t)stance,
                                           (uint8_t)sprite_angle(camera, actor), actors[i].age);
        draw_prop(g, &prepared, feet, &g->actor_sprites, &g->actor_dimensions, g->actor_remap[g->actor_color[i]],
                  GAME_SPRITE_PLAYER, stance, angle, target);
        int32_t hand[3];
        if (actors[i].weapon < MATCH_WEAPONS &&
            game_held_weapon_anchor(&g->held_weapons, actor, feet, stance, angle / 8, hand))
            draw_prop(g, &prepared, hand, &g->held_weapons.sprites, &g->held_weapons.dimensions, g->held_weapons.remap,
                      GAME_SPRITE_WEAPON, actors[i].weapon, angle & 7u, target);
    }
    if (!game_asset_access(g->cart.assets[GAME_SPRITES])) return;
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
        draw_source_prop(g, &prepared, position, GAME_SPRITE_PICKUP, MATCH_BALL_SPRITE, 0, target);
    }
    if (flags)
        for (unsigned team = 0; team < 2; ++team)
            if (flags[team].carrier != port)
                draw_source_prop(g, &prepared, flags[team].position, GAME_SPRITE_PICKUP,
                                 MATCH_PICKUP_KINDS + team, 0, target);
    for (unsigned i = 0; i < g->pickup_count; ++i) {
        if (!(available[i / 8] & (1u << (i % 8)))) continue;
        const MatchPickup *item = &g->pickups[i];
        draw_source_prop(g, &prepared, item->position, GAME_SPRITE_PICKUP, item->weapon, 0, target);
    }
    for (unsigned i = 0; i < g->garage.count; ++i) {
        const VehicleFrame *vehicle = &vehicles[i];
        if (!vehicle->visible || i == occupied_vehicle) continue;
        int64_t dx = (int64_t)camera->position[0] - vehicle->position[0];
        int64_t dy = (int64_t)camera->position[1] - vehicle->position[1];
        unsigned angle = (octant(-dy, dx) - ((vehicle->yaw + 0x10000000u) >> 29)) & 7u;
        if (vehicle->kind == GAME_VEHICLE_BANSHEE) {
            int64_t elevation = (int64_t)camera->position[2] - vehicle->position[2];
            uint64_t horizontal = (uint64_t)(dx < 0 ? -dx : dx) + (uint64_t)(dy < 0 ? -dy : dy);
            if ((uint64_t)(elevation < 0 ? -elevation : elevation) * 8u > horizontal)
                angle += elevation < 0 ? 8u : 16u;
        }
        angle += vehicle->turret_heading * 8u;
        draw_source_prop(g, &prepared, vehicle->position, GAME_SPRITE_VEHICLE, vehicle->kind, angle, target);
    }
    const uint16_t *depth_view = target.depth;
    RasterHooks hooks = {progress, g};
    for (unsigned i = 0; i < grenades->count; ++i) {
        const GrenadeFrame *grenade = &grenades->grenades[i];
        draw_source_prop(g, &prepared, grenade->position, GAME_SPRITE_PICKUP,
                         MATCH_PICKUP_FRAG + grenade->kind - 1u, 0, target);
        if (grenade->armed)
            g->effect_visible |= grenade_fx_draw(&g->grenade_fx, FX_PLASMA_ARMING, 0, grenade->position,
                                                  &prepared, colors, depth_view, &hooks);
        progress(g);
    }
    for (unsigned i = 0; i < MATCH_GRENADE_BLASTS; ++i) {
        const MatchGrenadeBlast *blast = &grenades->blasts[i];
        if (!blast->grenade) continue;
        unsigned age = grenades->tick - blast->tick;
        unsigned layer = blast->grenade == 1 ? FX_FRAG_FLASH : FX_PLASMA_BLAST;
        if (blast->grenade == 1)
            g->effect_visible |= grenade_fx_draw(&g->grenade_fx, FX_FRAG_SMOKE, age, blast->position,
                                                  &prepared, colors, depth_view, &hooks);
        g->effect_visible |= grenade_fx_draw(&g->grenade_fx, layer, age, blast->position, &prepared, colors, depth_view, &hooks);
        progress(g);
    }
    for (unsigned i = 0; i < MATCH_TRACERS; ++i)
        g->effect_visible |= game_tracer_draw(&g->grenade_fx, &grenades->tracers[i], grenades->tick,
                                              &prepared, colors, depth_view);
    for (unsigned i = 0; i < MATCH_MOUNTED_FX; ++i) {
        const MatchMountedFx *fx = &grenades->mounted_fx[i];
        if (fx->layer) g->effect_visible |= mounted_fx_draw(&g->grenade_fx, fx->layer - 1u,
            grenades->tick - fx->tick, fx->position, &prepared, colors, depth_view, &hooks, fx->actor == port);
    }
}

static void draw_weapon(Game *g, unsigned port, unsigned occupied_vehicle, const GameUiHud *hud,
                        const WeaponFrame *weapon_frame, volatile uint8_t *colors,
                        unsigned stride, unsigned width, unsigned height)
{
    RasterHooks hooks = {progress, g};
    GameSprite weapon;
    if (hud->dead || occupied_vehicle != MATCH_NONE || !game_asset_access(g->cart.assets[GAME_FIRST_PERSON]) ||
        !game_sprite_find(&g->first_person, GAME_SPRITE_WEAPON, hud->weapon,
                                      (uint8_t)weapon_frame->pose, &weapon)) return;
    if (hud->weapon == MATCH_WEAPON_NEEDLER)
        needler_ammo_sprite(&g->needler_ammo, &g->needler_views[port], weapon_frame->pose, hud->magazine, &weapon);
    unsigned weapon_width = height * weapon.width / weapon.height;
    if (weapon_width > width) weapon_width = width;
    unsigned weapon_left = (width - weapon_width) / 2;

    if (stride == SCREEN_WIDTH)
        game_sprite_blit_overlay(&weapon, g->first_person_remap, colors + weapon_left, stride,
                                 weapon_width, height, &hooks);
    else game_sprite_blit(&weapon, g->first_person_remap, colors, 0, stride, height,
                          (int)weapon_left, 0, weapon_width, height, 0);
    if (weapon_frame->shot_age < MUZZLE_FX_TICKS && game_asset_access(g->cart.assets[GAME_MUZZLE_FX]))
        g->muzzle_visible |= muzzle_fx_draw(&g->muzzle_fx, hud->weapon, weapon_frame->pose,
                                             weapon_frame->shot_variant, weapon_frame->shot_age,
                                             colors + weapon_left, weapon_width, height, stride, &hooks);
    progress(g);
}

static void hud_motion(const Game *g, const ViewCamera *camera, unsigned port, GameUiHud *hud)
{
    int32_t range = g->ui_assets.tracker_range_q8;
    if (!range) return;
    uint32_t seen_vehicles[2] = {0};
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
        hud->contacts[hud->contact_count++] = (GameUiContact){
            (int8_t)(side * 14 / range), (int8_t)(behind * 14 / range), actor->tracker_motion};
    }
}

static bool draw_world(Game *g, const GameUi *ui, const GameUiCanvas *canvas)
{
    unsigned views = ui->setup.humans == 3 ? 2 : 1;
    bool high = ui->setup.detail == GAME_UI_DETAIL_HIGH;
    bool fast = ui->setup.detail == GAME_UI_DETAIL_FAST;
    unsigned frame_width = high ? 160 : 80;
    unsigned width = views == 2 && ui->setup.narrow_split ? frame_width * 5 / 8 : frame_width;
    unsigned pad = (frame_width - width) / 2;
    unsigned pane_height = (high ? 112 : 56) / views;
    unsigned height = views == 2 && ui->setup.narrow_split == 2 ? pane_height * 3 / 4 : pane_height;
    unsigned top_pad = (pane_height - height) / 2;
    WorldScene scene = g->scene;
    if (pad) scene.tan_x = (int32_t)((uint32_t)scene.tan_x * width / frame_width);
    unsigned mode = ui->setup.textures ? WORLD_BAKED : WORLD_FLAT;
    unsigned ports[2] = {(ui->setup.humans & 1) ? 0u : 1u, 1};
    ViewCamera cameras[2];
    GameUiHud hud[2];
    GameUiWaypoint waypoints[2] = {{0}};
    WeaponFrame overlay_weapon[2];
    uint8_t overlay_vehicle[2];
    bool native_weapon = views == 2 && !high;
    uint8_t occupied[2];
    uint8_t available[(MATCH_MAX_PICKUPS + 7) / 8] = {0};
    ActorFrame actors[MATCH_ACTORS];
    MatchFlag flags[2] = {g->match.flags[0], g->match.flags[1]};
    MatchFlag ball = g->match.ball;
    VehicleFrame vehicles[GAME_VEHICLE_MAX];
    GrenadeScene grenades = {.tick = g->match.tick};
    for (unsigned i = 0; i < MATCH_MOUNTED_FX; ++i)
        grenades.mounted_fx[i] = g->match.mounted_fx[i];
    for (unsigned i = 0; i < MATCH_TRACERS; ++i)
        grenades.tracers[i] = g->match.tracers[i];
    for (unsigned i = 0; i < MATCH_GRENADE_BLASTS; ++i)
        grenades.blasts[i] = g->match.grenade_blasts[i];
    for (unsigned i = 0; i < MATCH_PROJECTILES; ++i) {
        const MatchProjectile *p = &g->match.projectiles[i];
        if (!p->active || !p->grenade) continue;
        grenades.grenades[grenades.count++] = (GrenadeFrame){
            {p->position[0], p->position[1], p->position[2]}, p->grenade, (uint8_t)(p->grenade == 2 && p->settled)};
    }
    for (unsigned i = 0; i < g->garage.count; ++i) {
        const GameVehicle *vehicle = &g->garage.vehicles[i];
        vehicles[i] = (VehicleFrame){{vehicle->position[0], vehicle->position[1], vehicle->position[2]},
                                     vehicle->yaw, vehicle->kind, vehicle->available, vehicle->turret_heading};
    }
    for (unsigned i = 0; i < g->pickup_count; ++i)
        if (match_pickup_available(&g->match, i)) available[i / 8] |= (uint8_t)(1u << (i % 8));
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
        bool carrying = (ui->setup.ctf && flags[g->match.config.teams[i] ^ 1u].carrier == i) ||
                        (ui->setup.oddball && ball.carrier == i);
        actors[i] = (ActorFrame){.pose = actor->flight.current,
                                .age = acting ? age : g->match.tick - actor->body_pose_started,
                                .visible = (actor->alive || acting) && actor->role != MATCH_INACTIVE &&
                                           actor->vehicle == MATCH_NONE,
                                .stance = (uint8_t)stance,
                                .weapon = actor->alive && !carrying ? actor->inventory[actor->equipped].weapon : MATCH_NONE};
    }
    for (unsigned i = 0; i < views; ++i) {
        cameras[i] = g->match.actors[ports[i]].flight.current;
        occupied[i] = g->match.actors[ports[i]].vehicle;
    }
    RasterHooks hooks = {progress, g};
    /* High detail occupies the same storage as the low-detail cache. */
    uint16_t *world_depth = high ? depth.data.high : depth.data.low.world;
    if (high) {
        g->world_cache.views = 0;
    } else if (g->world_cache.views != views && !game_render_frame_cache_init(&g->world_cache,
                   depth.data.low.cached_color, depth.data.low.cached_depth, LOW_DETAIL_PIXELS, views)) {
        return false;
    }
    g->frame_cached = 1;
    for (unsigned i = 0; i < views; ++i) {
        unsigned offset = i * width * height;
        WorldPixels target = {color.data + offset, world_depth + offset};
        GameRenderFrameKey key = {.camera = cameras[i], .map_revision = g->cart.map_id + 1,
                                  .asset_revision = 1, .width = (uint16_t)width,
                                  .height = (uint16_t)height, .profile = (uint8_t)(mode + (fast ? WORLD_BAKED + 1 : 0))};
        if (high || !game_render_frame_cache_restore(&g->world_cache, i, &key, target.color,
                                                     target.depth, &hooks)) {
            g->frame_cached = 0;
            if (game_render_world(&scene, &cameras[i], width, height, target.color,
                                  target.depth, &hooks, &g->textures, mode, &g->hierarchy,
                                  fast ? depth.data.low.owners : 0,
                                  fast ? LOW_DETAIL_PIXELS : 0)) return false;
            game_sky_draw(&g->sky, &cameras[i], width, height, scene.tan_x,
                          target.color, target.depth, &hooks);
            if (!high)
                game_render_frame_cache_store(&g->world_cache, i, &key, target.color,
                                              target.depth, &hooks);
        }
        draw_sprites(g, &cameras[i], actors, vehicles, occupied[i], available, &grenades,
                     ui->setup.ctf ? flags : NULL, ui->setup.oddball ? &ball : NULL, ports[i], target, width,
                     height, scene.tan_x, SCREEN_WIDTH / frame_width, &waypoints[i]);
    }
    for (unsigned i = 0; i < views; ++i) {
        const MatchActor *actor = &g->match.actors[ports[i]];
        const MatchInventory *weapon = &actor->inventory[actor->equipped];
        const MatchWeaponRule *rule = weapon->weapon < MATCH_WEAPONS ? &g->rules.weapons[weapon->weapon] : 0;
        bool battery = rule && rule->age_q16 && !rule->capacity;
        uint32_t pose_age = g->match.tick - weapon->pose_started;
        uint8_t pose = weapon->pose_action;
        if (rule && rule->charge_ticks && weapon->charge == rule->charge_ticks) {
            pose = MATCH_POSE_CHARGE_HOLD;
            pose_age = weapon->charge_pose_age;
        }
        unsigned port = ports[i];
        unsigned shot_age = weapon->fired ? g->match.tick - weapon->shot_started : MUZZLE_FX_TICKS;
        unsigned carrying = ui->setup.ctf && g->match.flags[g->match.config.teams[port] ^ 1u].carrier == port;
        if (actor->alive && actor->vehicle == MATCH_NONE && !carrying) {
            /* A long terrain render may span the whole opening animation.
               Give each new action a visible first pose, then use match time. */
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
        WeaponFrame weapon_frame = {
            weapon->overheated ? game_pose_hot_frame(&g->pose_schedule, weapon->weapon, pose, pose_age) :
                                 game_pose_frame(&g->pose_schedule, weapon->weapon, pose, pose_age),
            shot_age, weapon->shot_variant};
        hud[i] = (GameUiHud){.health = percent(actor->health_q8, g->rules.health_q8),
                            .shield = percent(actor->shield_q8, g->rules.shield_q8),
                            .overshield = (uint16_t)((actor->overshield_q8 * 100u) / g->rules.shield_q8),
                            .magazine = weapon->loaded, .reserve = weapon->reserve,
                            .grenades = actor->grenades[actor->grenade], .grenade = actor->grenade,
                            .teleport_blocked = actor->teleport_blocked,
                            .telefragged = actor->telefragged,
                            .mounted_secondary = game_vehicle_has_secondary(&g->garage, actor),
                            .weapon = weapon->weapon, .other_weapon = actor->inventory[actor->equipped ^ 1u].weapon,
                            .dead = (uint8_t)!actor->alive, .port = (uint8_t)ports[i],
                            .ammo_fill = battery ? (uint8_t)(((UINT16_MAX - weapon->age) * 100u + 32767) / 65535u) :
                                                   rule ? percent(weapon->loaded, rule->capacity) : 0,
                            .charge_weapon = battery,
                            .heat_weapon = rule && (rule->flags & MATCH_W_HEAT),
                            .heat = rule ? percent(weapon->heat, rule->heat_limit) : 0,
                            .charge = rule ? percent(weapon->charge, rule->charge_ticks) : 0,
                            .overheated = weapon->overheated,
                            .pistol_mode = weapon->weapon == MATCH_WEAPON_PISTOL && actor->pistol_mode_ticks ?
                                           actor->pistol_semi + 1 : 0,
                            .low_color = g->hud_low_color, .warning_color = g->hud_warning_color,
                            .overcharge_color = g->hud_overcharge_color, .waypoint = waypoints[i]};
        hud[i].tracker_phase = (uint8_t)game_ui_tracker_phase(&g->ui_assets, g->match.tick);
        if (carrying) {
            hud[i].weapon = MATCH_NONE;
            hud[i].has_flag = 1;
        }
        if (ui->setup.oddball && ball.carrier == port) {
            hud[i].weapon = MATCH_BALL_SPRITE;
            weapon_frame.pose = game_pose_frame(&g->pose_schedule, MATCH_BALL_SPRITE, MATCH_POSE_MELEE,
                                                g->match.tick - g->match.ball_melee_started);
            weapon_frame.shot_age = MUZZLE_FX_TICKS;
        }
        if (actor->alive) hud_motion(g, &cameras[i], port, &hud[i]);
        if (native_weapon) {
            overlay_weapon[i] = weapon_frame;
            overlay_vehicle[i] = actor->vehicle;
        } else draw_weapon(g, port, actor->vehicle, &hud[i], &weapon_frame,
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
    if (color.before != canary || color.after != canary || depth.before != canary || depth.after != canary)
        return false;
    volatile uint32_t *destination = (volatile uint32_t *)pixels;
    unsigned words = SCREEN_WIDTH * SCREEN_HEIGHT / 4;
    int expanded = frame_width == 160 ? bench_expand2(color.data, INTERNAL_PIXELS, destination, words, &hooks) :
                                  bench_expand4(color.data, INTERNAL_PIXELS / 4, destination, words, &hooks);
    if (!expanded) return false;
    for (unsigned i = 0; i < views; ++i) {
        GameUiViewport view = {(uint16_t)(pad * SCREEN_WIDTH / frame_width),
                               (uint16_t)((i * pane_height + top_pad) * SCREEN_WIDTH / frame_width),
                               (uint16_t)(width * SCREEN_WIDTH / frame_width),
                               (uint16_t)(height * SCREEN_WIDTH / frame_width)};
        if (native_weapon)
            draw_weapon(g, ports[i], overlay_vehicle[i], &hud[i], &overlay_weapon[i],
                        pixels + view.y * SCREEN_WIDTH + view.x, SCREEN_WIDTH, view.width, view.height);
        game_ui_draw_hud(ui, &g->ui_assets, canvas, view, &hud[i]);
    }
    return true;
}

static unsigned bind_map(Game *g, GameCartridge cartridge, const RasterHooks *hooks, GameAudioBank *audio_bank)
{
    g->cart = cartridge;
#if GAME_STREAM
    g->sky = (GameSky){0};
    g->grenade_fx = (GrenadeFx){0};
    g->muzzle_fx = (MuzzleFx){0};
    g->title_badge = (TitleBadge){0};
    g->menu_ring = (GameMenuRing){0};
    g->held_weapons = (GameHeldWeapons){0};
    g->world_cache = (GameRenderFrameCache){0};
    g->menu_tick = g->title_badge_tick = 0;
    g->palette_kind = 0;
#endif
    GameSlice world = g->cart.assets[GAME_WORLD], hierarchy = g->cart.assets[GAME_HIERARCHY];
    GameSlice textures = g->cart.assets[GAME_TEXTURES], collision = g->cart.assets[GAME_COLLISION];
    GameSlice sky = g->cart.assets[GAME_SKY];
    GameSlice grenade_fx = g->cart.assets[GAME_GRENADE_FX];
    GameSlice muzzle = g->cart.assets[GAME_MUZZLE_FX];
    GameSlice title_badge = g->cart.assets[GAME_TITLE_BADGE];
    GameSlice menu_ring = g->cart.assets[GAME_MENU_RING];
    GameSlice spawns = g->cart.assets[GAME_SPAWNS], rules = g->cart.assets[GAME_RULES];
    GameSlice profile = g->cart.assets[GAME_PROFILE], pickups = g->cart.assets[GAME_PICKUPS];
    GameSlice ui = g->cart.assets[GAME_UI];
    GameSlice audio = g->cart.assets[GAME_AUDIO];
    GameSlice sprites = g->cart.assets[GAME_SPRITES];
    GameSlice dimensions = g->cart.assets[GAME_SPRITE_DIMENSIONS];
    GameSlice first_person = g->cart.assets[GAME_FIRST_PERSON];
    GameSlice schedule = g->cart.assets[GAME_POSE_SCHEDULE];
    GameSlice vehicle_rules = g->cart.assets[GAME_VEHICLE_RULES];
    GameSlice vehicles = g->cart.assets[GAME_VEHICLE_PLACEMENTS];
    GameSlice actor_sprites = g->cart.assets[GAME_ACTOR_SPRITES];
    GameSlice actor_dimensions = g->cart.assets[GAME_ACTOR_DIMENSIONS];
    GameSlice actor_schedule = g->cart.assets[GAME_ACTOR_SCHEDULE];
    GameSlice held_weapons = g->cart.assets[GAME_HELD_WEAPONS];
    if (!world_open(world.data, world.bytes, &g->scene) ||
        !world_bvh_open(hierarchy.data, hierarchy.bytes, &g->scene, &g->hierarchy, hooks) ||
        !world_textures_open(textures.data, textures.bytes, g->scene.triangles, &g->textures, hooks)) return 3;
    if (sky.data && !game_sky_open(sky.data, sky.bytes, g->textures.palette, &g->sky)) return 16;
    if (menu_ring.data && !game_menu_ring_open(game_asset_access(menu_ring), menu_ring.bytes,
                                             &g->menu_ring, hooks)) return game_bank_faulted() ? 15 : 17;
    if (nav_collision_open(collision.data, collision.bytes, &g->collision) != NAV_COLLISION_OK) return 4;
    if (!match_rules_open(rules.data, rules.bytes, &g->rules) ||
        !match_profile_open(profile.data, profile.bytes, &g->profile, &g->motion.rates.linear_q16_per_second) ||
        !match_pickups_open(pickups.data, pickups.bytes, g->pickups, MATCH_MAX_PICKUPS,
                            &g->pickup_count)) return 6;
    if (!game_vehicle_rules_open(vehicle_rules.data, vehicle_rules.bytes, g->vehicle_rules) ||
        !game_vehicles_open(vehicles.data, vehicles.bytes, g->vehicle_rules, false, &g->garage)) return 14;
    /* Source biped dimensions verified for all maps. Turn and settle rates are controller tuning. */
    g->motion.tree = &g->collision;
    g->motion.radius = 13108;
    g->motion.half_segment = 9831;
    g->motion.eye_to_center = 17695;
    g->motion.step_time_q16 = 65536 / MATCH_HZ;
    g->motion.settle_q16 = 65536 / MATCH_HZ;
    g->motion.rates.angular_turn32_per_second = 536870912;
    g->motion.rates.pitch_limit_turn32 = 954437177;
    GameSlice ladders = g->cart.assets[GAME_LADDERS];
    g->motion.ladders = (GameLadders){0};
    if (ladders.data && !game_ladders_open(ladders.data, ladders.bytes, &g->motion.ladders)) return 7;
    if (!game_spawns_open(spawns.data, spawns.bytes, &g->motion, g->spawns,
                          GAME_SPAWN_CAPACITY, &g->spawn_count, NULL)) return 7;
    g->spawn_mode = MATCH_SLAYER;
    GameSlice objectives = g->cart.assets[GAME_OBJECTIVES];
    g->oddball = (MatchOddballMap){0};
    if (objectives.data && !match_objectives_open(objectives.data, objectives.bytes, &g->ctf, &g->oddball)) return 7;
    g->ui.oddball_available = g->oddball.count != 0;
    GameSlice teleporters = g->cart.assets[GAME_TELEPORTERS];
    g->teleporters = (MatchTeleporters){0};
    if (teleporters.data && !match_teleporters_open(teleporters.data, teleporters.bytes, &g->teleporters)) return 7;
    g->ui.ctf_available = objectives.data != NULL;
    if (!game_ui_assets_open(&g->ui_assets, ui.data, ui.bytes)) return 8;
    GameSlice preview = g->cart.assets[GAME_MAP_PREVIEW];
    if (preview.data && (preview.bytes != GAME_UI_PREVIEW_BYTES ||
        preview.data[0] != 'M' || preview.data[1] != 'P' ||
        preview.data[2] != 'V' || preview.data[3] != '1')) return 8;
    if (!game_audio_open(audio_bank, audio.data, audio.bytes)) return 11;
    uint16_t palette_words[253];
    for (unsigned i = 0; i < g->textures.palette; ++i)
        palette_words[i] = world_texture_palette(&g->textures, i);
    if (!game_sprites_open(game_asset_access(sprites), sprites.bytes, &g->sprites) ||
        !game_sprite_dimensions_open(dimensions.data, dimensions.bytes, &g->sprites, &g->sprite_dimensions) ||
        !game_sprite_remap(&g->sprites, palette_words, (uint16_t)g->textures.palette,
                           g->sprite_remap)) return game_bank_faulted() ? 15 : 12;
    if (!first_person_open(game_asset_access(first_person), first_person.bytes, &g->first_person, &g->needler_ammo) ||
        !game_pose_schedule_open(schedule.data, schedule.bytes, &g->first_person, &g->pose_schedule) ||
        !game_sprite_remap(&g->first_person, palette_words, (uint16_t)g->textures.palette,
                           g->first_person_remap)) return game_bank_faulted() ? 15 : 12;
    if (g->needler_ammo.emissive_index) g->first_person_remap[g->needler_ammo.emissive_index] = 0;
    if (!game_sprites_open(game_asset_access(actor_sprites), actor_sprites.bytes, &g->actor_sprites) ||
        !game_sprite_dimensions_open(actor_dimensions.data, actor_dimensions.bytes, &g->actor_sprites,
                                     &g->actor_dimensions) ||
        !game_actor_schedule_open(actor_schedule.data, actor_schedule.bytes, &g->actor_sprites,
                                  &g->actor_schedule) ||
        !game_actor_remaps(&g->actor_sprites, &g->actor_schedule, palette_words,
                           (uint16_t)g->textures.palette, g->actor_remap)) return 12;
    if (held_weapons.data &&
        (!game_held_weapons_open(held_weapons.data, held_weapons.bytes, palette_words,
                                 (uint16_t)g->textures.palette, &g->held_weapons) ||
         g->held_weapons.poses != g->actor_schedule.count)) return 21;
    for (unsigned i = 0; i < g->sky.color_count; ++i)
        palette_words[g->textures.palette + i] = (uint16_t)(g->sky.colors[i * 2] * 256u + g->sky.colors[i * 2 + 1]);
    g->hud_low_color = game_sprite_palette_index(0x001f, palette_words, g->textures.palette + g->sky.color_count);
    g->hud_warning_color = game_sprite_palette_index(0x037f, palette_words, g->textures.palette + g->sky.color_count);
    g->hud_overcharge_color = game_sprite_palette_index(0x03e0, palette_words, g->textures.palette + g->sky.color_count);
    if (grenade_fx.data && !grenade_fx_open(grenade_fx.data, grenade_fx.bytes, palette_words,
                                          g->textures.palette + g->sky.color_count, &g->grenade_fx)) return 18;
    if (muzzle.data && !muzzle_fx_open(game_asset_access(muzzle), muzzle.bytes, palette_words,
                                      g->textures.palette + g->sky.color_count, &g->muzzle_fx))
        return game_bank_faulted() ? 15 : 19;
    if (title_badge.data && !title_badge_open(title_badge.data, title_badge.bytes, &g->title_badge)) return 20;
    return 0;
}

#if GAME_STREAM
static void switch_map(Game *g, const RasterHooks *hooks, const GameUiCanvas *canvas)
{
    unsigned map = g->map_request - 1u;
    g->running = 0;
    GameUi loading = g->ui;
    loading.screen = GAME_UI_LOADING;
    const uint8_t *window = game_bank_window(GAME_STREAM_PREVIEW_PAGE);
    GameUiPreviewCatalog catalog = {window ? window + GAME_UI_PREVIEW_CATALOG_HEADER : NULL};
    const uint8_t *preview = game_ui_preview_catalog_at(&catalog, map);
    line_table();
    game_ui_draw_map(&loading, &g->ui_assets, canvas, preview);
    present(g, preview ? 3 : 1, preview);
    comm[7] = (uint16_t)(0x7000u | (unsigned)loading.screen << 8 | (++g->frames & 31u));
    if (!game_audio_service_hold_map()) fail(g, 22);

    uint32_t bytes = 0, crc32 = 0;
    if (!game_map_transport_load(map, map_index.maps[map], &g->timer, g->ticks_per_second, &bytes, &crc32))
        fail(g, 23);
    game_bank_after_map_transfer();

    GameCartridge cartridge;
    GameAudioBank audio;
    if (!game_map_stream_open(&map_index, map, cartridge_rom, bytes, crc32, &cartridge))
        fail(g, 24);
    unsigned result = bind_map(g, cartridge, hooks, &audio);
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
    bool started = start_match(g);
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
    comm[7] = 0x1357;
    /* Rendering owns the master DIVU. The divider falls back on software if unavailable. */
    (void)divide_unit_init();
    if (!bench_timer_start(&g->timer)) fail(g, 1);
    GameCartridge cartridge;
    GameAudioBank audio_bank;
    uint32_t cartridge_bytes = GAME_ROM_BYTES;
#if GAME_STREAM
    cartridge_bytes = *(const uint32_t *)(cartridge_rom + GAME_DIRECTORY_OFFSET + 8);
#endif
    if (!game_cartridge_open(cartridge_rom, cartridge_bytes, &cartridge)) fail(g, 2);
    unsigned result = bind_map(g, cartridge, &hooks, &audio_bank);
    if (result) fail(g, result);
    if (!bench_timer_calibrate(&g->timer, ntsc, &calibration)) fail(g, 5);
    g->ticks_per_second = (calibration * (ntsc ? 60u : 50u) + 16) / 32;
    uint32_t available_maps = 1u << cartridge.map_id;
#if GAME_STREAM
    if (game_map_transport_index(&map_index, &g->timer, g->ticks_per_second))
        available_maps = (1u << GAME_MAP_COUNT) - 1;
#endif
    if (!game_ui_init(&g->ui, available_maps, cartridge.map_id)) fail(g, 8);
    g->ui.ctf_available = cartridge.assets[GAME_OBJECTIVES].data != NULL;
    g->ui.oddball_available = g->oddball.count != 0;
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
            if (ui_snapshot.screen == GAME_UI_MAP_SELECT && g->ui.available_maps == (1u << GAME_MAP_COUNT) - 1) {
                const uint8_t *window = game_bank_window(GAME_STREAM_PREVIEW_PAGE);
                GameUiPreviewCatalog catalog = {window ? window + GAME_UI_PREVIEW_CATALOG_HEADER : NULL};
                preview = game_ui_preview_catalog_at(&catalog, ui_snapshot.setup.map);
            }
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
