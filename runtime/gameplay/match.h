#ifndef GAMEPLAY_MATCH_H
#define GAMEPLAY_MATCH_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "viewer_camera.h"

enum {
    MATCH_HZ = 30,
    MATCH_ACTORS = 4,
    MATCH_WEAPONS = 10,
    MATCH_WEAPON_PISTOL = 0,
    MATCH_WEAPON_ASSAULT_RIFLE = 1,
    MATCH_WEAPON_SNIPER_RIFLE = 2,
    MATCH_WEAPON_ROCKET = 3,
    MATCH_WEAPON_NEEDLER = 4,
    MATCH_WEAPON_PLASMA_RIFLE = 5,
    MATCH_WEAPON_SHOTGUN = 6,
    MATCH_WEAPON_PLASMA_PISTOL = 7,
    MATCH_WEAPON_FUEL_ROD = 8,
    MATCH_WEAPON_FLAMETHROWER = 9,
    MATCH_PICKUP_FRAG = 10,
    MATCH_PICKUP_PLASMA = 11,
    MATCH_PICKUP_OVERSHIELD = 12,
    MATCH_PICKUP_KINDS = 13,
    MATCH_FLAG_SPRITE_BASE = 13,
    MATCH_PICKUP_CAMO = 16,
    MATCH_PICKUP_HEALTH = 17,
    MATCH_PICKUP_MAX_ID = 18,
    MATCH_PROJECTILES = 24, MATCH_GRENADE_BLASTS = 4, MATCH_MOUNTED_FX = 8,
    MATCH_EVENTS = 16, MATCH_TRACERS = 6, MATCH_DROPS = 8,
    MATCH_NONE = 255,
    MATCH_MAX_SPAWNS = 256,
    MATCH_MAX_PICKUPS = 256,
    MATCH_KOTH_MAX_HILLS = 8,
    MATCH_KOTH_MOVE_TICKS = 60 * MATCH_HZ,
    MATCH_NEEDLE_SUPERCOMBINE = 7
};

typedef enum { MATCH_INACTIVE, MATCH_HUMAN, MATCH_BOT } MatchRole;
typedef enum { MATCH_RUNNING, MATCH_PAUSED, MATCH_RESULTS } MatchPhase;
typedef enum { MATCH_SLAYER, MATCH_CTF, MATCH_ODDBALL, MATCH_KOTH } MatchMode;
typedef enum {
    MATCH_HILL_EMPTY = 0,
    MATCH_HILL_CONTROLLED = 1,
    MATCH_HILL_CONTESTED = 2
} MatchHillStatus;
typedef enum {
    MATCH_FLASH_NONE = 0,
    MATCH_FLASH_HIT = 1,
    MATCH_FLASH_SHIELD_POP = 2,
    MATCH_FLASH_RECHARGE = 3,
    MATCH_FLASH_OVERSHIELD = 4,
    MATCH_FLASH_STUCK = 5
} MatchFlashKind;
typedef enum {
    MATCH_RETICLE_NEUTRAL = 0,
    MATCH_RETICLE_ENEMY = 1,
    MATCH_RETICLE_ALLY = 2
} MatchReticleState;
typedef enum {
    MATCH_FIRE = 1, MATCH_RELOAD = 2, MATCH_SWAP = 4, MATCH_MELEE = 8,
    MATCH_GRENADE = 16, MATCH_GRENADE_SWAP = 32, MATCH_PICKUP = 64, MATCH_VEHICLE = 128,
    MATCH_FIRE_MODE = 256, MATCH_NEXT_WEAPON = 512, MATCH_SECONDARY = 1024,
    MATCH_JUMP = 2048, MATCH_CROUCH = 4096, MATCH_ZOOM = 8192
} MatchAction;
typedef enum {
    MATCH_EVENT_FIRE, MATCH_EVENT_RELOAD, MATCH_EVENT_MELEE, MATCH_EVENT_THROW,
    MATCH_EVENT_IMPACT, MATCH_EVENT_DEATH, MATCH_EVENT_RESPAWN, MATCH_EVENT_FINISH,
    MATCH_EVENT_PICKUP, MATCH_EVENT_MOUNT_FIRE, MATCH_EVENT_CHARGED_FIRE,
    MATCH_EVENT_OVERHEAT, MATCH_EVENT_GRENADE_BLAST, MATCH_EVENT_MULTIKILL,
    MATCH_EVENT_KILL_SPREE, MATCH_EVENT_RESPAWN_COUNTDOWN,
    MATCH_EVENT_FLAG_TAKEN, MATCH_EVENT_FLAG_RETURNED, MATCH_EVENT_FLAG_CAPTURED, MATCH_EVENT_TELEPORT,
    MATCH_EVENT_BLOOD, MATCH_EVENT_SHIELD_HIT, MATCH_EVENT_SHIELD_POP, MATCH_EVENT_SHIELD_RECHARGE,
    MATCH_EVENT_PUMP_RACK, MATCH_EVENT_SUPERCOMBINE, MATCH_EVENT_HILL_MOVED, MATCH_EVENT_FALL_DAMAGE,
    MATCH_EVENT_GRENADE_STICK
} MatchEventKind;
typedef enum {
    MATCH_POSE_IDLE, MATCH_POSE_FIRE, MATCH_POSE_RELOAD_FULL,
    MATCH_POSE_RELOAD_EMPTY, MATCH_POSE_MELEE, MATCH_POSE_OVERHEATED,
    MATCH_POSE_CHARGED, MATCH_POSE_CHARGE_HOLD
} MatchPose;
typedef enum {
    MATCH_BODY_RIFLE_IDLE, MATCH_BODY_PISTOL_IDLE, MATCH_BODY_MOVE_FORWARD,
    MATCH_BODY_MOVE_BACK, MATCH_BODY_MOVE_LEFT, MATCH_BODY_MOVE_RIGHT,
    MATCH_BODY_PISTOL_FORWARD, MATCH_BODY_PISTOL_BACK, MATCH_BODY_PISTOL_LEFT, MATCH_BODY_PISTOL_RIGHT,
    MATCH_BODY_PISTOL_FIRE, MATCH_BODY_RIFLE_FIRE, MATCH_BODY_PISTOL_RELOAD, MATCH_BODY_RIFLE_RELOAD,
    MATCH_BODY_PISTOL_MELEE, MATCH_BODY_RIFLE_MELEE, MATCH_BODY_THROW, MATCH_BODY_DEATH,
    MATCH_BODY_POSE_COUNT
} MatchBodyPose;

typedef struct {
    ViewerFlightCommand move;
    uint16_t held, pressed;
    uint32_t turn_rate_q32;
} MatchCommand;

typedef struct {
    uint16_t capacity, reserve, rounds_per_shot, reload_ticks, interval_ticks;
    uint16_t damage_q8, melee_q8, heat_q16, cool_q16, charge_ticks;
    uint16_t heat_limit, heat_recovery, reload_amount, initial_reserve;
    uint16_t charged_damage_q8, charged_heat_q16, spread_q16;
    uint16_t age_q16, charged_age_q16;
    int32_t reach_q16, step_q16, blast_q16, charged_step_q16;
    int32_t charged_reach_q16;
    uint8_t pellets, flags;
} MatchWeaponRule;

enum { MATCH_W_AUTO = 1, MATCH_W_HEAT = 2, MATCH_W_EXPLOSIVE = 4, MATCH_W_PROJECTILE = 8 };

enum { MATCH_GRENADE_LEGACY, MATCH_GRENADE_IMMEDIATELY, MATCH_GRENADE_FIRST_BOUNCE, MATCH_GRENADE_AT_REST };
enum { MATCH_GRENADE_MATERIALS = 33, MATCH_GRENADE_COEFFICIENT = 0x7fff, MATCH_GRENADE_RESPONSE = 0x8000 };
/* Low 15 bits retain motion parallel and perpendicular to the plane normal.
 * High bits select reflection and unit-only attachment respectively. */
typedef struct { uint16_t parallel, perpendicular; } MatchGrenadeResponse;

typedef struct {
    uint16_t damage_q8, fuse_ticks;
    int32_t step_q16, blast_q16, gravity_q16;
    uint16_t arming_ticks, attached_damage_q8;
    uint8_t maximum, timer_mode, body_material, shield_material;
    MatchGrenadeResponse responses[MATCH_GRENADE_MATERIALS];
} MatchGrenadeRule;

typedef struct {
    MatchWeaponRule weapons[MATCH_WEAPONS];
    MatchGrenadeRule grenades[2];
    uint16_t health_q8, shield_q8, shield_delay_ticks, shield_restore_q8;
    int32_t hit_radius_q16, eye_to_center_q16, hit_half_height_q16;
} MatchRules;

typedef struct {
    uint8_t weapon, overheated, pose_action, fired, shot_variant, charge_pose_age, chamber_wait;
    uint16_t loaded, reserve, heat, cooldown, reload, charge, age;
    uint32_t pose_started, shot_started;
} MatchInventory;

typedef struct {
    ViewerFlightState flight;
    MatchInventory inventory[2];
    uint16_t health_q8, shield_q8, shield_delay, respawn_ticks, melee_delay;
    int16_t score;
    uint16_t deaths;
    uint8_t role, equipped, grenades[2], grenade, alive, vehicle, seat;
    uint8_t bot_blocked, bot_escape, bot_target, bot_seen_ticks, bot_strafe_ticks;
    uint8_t bot_detour_cd, bot_muzzle_ok, bot_target_los;
    int8_t bot_side;
    uint16_t bot_waypoint, bot_previous_waypoint;
    uint8_t fire_buf, melee_buf, grenade_buf, jump_buf;
    uint8_t pistol_bloom_ticks, hit_confirm_ticks, hit_confirm_kind;
    uint8_t body_pose, body_action, tracker_motion;
    uint8_t pistol_semi, pistol_mode_ticks, pistol_mode_lock;
    uint8_t teleport_delay, teleport_blocked, telefrag_ticks, telefragged;
    uint32_t body_pose_started, body_action_started;
    uint32_t overshield_q8;
    uint16_t overshield_duration, overshield_credit;
    uint32_t last_kill_tick;
    uint16_t life_kills;
    uint8_t kill_chain;
    /* Vertical physics, crouch, zoom, camo & weapon-specific state */
    int32_t vz_q16, fall_peak_z, jump_floor_z, move_delta[3];
    uint8_t grounded, crouched, zoom_level, ground_probe_pending;
    uint16_t camo_ticks;
    uint8_t embedded_needles, needle_owner;
    uint16_t needle_timer;
    /* Per-actor visual / FX / HUD feedback fields */
    uint8_t shield_hit_ticks, shield_pop_ticks, shield_recharge_ticks;
    uint8_t damage_dir_mask, damage_dir_ticks[4];
    uint8_t screen_flash_kind, screen_flash_ticks;
    uint8_t recoil_kick, pump_rack_ticks, bolt_ticks, reload_dip_ticks, melee_lunge_ticks;
    uint8_t walk_bob_phase, reticle_state;
    uint16_t shield_trail;
} MatchActor;

typedef struct {
    int32_t position[3], velocity[3], blast_q16, gravity_q16;
    int32_t attachment[3];
    uint16_t damage_q8, remaining_ticks, age_ticks;
    uint8_t owner, active, grenade, attached, attached_vehicle, weapon, settled;
} MatchProjectile;

typedef struct {
    int32_t position[3];
    uint16_t ttl;
    uint8_t kind, count, active;
} MatchDrop;

typedef struct {
    int32_t position[3];
    uint32_t tick;
    uint8_t grenade;
} MatchGrenadeBlast;

typedef struct MatchGrenadeContact {
    int32_t position[3], normal_q30[3];
    uint8_t material;
} MatchGrenadeContact;

enum {
    MATCH_MOUNTED_IMPACT = 8,
    MATCH_MOUNTED_SCORPION_SECONDARY = 16,
    MATCH_MOUNTED_BANSHEE_SECONDARY = 17,
    MATCH_MOUNTED_BANSHEE_IMPACT = 18,
    MATCH_ROCKET_IMPACT = 19,
    MATCH_CHARGED_IMPACT = 20,
    MATCH_FUEL_ROD_IMPACT = 21,
    MATCH_CHARGED_PROJECTILE = 127,
    MATCH_MOUNTED_PROJECTILE_BASE = 128,
    MATCH_MOUNTED_SCORPION_ID = 8,
    MATCH_MOUNTED_BANSHEE_ID = 9
};
typedef struct {
    int32_t position[3];
    uint32_t tick;
    uint8_t layer, actor;
} MatchMountedFx;

enum { MATCH_TRACER_ASSAULT_RIFLE, MATCH_TRACER_SNIPER, MATCH_TRACER_SCORPION, MATCH_TRACER_KINDS };
typedef struct {
    int32_t origin[3], length_q16;
    uint16_t width_q16;
    uint8_t ticks;
} MatchTracerRule;
typedef struct {
    int32_t start[3], end[3];
    uint32_t tick;
    uint8_t kind;
} MatchTracer;

typedef struct {
    int32_t position[3];
    uint16_t respawn_ticks;
    uint8_t weapon, duration_seconds;
} MatchPickup;

typedef struct { int32_t home[2][3]; } MatchCtfMap;
typedef struct { const uint8_t *rows; uint16_t melee_q8; uint8_t count; } MatchOddballMap;
typedef struct { const uint8_t *rows; uint8_t count; } MatchKothMap;
enum { MATCH_BALL_SPRITE = MATCH_PICKUP_KINDS + 2 };
typedef struct { const uint8_t *rows; uint32_t count; bool authored; } MatchTeleporters;
typedef struct {
    int32_t position[3];
    uint32_t dropped_at;
    uint8_t carrier, dropped;
} MatchFlag;
typedef struct {
    int32_t position[3];
    int32_t radius_q16;
    uint32_t move_ticks;
    uint8_t active_hill, status, controller;
} MatchHill;

typedef struct {
    uint32_t sequence;
    /* Reload events use target 1 for empty magazines and 0 for partial magazines.
     * Death events use variant 0..4 for death grunt selection, weapon 0/1 for blast.
     * Blood events populate position[3] (Q16) and velocity[3] (Q8). */
    uint8_t kind, actor, weapon, target, variant;
    int32_t position[3];
    int16_t velocity[3];
} MatchEvent;

typedef bool (*MatchMove)(void *context, ViewerFlightState *flight,
                          const ViewerFlightCommand *command);
/* Return true for an obstructed segment, including an indeterminate query. */
typedef bool (*MatchBlocked)(void *context, const int32_t from[3], const int32_t to[3]);
/* Optional vertical jump/gravity/crouch sweep callback. */
typedef bool (*MatchVerticalStep)(void *context, int32_t position[3], int32_t *vz_q16,
                                  bool jump, bool crouched, uint8_t *grounded, int32_t *land_speed_q16);
struct MatchState;
enum { MATCH_VEHICLE_MOVE = 1, MATCH_VEHICLE_ACTIONS = 2 };
typedef uint8_t (*MatchVehicleStep)(void *context, struct MatchState *state,
                                    unsigned actor, const MatchCommand *command);

typedef struct {
    const ViewCamera *spawns;
    uint16_t spawn_count;
    MatchMove move;
    MatchBlocked blocked;
    void *context;
    const MatchPickup *pickups;
    const uint8_t *pickup_modes;
    uint16_t pickup_count;
    MatchVehicleStep vehicle_step;
    void *vehicle_context;
    const MatchCtfMap *ctf;
    const MatchOddballMap *oddball;
    const uint8_t *spawn_teams;
    const MatchTeleporters *teleporters;
    bool (*teleport_clear)(void *context, void *vehicles, const int32_t eye[3]);
    /* A supported walking route must clear the standing player capsule. */
    bool (*route_clear)(void *context, const int32_t from[3], const int32_t to[3]);
    /* Return the first conservative world contact. On indeterminate queries hit stays at from. */
    bool (*projectile_contact)(void *context, const int32_t from[3], const int32_t to[3], int32_t hit[3]);
    const MatchTracerRule *tracers;
    /* Return the first conservative contact with a unit Q30 normal pointing
       out of the solid. Use UINT8_MAX when the material is unknown. */
    bool (*grenade_contact)(void *context, const int32_t from[3], const int32_t to[3], MatchGrenadeContact *hit);
    const MatchKothMap *koth;
    MatchVerticalStep vertical_step;
    bool (*move_crouched)(void *context, ViewerFlightState *flight,
                          const ViewerFlightCommand *command, bool crouched);
    bool (*can_stand)(void *context, const int32_t raised_eye[3]);
    void (*set_turn_rate)(void *context, uint32_t angular_turn32);
    int (*vehicle_hit)(void *context, const int32_t a[3], const int32_t b[3], int32_t hit_pos[3]);
    bool (*vehicle_pos)(void *context, unsigned index, int32_t pos[3]);
} MatchWorld;

typedef struct {
    uint8_t roles[MATCH_ACTORS], weapons[2], grenades[2];
    uint16_t loaded[2], reserve[2], score_limit, respawn_ticks;
    uint32_t time_limit_ticks, seed;
    uint8_t mode, teams[MATCH_ACTORS], weapon_test, team_play;
} MatchConfig;

typedef struct MatchState {
    MatchActor actors[MATCH_ACTORS];
    MatchProjectile projectiles[MATCH_PROJECTILES];
    MatchGrenadeBlast grenade_blasts[MATCH_GRENADE_BLASTS];
    MatchMountedFx mounted_fx[MATCH_MOUNTED_FX];
    MatchTracer tracers[MATCH_TRACERS];
    uint8_t mounted_fx_head, tracer_head;
    MatchEvent events[MATCH_EVENTS];
    uint32_t pickup_ready_at[MATCH_MAX_PICKUPS];
    const MatchRules *rules;
    MatchWorld world;
    MatchConfig config;
    uint32_t tick, sequence, random;
    uint16_t spawn_random;
    uint8_t phase, winner, event_head, event_count, grenade_blast_head;
    MatchFlag flags[2];
    uint8_t flag_release_owner[2];
    MatchFlag ball;
    uint32_t ball_melee_started;
    uint8_t ball_ticks[MATCH_ACTORS], ball_release_owner;
    uint16_t captures[2];
    MatchHill hill;
    uint8_t hill_ticks[MATCH_ACTORS];
    MatchDrop drops[MATCH_DROPS];
    uint32_t bot_detour_tick;
    uint8_t drop_head, map_has_frag, map_has_plasma;
} MatchState;

/* All tables use big endian in ROM. MatchRules is the decoded, caller-owned copy. */
bool match_rules_open(const uint8_t *packet, size_t bytes, MatchRules *out);
/* Fill loadout and respawn fields while retaining caller-owned match options. */
bool match_profile_open(const uint8_t *packet, size_t bytes, MatchConfig *config,
                        int32_t *move_speed_q16);
bool match_pickups_open(const uint8_t *packet, size_t bytes, MatchPickup *out,
                        uint16_t capacity, uint16_t *count);
/* Borrow the mode bytes after a successful match_pickups_open. */
const uint8_t *match_pickup_modes(const uint8_t *packet);
bool match_ctf_open(const uint8_t *packet, size_t bytes, MatchCtfMap *out);
bool match_objectives_open(const uint8_t *packet, size_t bytes, MatchCtfMap *ctf, MatchOddballMap *oddball);
bool match_objectives_open_koth(const uint8_t *packet, size_t bytes, MatchCtfMap *ctf,
                                MatchOddballMap *oddball, MatchKothMap *koth);
bool match_teleporters_open(const uint8_t *packet, size_t bytes, MatchTeleporters *out);
bool match_start(MatchState *state, const MatchRules *rules,
                 const MatchWorld *world, const MatchConfig *config);
void match_set_paused(MatchState *state, bool paused);
void match_step(MatchState *state, const MatchCommand commands[MATCH_ACTORS]);
/* Service bounded native work without entering another simulation step. */
void match_step_serviced(MatchState *state, const MatchCommand commands[MATCH_ACTORS],
                         void (*service)(void *), void *context);
static inline bool match_is_team(const MatchConfig *config)
{
    return config->mode == MATCH_CTF || config->team_play;
}
static inline bool match_pickup_is_powerup(uint8_t kind)
{
    return kind == MATCH_PICKUP_OVERSHIELD || kind == MATCH_PICKUP_CAMO || kind == MATCH_PICKUP_HEALTH;
}
static inline bool match_pickup_valid_kind(uint8_t kind)
{
    return kind < MATCH_PICKUP_KINDS || kind == MATCH_PICKUP_CAMO || kind == MATCH_PICKUP_HEALTH;
}
static inline unsigned match_actor_zoom_factor(const MatchActor *actor)
{
    if (!actor || !actor->zoom_level) return 1u;
    return actor->zoom_level >= 2u ? 8u : 2u;
}
int32_t match_team_score(const MatchState *state, unsigned team);
static inline bool match_pickup_available(const MatchState *state, unsigned index)
{
    return state->tick >= state->pickup_ready_at[index] &&
           (!state->world.pickup_modes || (state->world.pickup_modes[index] & (1u << state->config.mode)));
}
bool match_mounted_fire(MatchState *state, unsigned actor, uint8_t vehicle_kind, const ViewCamera *shot,
                        uint16_t damage_q8, int32_t reach_q16, int32_t step_q16,
                        int32_t blast_q16);
bool match_mounted_fire_secondary(MatchState *state, unsigned actor, uint8_t mount, const ViewCamera *shot,
                                  uint16_t damage_q8, int32_t reach_q16, int32_t step_q16,
                                  int32_t blast_q16, int32_t gravity_q16);

#endif
