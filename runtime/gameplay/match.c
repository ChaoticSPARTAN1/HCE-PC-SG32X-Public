#include "match.h"

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
#define MATCH_NOINLINE __attribute__((noinline))
#else
#define MATCH_NOINLINE
#endif

enum { RULE_HEADER = 36, RULE_WEAPON = 52, RULE_GRENADE = 20, RULE_ENERGY = 8,
       RULE_BASE_BYTES = RULE_HEADER + RULE_WEAPON * MATCH_WEAPONS + 2 * RULE_GRENADE,
       RULE_ENERGY_BYTES = RULE_BASE_BYTES + RULE_ENERGY * MATCH_WEAPONS,
       RULE_GRENADE_TIMING = 8, RULE_GRENADE_MATERIAL = 4,
       RULE_GRENADE_SOURCE_BYTES = RULE_GRENADE_TIMING + MATCH_GRENADE_MATERIALS * RULE_GRENADE_MATERIAL };
enum {
    Q16_ONE = 65536, WORLD_LIMIT = 1 << 28,
    /* Halo CE cyborg_mp.bipd jump velocity (0.070u/tick) & globals.matg gravity (0.00357u/tick^2). */
    MATCH_JUMP_VEL_Q16 = 4588,
    MATCH_GRAVITY_Q16 = 234,
    MATCH_TERMINAL_VEL_Q16 = -22479,
    MATCH_FALL_SAFE_Q16 = 9585,
    MATCH_CROUCH_DROP_Q16 = 17695,
    MATCH_FUEL_ROD_GRAVITY_Q16 = 192,
    MATCH_NEEDLE_EXPIRE_TICKS = 3 * MATCH_HZ,
    MATCH_DROP_TTL_TICKS = 30 * MATCH_HZ,
    MATCH_INPUT_BUF_TICKS = 5
};

static uint16_t read16(const uint8_t *data)
{
    return (uint16_t)((uint16_t)data[0] << 8 | data[1]);
}

static uint32_t read32(const uint8_t *data)
{
    return (uint32_t)data[0] << 24 | (uint32_t)data[1] << 16 |
           (uint32_t)data[2] << 8 | data[3];
}

/* 32-bit unsigned division helper for Q16 ratios; avoids 64-bit libgcc division on SH-2. */
static int32_t div_q16(int64_t num, int64_t den)
{
    bool neg = (num < 0) ^ (den < 0);
    uint64_t un = num < 0 ? (uint64_t)-num : (uint64_t)num;
    uint64_t ud = den < 0 ? (uint64_t)-den : (uint64_t)den;
    while (un > (UINT32_MAX >> 16) || ud > UINT32_MAX) {
        un >>= 1;
        ud >>= 1;
    }
    if (!ud) return neg ? -Q16_ONE : Q16_ONE;
    uint32_t q = ((uint32_t)un << 16) / (uint32_t)ud;
    if (q > (uint32_t)INT32_MAX) q = (uint32_t)INT32_MAX;
    return neg ? -(int32_t)q : (int32_t)q;
}

static unsigned scale_falloff(uint64_t rem, uint64_t total, unsigned damage)
{
    while (total > 0xffffu) {
        rem >>= 1;
        total >>= 1;
    }
    return total ? (unsigned)(((uint32_t)rem * damage) / (uint32_t)total) : 0u;
}

static uint32_t isqrt32(uint32_t value)
{
    uint32_t result = 0, bit = 1u << 30;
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

#ifndef __sh__
static bool valid_weapon(const MatchWeaponRule *weapon)
{
    if ((weapon->flags & ~15u) || !weapon->interval_ticks || !weapon->pellets ||
        weapon->pellets > 32 || weapon->rounds_per_shot > weapon->capacity ||
        weapon->initial_reserve > weapon->reserve || weapon->reload_amount > weapon->capacity ||
        weapon->reach_q16 <= 0 || weapon->reach_q16 > WORLD_LIMIT ||
        weapon->step_q16 < 0 || weapon->step_q16 > WORLD_LIMIT ||
        weapon->charged_step_q16 < 0 || weapon->charged_step_q16 > WORLD_LIMIT ||
        weapon->charged_reach_q16 < 0 || weapon->charged_reach_q16 > WORLD_LIMIT ||
        (!weapon->charge_ticks && (weapon->charged_age_q16 || weapon->charged_reach_q16)) ||
        weapon->blast_q16 < 0 || weapon->blast_q16 > WORLD_LIMIT) return false;
    if ((weapon->flags & MATCH_W_PROJECTILE) && !weapon->step_q16) return false;
    if ((weapon->flags & MATCH_W_EXPLOSIVE) && !weapon->blast_q16) return false;
    if ((weapon->flags & MATCH_W_HEAT) &&
        (!weapon->heat_limit || !weapon->cool_q16 || weapon->heat_recovery >= weapon->heat_limit)) return false;
    return !weapon->charge_ticks || weapon->charged_step_q16 > 0;
}
#endif

static bool valid_rules(const MatchRules *rules)
{
#ifdef __sh__
    return rules && rules->health_q8 && rules->shield_q8 && rules->hit_radius_q16 > 0;
#else
    unsigned i;
    if (!rules || !rules->health_q8 || !rules->shield_q8 || !rules->shield_restore_q8 ||
        rules->hit_radius_q16 <= 0 || rules->hit_radius_q16 > Q16_ONE ||
        rules->hit_half_height_q16 <= 0 || rules->hit_half_height_q16 > 2 * Q16_ONE ||
        rules->eye_to_center_q16 < 0 || rules->eye_to_center_q16 > 2 * Q16_ONE) return false;
    for (i = 0; i < MATCH_WEAPONS; ++i) if (!valid_weapon(&rules->weapons[i])) return false;
    for (i = 0; i < 2; ++i) {
        const MatchGrenadeRule *grenade = &rules->grenades[i];
        if (grenade->maximum > 8 || !grenade->fuse_ticks || grenade->fuse_ticks > 600 || grenade->step_q16 <= 0 ||
            grenade->step_q16 > Q16_ONE || grenade->blast_q16 <= 0 ||
            grenade->blast_q16 > 32 * Q16_ONE || grenade->gravity_q16 < 0 ||
            grenade->gravity_q16 > Q16_ONE || grenade->timer_mode > MATCH_GRENADE_AT_REST ||
            grenade->arming_ticks > 600 || grenade->body_material >= MATCH_GRENADE_MATERIALS ||
            grenade->shield_material >= MATCH_GRENADE_MATERIALS) return false;
    }
    return true;
#endif
}

#if defined(__sh__) && defined(__GNUC__)
__attribute__((optimize("Os")))
#endif
bool match_rules_open(const uint8_t *packet, size_t bytes, MatchRules *out)
{
    MatchRules rules = {0};
    unsigned i;
    if (!packet || !out || bytes < RULE_BASE_BYTES || read32(packet + 8) != bytes ||
        read32(packet + 12) != MATCH_HZ) return false;
    unsigned version = read32(packet + 4);
#ifdef __sh__
    if (version != 3 || bytes != RULE_ENERGY_BYTES + 2 * RULE_GRENADE_SOURCE_BYTES ||
        read32(packet) != 0x474d5233u) return false;
#else
    if (version == 1) {
        if (bytes != RULE_BASE_BYTES || read32(packet) != 0x474d5231u) return false;
    } else if (version == 2) {
        if (bytes != RULE_ENERGY_BYTES || read32(packet) != 0x474d5232u) return false;
    } else if (version != 3 || bytes != RULE_ENERGY_BYTES + 2 * RULE_GRENADE_SOURCE_BYTES ||
               read32(packet) != 0x474d5233u) return false;
#endif
    rules.health_q8 = read16(packet + 16);
    rules.shield_q8 = read16(packet + 18);
    rules.shield_delay_ticks = read16(packet + 20);
    rules.shield_restore_q8 = read16(packet + 22);
    rules.hit_radius_q16 = (int32_t)read32(packet + 24);
    rules.eye_to_center_q16 = (int32_t)read32(packet + 28);
    rules.hit_half_height_q16 = (int32_t)read32(packet + 32);
    packet += RULE_HEADER;
    for (i = 0; i < MATCH_WEAPONS; ++i, packet += RULE_WEAPON) {
        MatchWeaponRule *weapon = &rules.weapons[i];
        weapon->capacity = read16(packet);
        weapon->reserve = read16(packet + 2);
        weapon->rounds_per_shot = read16(packet + 4);
        weapon->reload_ticks = read16(packet + 6);
        weapon->interval_ticks = read16(packet + 8);
        weapon->damage_q8 = read16(packet + 10);
        weapon->melee_q8 = read16(packet + 12);
        weapon->heat_q16 = read16(packet + 14);
        weapon->cool_q16 = read16(packet + 16);
        weapon->charge_ticks = read16(packet + 18);
        weapon->heat_limit = read16(packet + 20);
        weapon->heat_recovery = read16(packet + 22);
        weapon->reload_amount = read16(packet + 24);
        weapon->initial_reserve = read16(packet + 26);
        weapon->charged_damage_q8 = read16(packet + 28);
        weapon->charged_heat_q16 = read16(packet + 30);
        weapon->spread_q16 = read16(packet + 32);
        weapon->pellets = packet[34];
        weapon->flags = packet[35];
        weapon->reach_q16 = (int32_t)read32(packet + 36);
        weapon->step_q16 = (int32_t)read32(packet + 40);
        weapon->blast_q16 = (int32_t)read32(packet + 44);
        weapon->charged_step_q16 = (int32_t)read32(packet + 48);
    }
    for (i = 0; i < 2; ++i, packet += RULE_GRENADE) {
        MatchGrenadeRule *grenade = &rules.grenades[i];
        grenade->damage_q8 = read16(packet);
        grenade->fuse_ticks = read16(packet + 2);
        grenade->step_q16 = (int32_t)read32(packet + 4);
        grenade->blast_q16 = (int32_t)read32(packet + 8);
        grenade->gravity_q16 = (int32_t)read32(packet + 12);
        grenade->maximum = packet[16];
        if (packet[17] || packet[18] || packet[19]) return false;
    }
    if (version >= 2) {
        for (i = 0; i < MATCH_WEAPONS; ++i, packet += RULE_ENERGY) {
            MatchWeaponRule *weapon = &rules.weapons[i];
            weapon->age_q16 = read16(packet);
            weapon->charged_age_q16 = read16(packet + 2);
            weapon->charged_reach_q16 = (int32_t)read32(packet + 4);
        }
    }
    if (version == 3) {
        for (i = 0; i < 2; ++i) {
            MatchGrenadeRule *grenade = &rules.grenades[i];
            grenade->arming_ticks = read16(packet);
            grenade->attached_damage_q8 = read16(packet + 2);
            grenade->timer_mode = packet[4];
            grenade->body_material = packet[5];
            grenade->shield_material = packet[6];
            if (!grenade->timer_mode || packet[7]) return false;
            packet += RULE_GRENADE_TIMING;
            for (unsigned material = 0; material < MATCH_GRENADE_MATERIALS; ++material, packet += RULE_GRENADE_MATERIAL) {
                uint16_t parallel = read16(packet);
                uint16_t perpendicular = read16(packet + 2);
                if (!(parallel & MATCH_GRENADE_RESPONSE) && (parallel || perpendicular)) return false;
                grenade->responses[material] = (MatchGrenadeResponse){parallel, perpendicular};
            }
        }
    }
    if (!valid_rules(&rules)) return false;
    *out = rules;
    return true;
}

enum { TRACKER_TICKS = 6 };

static bool is_pistol_grip(unsigned weapon)
{
    return weapon == MATCH_WEAPON_PISTOL || weapon == MATCH_WEAPON_NEEDLER ||
           weapon == MATCH_WEAPON_PLASMA_PISTOL;
}

static void actor_event(MatchActor *actor, MatchEventKind kind, unsigned weapon, uint32_t tick)
{
    unsigned pose = MATCH_NONE;
    switch (kind) {
    case MATCH_EVENT_FIRE:
    case MATCH_EVENT_CHARGED_FIRE:
        actor->tracker_motion = TRACKER_TICKS;
        if (weapon < MATCH_WEAPONS)
            pose = is_pistol_grip(weapon) ? MATCH_BODY_PISTOL_FIRE : MATCH_BODY_RIFLE_FIRE;
        break;
    case MATCH_EVENT_RELOAD:
        if (weapon < MATCH_WEAPONS)
            pose = is_pistol_grip(weapon) ? MATCH_BODY_PISTOL_RELOAD : MATCH_BODY_RIFLE_RELOAD;
        break;
    case MATCH_EVENT_MELEE:
        actor->tracker_motion = TRACKER_TICKS;
        pose = (weapon < MATCH_WEAPONS && is_pistol_grip(weapon)) ?
               MATCH_BODY_PISTOL_MELEE : MATCH_BODY_RIFLE_MELEE;
        break;
    case MATCH_EVENT_THROW:
        actor->tracker_motion = TRACKER_TICKS;
        pose = MATCH_BODY_THROW;
        break;
    case MATCH_EVENT_DEATH:
        pose = MATCH_BODY_DEATH;
        break;
    case MATCH_EVENT_MOUNT_FIRE:
        actor->tracker_motion = TRACKER_TICKS;
        break;
    default:
        break;
    }
    if (pose != MATCH_NONE) {
        actor->body_action = (uint8_t)pose;
        actor->body_action_started = tick;
    }
}

static void event_ex(MatchState *state, MatchEventKind kind, unsigned actor,
                     unsigned weapon, unsigned target, uint8_t variant,
                     const int32_t position[3], const int16_t velocity[3])
{
    if (actor < MATCH_ACTORS) actor_event(&state->actors[actor], kind, weapon, state->tick);
    MatchEvent *out = &state->events[state->event_head];
    out->sequence = ++state->sequence;
    out->kind = (uint8_t)kind;
    out->actor = (uint8_t)actor;
    out->weapon = (uint8_t)weapon;
    out->target = (uint8_t)target;
    out->variant = variant;
    for (unsigned axis = 0; axis < 3; ++axis) {
        out->position[axis] = position ? position[axis] : 0;
        out->velocity[axis] = velocity ? velocity[axis] : 0;
    }
    state->event_head = (uint8_t)((state->event_head + 1u) % MATCH_EVENTS);
    if (state->event_count < MATCH_EVENTS) ++state->event_count;
}

static void event(MatchState *state, MatchEventKind kind, unsigned actor,
                  unsigned weapon, unsigned target)
{
    event_ex(state, kind, actor, weapon, target, 0, NULL, NULL);
}

static uint32_t random_word(MatchState *state)
{
    uint32_t x = state->random;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    state->random = x;
    return x;
}

static uint64_t distance_squared(const int32_t a[3], const int32_t b[3])
{
    uint64_t result = 0;
    unsigned axis;
    for (axis = 0; axis < 3; ++axis) {
        int64_t delta = ((int64_t)a[axis] - b[axis]) >> 8;
        result += (uint64_t)(delta * delta);
    }
    return result;
}

static int32_t actor_half_height(const MatchRules *rules, const MatchActor *actor)
{
    int32_t h = rules->hit_half_height_q16;
    if (actor->crouched && h > MATCH_CROUCH_DROP_Q16) h -= MATCH_CROUCH_DROP_Q16 / 2;
    return h;
}

static void actor_center(const MatchRules *rules, const MatchActor *actor, int32_t center[3])
{
    const int32_t *eye = actor->flight.current.position;
    center[0] = eye[0];
    center[1] = eye[1];
    int32_t drop = rules->eye_to_center_q16;
    if (actor->crouched && drop > MATCH_CROUCH_DROP_Q16 / 2) drop -= MATCH_CROUCH_DROP_Q16 / 2;
    center[2] = eye[2] - drop;
}

static void follow_attachment(const MatchState *state, MatchProjectile *projectile)
{
    actor_center(state->rules, &state->actors[projectile->attached], projectile->position);
    for (unsigned i = 0; i < 3; ++i) projectile->position[i] += projectile->attachment[i];
}

static uint8_t idle_body_pose(unsigned weapon)
{
    return is_pistol_grip(weapon) ? MATCH_BODY_PISTOL_IDLE : MATCH_BODY_RIFLE_IDLE;
}

static uint8_t weapon_max_zoom(uint8_t weapon)
{
    if (weapon == MATCH_WEAPON_SNIPER_RIFLE) return 2;
    if (weapon == MATCH_WEAPON_PISTOL || weapon == MATCH_WEAPON_ROCKET) return 1;
    return 0;
}

static unsigned overlapping_actor(const MatchState *, unsigned, const int32_t [3]);

static bool spawn_actor(MatchState *state, unsigned actor_id,
                        void (*service)(void *), void *context)
{
    MatchActor *actor = &state->actors[actor_id];
    const unsigned count = state->world.spawn_count;
    uint8_t order[MATCH_MAX_SPAWNS];
    unsigned i, chosen = MATCH_MAX_SPAWNS, best = 0;
    bool teams = match_is_team(&state->config), has_friend = false;
    for (i = 0; i < MATCH_ACTORS; ++i) {
        if (i != actor_id && state->actors[i].alive && teams &&
            state->config.teams[i] == state->config.teams[actor_id]) has_friend = true;
    }
    for (i = 0; i < count; ++i) order[i] = (uint8_t)i;
    for (unsigned left = count; left > 0; --left) {
        if (service && !((count - left) & 7u)) service(context);
        /* Independent full-period 16-bit sequence leaves combat RNG untouched. */
        state->spawn_random = (uint16_t)((uint32_t)state->spawn_random * 25173u + 13849u);
        unsigned pick = ((uint32_t)state->spawn_random * left) >> 16;
        unsigned n = order[pick];
        order[pick] = order[left - 1u];
        if (state->config.mode == MATCH_CTF && state->world.spawn_teams[n] != state->config.teams[actor_id])
            continue;
        const int32_t *pos = state->world.spawns[n].position;
        unsigned rank = 2;
        bool near_friend = false;
        for (unsigned j = 0; j < MATCH_ACTORS; ++j) {
            if (j == actor_id || !state->actors[j].alive) continue;
            uint64_t distance = distance_squared(pos, state->actors[j].flight.current.position);
            if (teams && state->config.teams[j] == state->config.teams[actor_id]) {
                if (distance <= UINT64_C(1536) * 1536) near_friend = true;
            } else if (distance < UINT64_C(1280) * 1280) rank = 1;
        }
        if (rank == 2 && (!has_friend || near_friend)) rank = 3;
        if (rank <= best || overlapping_actor(state, actor_id, pos) != MATCH_NONE) continue;
        if (state->world.vehicle_context && state->world.teleport_clear &&
            !state->world.teleport_clear(state->world.context, state->world.vehicle_context, pos)) continue;
        chosen = n;
        best = rank;
        if (rank == 3) break;
    }
    if (chosen == MATCH_MAX_SPAWNS) return false;
    if (actor->deaths) {
        for (i = 0; i < MATCH_PROJECTILES; ++i) {
            MatchProjectile *p = &state->projectiles[i];
            if (!p->active || p->attached != actor_id) continue;
            follow_attachment(state, p);
            p->attached = MATCH_NONE;
        }
    }
    if (viewer_flight_initialize(&state->world.spawns[chosen], &actor->flight) != VIEWER_FLIGHT_OK) return false;
    actor->alive = 1;
    actor->tracker_motion = 0;
    actor->teleport_delay = actor->teleport_blocked = actor->telefrag_ticks = 0;
    actor->telefragged = 0;
    actor->pistol_mode_ticks = actor->pistol_mode_lock = 0;
    actor->overshield_q8 = 0;
    actor->health_q8 = state->rules->health_q8;
    actor->shield_q8 = state->rules->shield_q8;
    actor->shield_trail = state->rules->shield_q8;
    actor->shield_delay = actor->melee_delay = actor->respawn_ticks = 0;
    actor->equipped = actor->grenade = 0;
    actor->vehicle = actor->seat = MATCH_NONE;
    actor->bot_blocked = actor->bot_escape = 0;
    actor->bot_target = MATCH_NONE;
    actor->bot_seen_ticks = actor->bot_strafe_ticks = 0;
    actor->bot_detour_cd = actor->bot_muzzle_ok = actor->bot_target_los = 0;
    actor->bot_side = (actor_id & 1u) ? -1 : 1;
    actor->bot_waypoint = MATCH_MAX_SPAWNS;
    actor->bot_previous_waypoint = (uint16_t)chosen;
    actor->fire_buf = actor->melee_buf = actor->grenade_buf = actor->jump_buf = 0;
    actor->pistol_bloom_ticks = actor->hit_confirm_ticks = actor->hit_confirm_kind = 0;
    actor->vz_q16 = 0;
    actor->fall_peak_z = actor->flight.current.position[2];
    actor->jump_floor_z = actor->flight.current.position[2];
    actor->grounded = 1;
    actor->ground_probe_pending = 1;
    actor->crouched = 0;
    actor->zoom_level = 0;
    actor->camo_ticks = 0;
    actor->embedded_needles = 0;
    actor->needle_owner = MATCH_NONE;
    actor->needle_timer = 0;
    actor->shield_hit_ticks = actor->shield_pop_ticks = actor->shield_recharge_ticks = 0;
    actor->damage_dir_mask = 0;
    for (i = 0; i < 4; ++i) actor->damage_dir_ticks[i] = 0;
    actor->screen_flash_kind = MATCH_FLASH_NONE;
    actor->screen_flash_ticks = 0;
    actor->recoil_kick = actor->pump_rack_ticks = actor->bolt_ticks = 0;
    actor->reload_dip_ticks = actor->melee_lunge_ticks = actor->walk_bob_phase = 0;
    actor->reticle_state = MATCH_RETICLE_NEUTRAL;
    for (i = 0; i < 2; ++i) {
        actor->inventory[i] = (MatchInventory){ .weapon = state->config.weapons[i],
            .loaded = state->config.loaded[i], .reserve = state->config.reserve[i] };
        actor->grenades[i] = state->config.weapon_test && actor->role == MATCH_HUMAN ?
                             state->rules->grenades[i].maximum : state->config.grenades[i];
    }
    actor->body_pose = idle_body_pose(actor->inventory[0].weapon);
    actor->body_pose_started = state->tick;
    actor->body_action = MATCH_NONE;
    actor->body_action_started = state->tick;
    actor->life_kills = actor->kill_chain = 0;
    actor->last_kill_tick = 0;
    event(state, MATCH_EVENT_RESPAWN, actor_id, actor->inventory[0].weapon, MATCH_NONE);
    return true;
}

static bool bounded_position(const int32_t point[3])
{
    return point[0] >= -WORLD_LIMIT && point[0] <= WORLD_LIMIT &&
           point[1] >= -WORLD_LIMIT && point[1] <= WORLD_LIMIT &&
           point[2] >= -WORLD_LIMIT && point[2] <= WORLD_LIMIT;
}

bool match_profile_open(const uint8_t *packet, size_t bytes, MatchConfig *config,
                        int32_t *move_speed_q16)
{
    unsigned i;
    uint32_t speed;
    if (!packet || bytes != 32 || !config || !move_speed_q16 || read32(packet) != 0x47434631u ||
        read32(packet + 4) != 1 || packet[8] >= MATCH_WEAPONS ||
        (packet[9] >= MATCH_WEAPONS && packet[9] != MATCH_NONE) || packet[10] > 8 || packet[11] > 8 ||
        !read16(packet + 20) || read16(packet + 22) || read32(packet + 28)) return false;
    speed = read32(packet + 24);
    if (!speed || speed > 32 * Q16_ONE) return false;
    for (i = 0; i < 2; ++i) {
        config->weapons[i] = packet[8 + i];
        config->grenades[i] = packet[10 + i];
        config->loaded[i] = read16(packet + 12 + 2u * i);
        config->reserve[i] = read16(packet + 16 + 2u * i);
    }
    config->respawn_ticks = read16(packet + 20);
    *move_speed_q16 = (int32_t)speed;
    return true;
}

bool match_pickups_open(const uint8_t *packet, size_t bytes, MatchPickup *out,
                        uint16_t capacity, uint16_t *count)
{
    uint32_t items;
    unsigned i;
    if (!packet || bytes < 16 || !out || !count || read32(packet + 8) != bytes) return false;
    bool mode_packet = read32(packet) == UINT32_C(0x47504b32);
    if (!mode_packet && read32(packet) != UINT32_C(0x47504b31)) return false;
    if (read32(packet + 4) != (mode_packet ? 2u : 1u)) return false;
    items = read32(packet + 12);
    if (items > capacity || items > MATCH_MAX_PICKUPS || bytes != 16 + (mode_packet ? 17u : 16u) * items)
        return false;
    const uint8_t *modes = match_pickup_modes(packet);
    for (i = 0; i < items; ++i) {
        const uint8_t *row = packet + 16 + 16 * i;
        int32_t point[3] = {(int32_t)read32(row), (int32_t)read32(row + 4), (int32_t)read32(row + 8)};
        uint8_t kind = row[14];
        bool needs_duration = kind == MATCH_PICKUP_OVERSHIELD || kind == MATCH_PICKUP_CAMO;
        if (!bounded_position(point) || !match_pickup_valid_kind(kind) ||
            (needs_duration ? !row[15] : row[15]) ||
            (modes && (!modes[i] || (modes[i] & ~31u)))) return false;
    }
    for (i = 0; i < items; ++i) {
        const uint8_t *row = packet + 16 + 16 * i;
        out[i] = (MatchPickup){ .position = {(int32_t)read32(row), (int32_t)read32(row + 4), (int32_t)read32(row + 8)},
                               .respawn_ticks = read16(row + 12), .weapon = row[14], .duration_seconds = row[15] };
    }
    *count = (uint16_t)items;
    return true;
}

const uint8_t *match_pickup_modes(const uint8_t *packet)
{
    return read32(packet) == UINT32_C(0x47504b32) ? packet + 16 + 16 * read32(packet + 12) : NULL;
}

enum { OBJECTIVE_HEADER = 44, BALL_RECORD = 16, HILL_RECORD = 16, MAX_BALL_HOMES = 16,
       BALL_RESET_TICKS = 40 * MATCH_HZ };

static const uint8_t *fixed_ball_home(const MatchOddballMap *ball)
{
    const uint8_t *row = ball->rows;
    for (unsigned i = 0; i < ball->count; ++i, row += BALL_RECORD)
        if (!read16(row + 12)) return row;
    return ball->rows;
}

static void objective_position(const uint8_t *row, int32_t out[3])
{
    for (unsigned axis = 0; axis < 3; ++axis) out[axis] = (int32_t)read32(row + axis * 4);
}

static void load_hill(MatchHill *hill, const MatchKothMap *koth, unsigned index)
{
    const uint8_t *row = koth->rows + index * HILL_RECORD;
    objective_position(row, hill->position);
    unsigned radius_q8 = read16(row + 12);
    hill->radius_q16 = (int32_t)(radius_q8 ? radius_q8 << 8 : 3u * Q16_ONE);
    hill->active_hill = (uint8_t)index;
    hill->status = MATCH_HILL_EMPTY;
    hill->controller = MATCH_NONE;
    hill->move_ticks = koth->count > 1 ? MATCH_KOTH_MOVE_TICKS : 0;
}

bool match_objectives_open_koth(const uint8_t *packet, size_t bytes, MatchCtfMap *ctf,
                                MatchOddballMap *oddball, MatchKothMap *koth)
{
    MatchCtfMap map;
    MatchOddballMap ball = {0};
    MatchKothMap hill = {0};
    unsigned offset = 12;
    if (!packet || !ctf || !oddball || bytes < 36 || read32(packet + 8) != bytes) return false;
    uint32_t magic = read32(packet);
    if (magic == UINT32_C(0x4f424a32) || magic == UINT32_C(0x4f424a33)) {
        bool has_koth = magic == UINT32_C(0x4f424a33);
        if (bytes < OBJECTIVE_HEADER || read32(packet + 4) != (has_koth ? 3u : 2u)) return false;
        unsigned count = read32(packet + 12);
        unsigned damage = read16(packet + 40);
        unsigned hills = read16(packet + 42);
        if (!has_koth && hills) return false;
        if (!count || count > MAX_BALL_HOMES || hills > MATCH_KOTH_MAX_HILLS || !damage ||
            bytes != OBJECTIVE_HEADER + count * BALL_RECORD + hills * HILL_RECORD) return false;
        ball = (MatchOddballMap){packet + OBJECTIVE_HEADER, (uint16_t)damage, (uint8_t)count};
        const uint8_t *row = ball.rows;
        unsigned previous = 0;
        for (unsigned i = 0; i < count; ++i, row += BALL_RECORD) {
            int32_t point[3];
            objective_position(row, point);
            unsigned source_index = read16(row + 14);
            if (!bounded_position(point) || (i && source_index <= previous)) return false;
            previous = source_index;
        }
        if (hills) {
            hill = (MatchKothMap){packet + OBJECTIVE_HEADER + count * BALL_RECORD, (uint8_t)hills};
            row = hill.rows;
            for (unsigned i = 0; i < hills; ++i, row += HILL_RECORD) {
                int32_t point[3];
                objective_position(row, point);
                if (!bounded_position(point) || !read16(row + 12)) return false;
            }
        }
        offset = 16;
    } else if (magic != UINT32_C(0x43544631) || bytes != 36 || read32(packet + 4) != 1) {
        return false;
    }
    for (unsigned team = 0; team < 2; ++team) {
        objective_position(packet + offset + team * 12, map.home[team]);
        if (!bounded_position(map.home[team])) return false;
    }
    if (!distance_squared(map.home[0], map.home[1])) return false;
    *ctf = map;
    *oddball = ball;
    if (koth) *koth = hill;
    return true;
}

bool match_objectives_open(const uint8_t *packet, size_t bytes, MatchCtfMap *ctf, MatchOddballMap *oddball)
{
    return match_objectives_open_koth(packet, bytes, ctf, oddball, NULL);
}

bool match_ctf_open(const uint8_t *packet, size_t bytes, MatchCtfMap *out)
{
    MatchOddballMap unused;
    return match_objectives_open_koth(packet, bytes, out, &unused, NULL);
}

enum { TELEPORT_HEADER = 16, TELEPORT_RECORD = 36 };

bool match_teleporters_open(const uint8_t *packet, size_t bytes, MatchTeleporters *out)
{
    if (!packet || !out || bytes < TELEPORT_HEADER || read32(packet + 8) != bytes) return false;
    uint32_t tag = read32(packet), version = read32(packet + 4);
    bool authored = tag == UINT32_C(0x544c5032) && version == 2;
    if (!authored && (tag != UINT32_C(0x544c5031) || version != 1)) return false;
    unsigned count = read32(packet + 12), previous = 0;
    if (!count || count > 32 || bytes != TELEPORT_HEADER + count * TELEPORT_RECORD) return false;
    const uint8_t *row = packet + TELEPORT_HEADER;
    for (unsigned i = 0; i < count; ++i, row += TELEPORT_RECORD) {
        for (unsigned j = 0; j < 6; ++j) {
            int32_t value = (int32_t)read32(row + 4 * j);
            if (value < -WORLD_LIMIT || value > WORLD_LIMIT) return false;
        }
        unsigned channel = read16(row + 32);
        if (read16(row + 34)) return false;
        if (authored) {
            if (read32(row + 28)) return false;
            for (unsigned j = 0; j < i; ++j)
                if (channel == read16(packet + TELEPORT_HEADER + j * TELEPORT_RECORD + 32)) return false;
        } else if (i && channel <= previous) return false;
        previous = channel;
    }
    *out = (MatchTeleporters){packet + TELEPORT_HEADER, count, authored};
    return true;
}

bool match_start(MatchState *state, const MatchRules *rules,
                 const MatchWorld *world, const MatchConfig *config)
{
    unsigned i, humans = 0, occupied = 0;
    ViewerFlightState validated;
    volatile uint8_t *bytes = (volatile uint8_t *)state;
    if (!state || !valid_rules(rules) || !world || !config || !world->spawns ||
        !world->spawn_count || world->spawn_count > MATCH_MAX_SPAWNS || !world->move ||
        !world->blocked || (world->teleporters && !world->teleport_clear) || world->pickup_count > MATCH_MAX_PICKUPS ||
        (world->pickup_count && !world->pickups) || config->weapons[0] >= MATCH_WEAPONS ||
        (!config->time_limit_ticks && !config->score_limit) || config->score_limit > INT16_MAX ||
        !config->respawn_ticks || config->mode > MATCH_KOTH || config->team_play > 1 ||
        (config->team_play && ((config->mode != MATCH_SLAYER && config->mode != MATCH_KOTH) || config->weapon_test)))
        return false;
    if (config->mode == MATCH_ODDBALL && (config->weapon_test || !world->oddball ||
        !world->oddball->rows || !world->oddball->count || world->oddball->count > MAX_BALL_HOMES ||
        !world->oddball->melee_q8)) return false;
    if (config->mode == MATCH_KOTH && (config->weapon_test || !world->koth ||
        !world->koth->rows || !world->koth->count || world->koth->count > MATCH_KOTH_MAX_HILLS)) return false;
    for (i = 0; i < MATCH_ACTORS; ++i) {
        if (config->roles[i] > MATCH_BOT) return false;
        humans += config->roles[i] == MATCH_HUMAN;
        occupied += config->roles[i] != MATCH_INACTIVE;
    }
    if (!humans || humans > 2 || world->spawn_count < occupied) return false;
    if (match_is_team(config)) {
        unsigned teams[2] = {0};
        for (i = 0; i < MATCH_ACTORS; ++i) {
            if (config->teams[i] > 1) return false;
            if (config->roles[i] != MATCH_INACTIVE) ++teams[config->teams[i]];
        }
        if (!teams[0] || !teams[1]) return false;
        if (config->mode == MATCH_CTF) {
            unsigned starts[2] = {0};
            if (!world->ctf || !world->spawn_teams) return false;
            for (i = 0; i < world->spawn_count; ++i) {
                if (world->spawn_teams[i] > 1) return false;
                ++starts[world->spawn_teams[i]];
            }
            if (starts[0] < teams[0] || starts[1] < teams[1]) return false;
        }
    }
    for (i = 0; i < 2; ++i) {
        unsigned id = config->weapons[i];
        if (config->grenades[i] > rules->grenades[i].maximum) return false;
        if (id == MATCH_NONE && i == 1 && !config->loaded[i] && !config->reserve[i]) continue;
        if (id >= MATCH_WEAPONS || config->loaded[i] > rules->weapons[id].capacity ||
            config->reserve[i] > rules->weapons[id].reserve) return false;
    }
    for (i = 0; i < world->spawn_count; ++i) {
        if (!bounded_position(world->spawns[i].position) ||
            viewer_flight_initialize(&world->spawns[i], &validated) != VIEWER_FLIGHT_OK) return false;
    }
    bool powerup_seen = false, has_frag = false, has_plasma = false;
    for (i = 0; i < world->pickup_count; ++i) {
        uint8_t kind = world->pickups[i].weapon;
        if (!match_pickup_valid_kind(kind) || !bounded_position(world->pickups[i].position)) return false;
        if (kind == MATCH_PICKUP_FRAG) has_frag = true;
        if (kind == MATCH_PICKUP_PLASMA) has_plasma = true;
        if (match_pickup_is_powerup(kind)) {
            bool needs_duration = kind == MATCH_PICKUP_OVERSHIELD || kind == MATCH_PICKUP_CAMO;
            if (needs_duration ? !world->pickups[i].duration_seconds : world->pickups[i].duration_seconds)
                return false;
            powerup_seen = true;
        } else if (powerup_seen || world->pickups[i].duration_seconds) return false;
    }
    for (i = 0; i < sizeof(*state); ++i) bytes[i] = 0;
    state->rules = rules;
    state->world = *world;
    state->config = *config;
    state->map_has_frag = (uint8_t)has_frag;
    state->map_has_plasma = (uint8_t)has_plasma;
    state->random = config->seed ? config->seed : 1;
    state->spawn_random = (uint16_t)random_word(state);
    state->winner = MATCH_NONE;
    state->flag_release_owner[0] = state->flag_release_owner[1] = MATCH_NONE;
    if (config->mode == MATCH_CTF) {
        for (i = 0; i < 2; ++i) {
            state->flags[i].carrier = MATCH_NONE;
            for (unsigned axis = 0; axis < 3; ++axis) state->flags[i].position[axis] = world->ctf->home[i][axis];
        }
    }
    if (config->mode == MATCH_ODDBALL) {
        state->ball.carrier = MATCH_NONE;
        state->ball_release_owner = MATCH_NONE;
        state->ball_melee_started = UINT32_MAX / 2;
        objective_position(fixed_ball_home(world->oddball), state->ball.position);
    }
    if (config->mode == MATCH_KOTH) {
        load_hill(&state->hill, world->koth, 0);
    }
    for (i = 0; i < MATCH_ACTORS; ++i) {
        state->actors[i].role = config->roles[i];
        if (config->roles[i] != MATCH_INACTIVE && !spawn_actor(state, i, NULL, NULL)) {
            state->rules = NULL;
            return false;
        }
    }
    return true;
}

void match_set_paused(MatchState *state, bool paused)
{
    if (state && state->rules && state->phase != MATCH_RESULTS) {
        state->phase = paused ? MATCH_PAUSED : MATCH_RUNNING;
    }
}

static int32_t interpolate(int32_t from, int32_t to, int32_t fraction)
{
    return from + (int32_t)(((int64_t)to - from) * fraction >> 16);
}

static int32_t hit_fraction(const MatchRules *rules, const MatchActor *actor,
                            const int32_t from[3], const int32_t to[3],
                            int32_t expand_q16, int8_t *entry_normal, bool *headshot)
{
    int32_t center[3], enter = 0, exit = Q16_ONE;
    int32_t half_h = actor_half_height(rules, actor);
    unsigned axis;
    actor_center(rules, actor, center);
    for (axis = 0; axis < 3; ++axis) {
        int32_t radius = axis == 2 ? (half_h + (expand_q16 >> 1)) : (rules->hit_radius_q16 + expand_q16);
        int32_t low = center[axis] - radius, high = center[axis] + radius;
        int32_t start = from[axis], end = to[axis];
        int64_t delta = (int64_t)end - start;
        int32_t near, far;
        if ((start < low && end < low) || (start > high && end > high)) return -1;
        if (!delta) continue;
        near = div_q16((int64_t)(delta > 0 ? low : high) - start, delta);
        far = div_q16((int64_t)(delta > 0 ? high : low) - start, delta);
        if (near > exit || far < enter) return -1;
        if (near >= enter) {
            enter = near;
            if (entry_normal) *entry_normal = (int8_t)(delta > 0 ? -(int)(axis + 1u) : (int)(axis + 1u));
        }
        if (far < exit) exit = far;
    }
    if (headshot) {
        int32_t hit_z = interpolate(from[2], to[2], enter);
        *headshot = hit_z >= center[2] + (half_h >> 1);
    }
    return enter;
}

static unsigned trace_actor_radius(const MatchState *state, unsigned owner, const int32_t from[3],
                                   const int32_t to[3], int32_t expand_q16, int32_t impact[3],
                                   int8_t *entry_normal, bool *headshot)
{
    unsigned i, found = MATCH_NONE;
    int32_t best = Q16_ONE + 1;
    bool best_head = false;
    for (i = 0; i < MATCH_ACTORS; ++i) {
        const MatchActor *actor = &state->actors[i];
        int32_t fraction, hit[3];
        unsigned axis;
        if (i == owner || !actor->alive) continue;
        int8_t normal = 0;
        bool head = false;
        fraction = hit_fraction(state->rules, actor, from, to, expand_q16,
                                entry_normal ? &normal : NULL, headshot ? &head : NULL);
        if (fraction < 0 || fraction >= best) continue;
        for (axis = 0; axis < 3; ++axis) hit[axis] = interpolate(from[axis], to[axis], fraction);
        if (state->world.blocked(state->world.context, from, hit)) continue;
        best = fraction;
        found = i;
        best_head = head;
        for (axis = 0; axis < 3; ++axis) impact[axis] = hit[axis];
        if (entry_normal) *entry_normal = normal;
    }
    if (headshot) *headshot = best_head;
    return found;
}

static unsigned trace_actor_ex(const MatchState *state, unsigned owner, const int32_t from[3],
                               const int32_t to[3], int32_t impact[3], int8_t *entry_normal,
                               bool *headshot)
{
    return trace_actor_radius(state, owner, from, to, 0, impact, entry_normal, headshot);
}

static void record_damage_direction(const MatchState *state, MatchActor *victim, unsigned attacker)
{
    if (attacker >= MATCH_ACTORS) return;
    const ViewCamera *vcam = &victim->flight.current;
    const int32_t *apos = state->actors[attacker].flight.current.position;
    int64_t dx = (int64_t)apos[0] - vcam->position[0];
    int64_t dy = (int64_t)apos[1] - vcam->position[1];
    int64_t fwd = (dx * vcam->basis[6] + dy * vcam->basis[7]) >> 30;
    int64_t rgt = (dx * vcam->basis[0] + dy * vcam->basis[1]) >> 30;
    int64_t af = fwd < 0 ? -fwd : fwd;
    int64_t ar = rgt < 0 ? -rgt : rgt;
    unsigned dir;
    if (af >= ar) dir = fwd >= 0 ? 0u : 2u; /* 0=front, 2=back */
    else dir = rgt >= 0 ? 1u : 3u;          /* 1=right, 3=left */
    victim->damage_dir_mask |= (uint8_t)(1u << dir);
    victim->damage_dir_ticks[dir] = 24;
}

static MATCH_NOINLINE void drop_death_grenades(MatchState *state, const MatchActor *victim,
                                               const int32_t center[3])
{
    unsigned counts[2];
    counts[0] = victim->grenades[0] > 2u ? 2u : victim->grenades[0];
    counts[1] = victim->grenades[1] > 2u ? 2u : victim->grenades[1];
    if (!state->map_has_frag && !counts[0]) counts[0] = 1u;
    if (!state->map_has_plasma && !counts[1]) counts[1] = 1u;
    for (unsigned k = 0; k < 2; ++k) {
        if (!counts[k]) continue;
        MatchDrop *drop = &state->drops[state->drop_head];
        state->drop_head = (uint8_t)((state->drop_head + 1u) % MATCH_DROPS);
        drop->position[0] = center[0] + (k ? 12000 : -12000);
        drop->position[1] = center[1];
        drop->position[2] = center[2];
        drop->ttl = MATCH_DROP_TTL_TICKS;
        drop->kind = (uint8_t)k;
        drop->count = (uint8_t)counts[k];
        drop->active = 1;
    }
}

static void set_hit_confirm(MatchState *state, unsigned attacker, uint8_t kind, uint8_t ticks)
{
    if (attacker >= MATCH_ACTORS) return;
    MatchActor *att = &state->actors[attacker];
    if (kind >= att->hit_confirm_kind || !att->hit_confirm_ticks) {
        att->hit_confirm_kind = kind;
        att->hit_confirm_ticks = ticks;
    }
}

static void damage_actor_ex(MatchState *state, unsigned victim, unsigned attacker, unsigned amount,
                            bool blast, const int32_t impact_pos[3], bool headshot, bool emp_strip)
{
    MatchActor *actor = &state->actors[victim];
    int32_t center[3];
    if ((!amount && !emp_strip) || !actor->alive) return;
    bool opponents = attacker < MATCH_ACTORS && attacker != victim &&
                     (!match_is_team(&state->config) ||
                      state->config.teams[attacker] != state->config.teams[victim]);
    actor_center(state->rules, actor, center);
    actor->zoom_level = 0;
    actor->shield_delay = state->rules->shield_delay_ticks;
    actor->shield_recharge_ticks = 0;
    if (attacker < MATCH_ACTORS && attacker != victim)
        record_damage_direction(state, actor, attacker);

    uint16_t prev_shield = actor->shield_q8;
    uint32_t prev_over = actor->overshield_q8;
    bool had_shield = prev_shield > 0 || prev_over > 0;
    if (prev_over > 0) actor->shield_trail = state->rules->shield_q8;
    else if (prev_shield > actor->shield_trail) actor->shield_trail = prev_shield;

    if (emp_strip && had_shield) {
        actor->shield_q8 = 0;
        if (actor->overshield_q8 > state->rules->shield_q8)
            actor->overshield_q8 -= state->rules->shield_q8;
        else
            actor->overshield_q8 = 0;
    }

    if (amount && actor->overshield_q8) {
        unsigned absorbed = amount < actor->overshield_q8 ? amount : (unsigned)actor->overshield_q8;
        actor->overshield_q8 -= absorbed;
        amount -= absorbed;
    }
    if (amount && actor->shield_q8) {
        if (amount <= actor->shield_q8) {
            actor->shield_q8 = (uint16_t)(actor->shield_q8 - amount);
            amount = 0;
        } else {
            amount -= actor->shield_q8;
            actor->shield_q8 = 0;
        }
    }

    bool shield_broke = had_shield && !actor->shield_q8 && !actor->overshield_q8;
    if (had_shield) {
        actor->shield_hit_ticks = 16;
        if (shield_broke) {
            actor->shield_pop_ticks = 20;
            actor->screen_flash_kind = MATCH_FLASH_SHIELD_POP;
            actor->screen_flash_ticks = 14;
            event_ex(state, MATCH_EVENT_SHIELD_POP, victim, attacker, MATCH_NONE, 0, center, NULL);
        } else {
            actor->screen_flash_kind = MATCH_FLASH_HIT;
            actor->screen_flash_ticks = 8;
            event_ex(state, MATCH_EVENT_SHIELD_HIT, victim, attacker, prev_over > 0 ? 1u : 0u, 0, center, NULL);
        }
    }

    if (!amount) {
        if (opponents) set_hit_confirm(state, attacker, 1, 8);
        return;
    }

    /* Unshielded health hit -> emit world-space blood spray! */
    int16_t vel[3] = {0, 0, 48};
    if (attacker < MATCH_ACTORS && attacker != victim) {
        const int32_t *apos = state->actors[attacker].flight.current.position;
        int32_t dx = (center[0] - apos[0]) >> 8;
        int32_t dy = (center[1] - apos[1]) >> 8;
        int32_t ax = dx < 0 ? -dx : dx;
        int32_t ay = dy < 0 ? -dy : dy;
        int32_t m = ax > ay ? ax : ay;
        if (m > 0) {
            vel[0] = (int16_t)((dx * 96) / m);
            vel[1] = (int16_t)((dy * 96) / m);
        }
    }
    event_ex(state, MATCH_EVENT_BLOOD, victim, attacker, headshot ? 1u : 0u, 0,
             impact_pos ? impact_pos : center, vel);
    if (actor->screen_flash_ticks < 6) {
        actor->screen_flash_kind = MATCH_FLASH_HIT;
        actor->screen_flash_ticks = 8;
    }

    if (amount < actor->health_q8) {
        actor->health_q8 = (uint16_t)(actor->health_q8 - amount);
        if (opponents) set_hit_confirm(state, attacker, 1, 8);
        return;
    }
    actor->health_q8 = 0;
    actor->alive = 0;
    actor->zoom_level = 0;
    actor->vz_q16 = 0;
    actor->camo_ticks = 0;
    actor->embedded_needles = 0;
    actor->needle_timer = 0;
    actor->fire_buf = actor->melee_buf = actor->grenade_buf = actor->jump_buf = 0;
    actor->respawn_ticks = state->config.respawn_ticks;
    if (actor->deaths != UINT16_MAX) ++actor->deaths;
    drop_death_grenades(state, actor, center);
    uint8_t grunt_variant = (uint8_t)(random_word(state) % 5u);
    if (attacker == MATCH_NONE) {
        event_ex(state, MATCH_EVENT_DEATH, victim, blast, MATCH_NONE, grunt_variant, center, NULL);
        return;
    }
    if (!opponents || attacker == victim) {
        MatchActor *penalized = &state->actors[attacker];
        if (state->config.mode != MATCH_ODDBALL && state->config.mode != MATCH_KOTH &&
            penalized->score != INT16_MIN) --penalized->score;
    } else {
        MatchActor *killer = &state->actors[attacker];
        set_hit_confirm(state, attacker, 2, 14);
        if (state->config.mode != MATCH_ODDBALL && state->config.mode != MATCH_KOTH &&
            killer->score != INT16_MAX) ++killer->score;
        if (killer->alive && killer->role == MATCH_HUMAN) {
            if (state->tick - killer->last_kill_tick > 4 * MATCH_HZ) killer->kill_chain = 0;
            killer->last_kill_tick = state->tick;
            if (killer->kill_chain != UINT8_MAX) ++killer->kill_chain;
            if (killer->life_kills != UINT16_MAX) ++killer->life_kills;
            if (killer->kill_chain >= 2 && killer->kill_chain <= 4)
                event(state, MATCH_EVENT_MULTIKILL, attacker, killer->kill_chain, victim);
            if (killer->life_kills == 5 || killer->life_kills == 10)
                event(state, MATCH_EVENT_KILL_SPREE, attacker, killer->life_kills >= 10, victim);
        }
    }
    event_ex(state, MATCH_EVENT_DEATH, victim, blast, attacker, grunt_variant, center, NULL);
}

static void damage_actor(MatchState *state, unsigned victim, unsigned attacker, unsigned amount, bool blast)
{
    damage_actor_ex(state, victim, attacker, amount, blast, NULL, false, false);
}

static void holster(MatchInventory *inventory);

static void reset_flag(MatchState *state, unsigned team)
{
    MatchFlag *flag = &state->flags[team];
    flag->carrier = MATCH_NONE;
    flag->dropped = 0;
    state->flag_release_owner[team] = MATCH_NONE;
    for (unsigned axis = 0; axis < 3; ++axis) flag->position[axis] = state->world.ctf->home[team][axis];
}

static void flag_feet(const MatchState *state, unsigned actor, int32_t feet[3])
{
    actor_center(state->rules, &state->actors[actor], feet);
    feet[2] -= actor_half_height(state->rules, &state->actors[actor]);
}

static bool flag_contact(const MatchState *state, unsigned actor, const int32_t flag[3])
{
    int32_t feet[3];
    flag_feet(state, actor, feet);
    if (distance_squared(feet, flag) > UINT32_C(256) * 256) return false;
    int32_t cloth[3] = {flag[0], flag[1], flag[2] + Q16_ONE / 2};
    return !state->world.blocked(state->world.context, state->actors[actor].flight.current.position, cloth);
}

static void update_flags(MatchState *state)
{
    enum { RETURN_TICKS = 30 * MATCH_HZ };
    for (unsigned team = 0; team < 2; ++team) {
        MatchFlag *flag = &state->flags[team];
        if (flag->carrier != MATCH_NONE) {
            flag_feet(state, flag->carrier, flag->position);
            if (!state->actors[flag->carrier].alive) {
                flag->carrier = MATCH_NONE;
                flag->dropped = 1;
                flag->dropped_at = state->tick;
            }
        } else if (flag->dropped && state->tick - flag->dropped_at >= RETURN_TICKS) {
            reset_flag(state, team);
            event(state, MATCH_EVENT_FLAG_RETURNED, MATCH_NONE, team, MATCH_NONE);
        }
        unsigned released = state->flag_release_owner[team];
        if (released != MATCH_NONE &&
            (!state->actors[released].alive || !flag_contact(state, released, flag->position))) {
            state->flag_release_owner[team] = MATCH_NONE;
        }
    }
    for (unsigned i = 0; i < MATCH_ACTORS; ++i) {
        if (!state->actors[i].alive || state->actors[i].vehicle != MATCH_NONE) continue;
        unsigned team = state->config.teams[i], enemy = team ^ 1u;
        MatchFlag *own = &state->flags[team], *other = &state->flags[enemy];
        if (own->dropped && flag_contact(state, i, own->position)) {
            reset_flag(state, team);
            event(state, MATCH_EVENT_FLAG_RETURNED, i, team, MATCH_NONE);
        }
        if (other->carrier == i) {
            if (!own->dropped && own->carrier == MATCH_NONE && flag_contact(state, i, own->position)) {
                reset_flag(state, enemy);
                if (state->captures[team] != UINT16_MAX) ++state->captures[team];
                event(state, MATCH_EVENT_FLAG_CAPTURED, i, team, MATCH_NONE);
            }
        } else if (other->carrier == MATCH_NONE && state->flag_release_owner[enemy] != i &&
                   flag_contact(state, i, other->position)) {
            other->carrier = (uint8_t)i;
            other->dropped = 0;
            state->flag_release_owner[enemy] = MATCH_NONE;
            state->actors[i].zoom_level = 0;
            holster(&state->actors[i].inventory[state->actors[i].equipped]);
            event(state, MATCH_EVENT_FLAG_TAKEN, i, team, MATCH_NONE);
        }
    }
}

static void update_koth(MatchState *state)
{
    MatchHill *hill = &state->hill;
    if (state->world.koth->count > 1 && hill->move_ticks && --hill->move_ticks == 0) {
        unsigned next = (hill->active_hill + 1u) % state->world.koth->count;
        load_hill(hill, state->world.koth, next);
        event_ex(state, MATCH_EVENT_HILL_MOVED, MATCH_NONE, next, MATCH_NONE, 0, hill->position, NULL);
    }
    uint32_t radius_q8 = (uint32_t)hill->radius_q16 >> 8;
    uint64_t radius2 = (uint64_t)radius_q8 * radius_q8;
    unsigned team_mask = 0, inside_count = 0, first_actor = MATCH_NONE;
    for (unsigned i = 0; i < MATCH_ACTORS; ++i) {
        const MatchActor *actor = &state->actors[i];
        if (!actor->alive) continue;
        const int32_t *pos = actor->flight.current.position;
        int32_t dz = pos[2] - hill->position[2];
        if (dz < -2 * Q16_ONE || dz > 3 * Q16_ONE) continue;
        int64_t dx = ((int64_t)pos[0] - hill->position[0]) >> 8;
        int64_t dy = ((int64_t)pos[1] - hill->position[1]) >> 8;
        if ((uint64_t)(dx * dx + dy * dy) <= radius2) {
            team_mask |= 1u << state->config.teams[i];
            if (first_actor == MATCH_NONE) first_actor = i;
            ++inside_count;
        }
    }
    if (!inside_count) {
        hill->status = MATCH_HILL_EMPTY;
        hill->controller = MATCH_NONE;
        return;
    }
    bool teams = match_is_team(&state->config);
    if ((teams && team_mask == 3u) || (!teams && inside_count > 1u)) {
        hill->status = MATCH_HILL_CONTESTED;
        hill->controller = MATCH_NONE;
        return;
    }
    hill->status = MATCH_HILL_CONTROLLED;
    hill->controller = (uint8_t)(teams ? state->config.teams[first_actor] : first_actor);
    if (++state->hill_ticks[first_actor] == MATCH_HZ) {
        state->hill_ticks[first_actor] = 0;
        if (state->actors[first_actor].score < INT16_MAX) ++state->actors[first_actor].score;
    }
}

static void mounted_fx(MatchState *state, const int32_t position[3], unsigned layer, unsigned actor)
{
    MatchMountedFx *fx = &state->mounted_fx[state->mounted_fx_head];
    *fx = (MatchMountedFx){.tick = state->tick, .layer = (uint8_t)(layer + 1), .actor = (uint8_t)actor};
    for (unsigned i = 0; i < 3; ++i) fx->position[i] = position[i];
    state->mounted_fx_head = (state->mounted_fx_head + 1u) % MATCH_MOUNTED_FX;
}

static void explosion(MatchState *state, const MatchProjectile *projectile)
{
    unsigned i;
    uint32_t radius = (uint32_t)projectile->blast_q16 >> 8;
    uint64_t radius2 = (uint64_t)radius * radius;
    if (projectile->grenade) {
        MatchGrenadeBlast *blast = &state->grenade_blasts[state->grenade_blast_head];
        *blast = (MatchGrenadeBlast){.tick = state->tick, .grenade = projectile->grenade};
        for (i = 0; i < 3; ++i) blast->position[i] = projectile->position[i];
        state->grenade_blast_head = (state->grenade_blast_head + 1u) % MATCH_GRENADE_BLASTS;
    }
    if (projectile->weapon == MATCH_WEAPON_ROCKET || projectile->weapon == MATCH_WEAPON_FUEL_ROD)
        mounted_fx(state, projectile->position, projectile->weapon == MATCH_WEAPON_ROCKET ? MATCH_ROCKET_IMPACT : MATCH_FUEL_ROD_IMPACT,
                   projectile->owner);
    if (projectile->weapon >= MATCH_MOUNTED_PROJECTILE_BASE) {
        unsigned mount = projectile->weapon - MATCH_MOUNTED_PROJECTILE_BASE;
        if (mount < MATCH_MOUNTED_IMPACT || mount == MATCH_MOUNTED_BANSHEE_ID)
            mounted_fx(state, projectile->position,
                       mount < MATCH_MOUNTED_IMPACT ? MATCH_MOUNTED_IMPACT + mount : MATCH_MOUNTED_BANSHEE_IMPACT,
                       projectile->owner);
    }
    event_ex(state, projectile->grenade ? MATCH_EVENT_GRENADE_BLAST : MATCH_EVENT_IMPACT,
             projectile->owner, projectile->weapon, MATCH_NONE, 0, projectile->position, NULL);
    bool veh_stuck = projectile->grenade && projectile->attached_vehicle != MATCH_NONE && projectile->settled;
    if (projectile->grenade && projectile->attached != MATCH_NONE)
        damage_actor(state, projectile->attached, projectile->owner,
                     state->rules->grenades[projectile->grenade - 1u].attached_damage_q8, true);
    else if (veh_stuck) {
        unsigned admg = state->rules->grenades[projectile->grenade - 1u].attached_damage_q8;
        if (admg) {
            for (i = 0; i < MATCH_ACTORS; ++i)
                if (state->actors[i].alive && state->actors[i].vehicle == projectile->attached_vehicle)
                    damage_actor(state, i, projectile->owner, admg, true);
        }
    }
    for (i = 0; i < MATCH_ACTORS; ++i) {
        int32_t center[3];
        uint64_t distance;
        if (!state->actors[i].alive) continue;
        actor_center(state->rules, &state->actors[i], center);
        distance = distance_squared(projectile->position, center);
        bool stuck_here = (i == projectile->attached) ||
                          (veh_stuck && state->actors[i].vehicle == projectile->attached_vehicle);
        if (!stuck_here && (distance >= radius2 ||
            state->world.blocked(state->world.context, projectile->position, center))) continue;
        unsigned dmg = stuck_here ? projectile->damage_q8 :
                       scale_falloff(radius2 - distance, radius2, projectile->damage_q8);
        damage_actor(state, i, projectile->owner, dmg, true);
    }
}

static void trigger_supercombine(MatchState *state, unsigned victim, unsigned attacker)
{
    int32_t center[3];
    actor_center(state->rules, &state->actors[victim], center);
    state->actors[victim].embedded_needles = 0;
    state->actors[victim].needle_timer = 0;
    event_ex(state, MATCH_EVENT_SUPERCOMBINE, attacker, MATCH_WEAPON_NEEDLER, victim, 0, center, NULL);
    unsigned direct = (unsigned)state->rules->health_q8 + state->rules->shield_q8;
    damage_actor_ex(state, victim, attacker, direct, true, center, false, false);
    /* Splash nearby enemies within 2 world units. */
    uint64_t radius2 = UINT64_C(512) * 512;
    for (unsigned i = 0; i < MATCH_ACTORS; ++i) {
        if (i == victim || !state->actors[i].alive) continue;
        int32_t other[3];
        actor_center(state->rules, &state->actors[i], other);
        uint64_t d2 = distance_squared(center, other);
        if (d2 >= radius2 || state->world.blocked(state->world.context, center, other)) continue;
        damage_actor(state, i, attacker, scale_falloff(radius2 - d2, radius2, direct >> 1), true);
    }
}

static bool projectile_contact(const MatchWorld *world, const int32_t start[3], const int32_t end[3], int32_t hit[3])
{
    for (unsigned i = 0; i < 3; ++i) hit[i] = start[i];
    return world->projectile_contact ? world->projectile_contact(world->context, start, end, hit) :
                                      world->blocked(world->context, start, end);
}

static void charged_impact(MatchState *state, const MatchProjectile *projectile)
{
    if (projectile->weapon == MATCH_CHARGED_PROJECTILE)
        mounted_fx(state, projectile->position, MATCH_CHARGED_IMPACT, projectile->owner);
}

static void attach_grenade(const MatchState *state, MatchProjectile *p, unsigned target)
{
    int32_t center[3];
    actor_center(state->rules, &state->actors[target], center);
    for (unsigned i = 0; i < 3; ++i) p->attachment[i] = p->position[i] - center[i];
    p->attached = (uint8_t)target;
}

static bool grenade_reflect(MatchProjectile *p, const MatchGrenadeResponse *response,
                           const int32_t normal[3], bool world_contact)
{
    int64_t dot = 0;
    for (unsigned axis = 0; axis < 3; ++axis) dot += (int64_t)p->velocity[axis] * normal[axis];
    if (dot >= 0) return false;
    int32_t inward = (int32_t)(dot >> 30);
    unsigned travel = 0;
    for (unsigned axis = 0; axis < 3; ++axis) {
        int32_t normal_velocity = (int32_t)(((int64_t)inward * normal[axis]) >> 30);
        int32_t tangent_velocity = p->velocity[axis] - normal_velocity;
        int32_t reflected = (int32_t)(((int64_t)tangent_velocity * (response->perpendicular & MATCH_GRENADE_COEFFICIENT) -
                                     (int64_t)normal_velocity * (response->parallel & MATCH_GRENADE_COEFFICIENT)) >> 15);
        p->velocity[axis] = reflected;
        travel += (unsigned)(reflected < 0 ? -reflected : reflected);
    }
    /* A supported rebound smaller than the next gravity step is below the
       resolution of the discrete collision update. */
    return travel && (!world_contact || normal[2] <= 0 || travel > (unsigned)p->gravity_q16);
}

static void pulse_stuck_flash(MatchState *state, unsigned actor_id)
{
    if (actor_id < MATCH_ACTORS && state->actors[actor_id].alive) {
        state->actors[actor_id].screen_flash_kind = MATCH_FLASH_STUCK;
        state->actors[actor_id].screen_flash_ticks = 20;
    }
}

static void pulse_vehicle_stuck(MatchState *state, unsigned vehicle_idx)
{
    for (unsigned i = 0; i < MATCH_ACTORS; ++i)
        if (state->actors[i].alive && state->actors[i].vehicle == vehicle_idx)
            pulse_stuck_flash(state, i);
}

static MATCH_NOINLINE void on_grenade_stick(MatchState *state, MatchProjectile *p,
                                            unsigned target, unsigned vehicle_idx)
{
    if (target != MATCH_NONE) {
        attach_grenade(state, p, target);
        p->attached_vehicle = MATCH_NONE;
        pulse_stuck_flash(state, target);
    } else if (vehicle_idx != MATCH_NONE) {
        p->attached = MATCH_NONE;
        p->attached_vehicle = (uint8_t)vehicle_idx;
        pulse_vehicle_stuck(state, vehicle_idx);
    }
    p->settled = 1;
    if (p->owner < MATCH_ACTORS && p->owner != target)
        set_hit_confirm(state, p->owner, 3, 12);
    event_ex(state, MATCH_EVENT_GRENADE_STICK, p->owner, p->grenade ? p->grenade - 1u : 1u,
             target, 0, p->position, NULL);
}

static void grenade_response(MatchState *state, MatchProjectile *p, const MatchGrenadeRule *rule,
                             unsigned target, int8_t entry_normal, MatchGrenadeContact *contact)
{
    if (target != MATCH_NONE) {
        contact->material = state->actors[target].shield_q8 || state->actors[target].overshield_q8 ?
                            rule->shield_material : rule->body_material;
        if (entry_normal) {
            unsigned axis = (unsigned)(entry_normal < 0 ? -entry_normal : entry_normal) - 1u;
            contact->normal_q30[axis] = entry_normal < 0 ? -INT32_C(1073741824) : INT32_C(1073741824);
        }
    }
    const MatchGrenadeResponse *response = contact->material < MATCH_GRENADE_MATERIALS ?
                                           &rule->responses[contact->material] : NULL;
    if (response && target != MATCH_NONE && (response->perpendicular & MATCH_GRENADE_RESPONSE)) {
        on_grenade_stick(state, p, target, MATCH_NONE);
    } else if (response && (response->parallel & MATCH_GRENADE_RESPONSE) &&
               grenade_reflect(p, response, contact->normal_q30, target == MATCH_NONE)) {
        if (entry_normal) {
            unsigned axis = (unsigned)(entry_normal < 0 ? -entry_normal : entry_normal) - 1u;
            p->position[axis] += entry_normal < 0 ? -1 : 1;
        }
    } else {
        p->settled = 1;
    }
    if (!p->remaining_ticks && (p->settled || rule->timer_mode == MATCH_GRENADE_FIRST_BOUNCE))
        p->remaining_ticks = (uint16_t)(rule->fuse_ticks + 1u);
}

static void steer_homing(const MatchState *state, MatchProjectile *p, unsigned keep_shift)
{
    uint64_t best = UINT64_C(4096) * 4096; /* 16 world units squared in Q8 */
    int32_t goal[3] = {0};
    bool found = false;
    bool teams = match_is_team(&state->config);
    int32_t v6[3] = {p->velocity[0] >> 6, p->velocity[1] >> 6, p->velocity[2] >> 6};
    uint32_t speed2 = (uint32_t)(v6[0] * v6[0] + v6[1] * v6[1] + v6[2] * v6[2]);
    uint32_t speed = isqrt32(speed2);
    if (!speed) return;
    for (unsigned i = 0; i < MATCH_ACTORS; ++i) {
        const MatchActor *actor = &state->actors[i];
        if (i == p->owner || !actor->alive) continue;
        if (teams && p->owner < MATCH_ACTORS && state->config.teams[i] == state->config.teams[p->owner]) continue;
        if (actor->camo_ticks && !actor->tracker_motion) continue;
        int32_t center[3];
        actor_center(state->rules, actor, center);
        uint64_t d2 = distance_squared(p->position, center);
        if (d2 >= best || !d2) continue;
        int64_t dot = 0;
        for (unsigned axis = 0; axis < 3; ++axis)
            dot += (int64_t)((center[axis] - p->position[axis]) >> 8) * v6[axis];
        /* Require ~30-degree forward tracking cone: cos(30 deg)^2 = 3/4 -> 4*dot^2 >= 3*d2*speed^2. */
        if (dot <= 0 || (uint64_t)dot * (uint64_t)dot * 4u < d2 * (uint64_t)speed2 * 3u) continue;
        if (state->world.blocked(state->world.context, p->position, center)) continue;
        best = d2;
        for (unsigned axis = 0; axis < 3; ++axis) goal[axis] = center[axis] - p->position[axis];
        found = true;
    }
    if (!found) return;
    uint32_t dist = isqrt32((uint32_t)(best > UINT32_MAX ? UINT32_MAX : best));
    if (!dist) return;
    int32_t nominal_q16 = p->weapon == MATCH_WEAPON_NEEDLER
                          ? state->rules->weapons[MATCH_WEAPON_NEEDLER].step_q16
                          : p->weapon == MATCH_CHARGED_PROJECTILE
                          ? state->rules->weapons[MATCH_WEAPON_PLASMA_PISTOL].charged_step_q16 : 0;
    uint32_t target_speed = nominal_q16 > 64 ? (uint32_t)(nominal_q16 >> 6) : speed;
    int32_t blended[3];
    for (unsigned axis = 0; axis < 3; ++axis) {
        int32_t g8 = goal[axis] >> 8;
        int32_t desired = ((g8 * (int32_t)target_speed) / (int32_t)dist) << 6;
        blended[axis] = (int32_t)(((int64_t)p->velocity[axis] * ((1 << keep_shift) - 1) + desired) >> keep_shift);
    }
    /* Preserve projectile speed magnitude while curving (pure 32-bit math). */
    int32_t b6[3] = {blended[0] >> 6, blended[1] >> 6, blended[2] >> 6};
    uint32_t blen = isqrt32((uint32_t)(b6[0] * b6[0] + b6[1] * b6[1] + b6[2] * b6[2]));
    if (blen && target_speed) {
        for (unsigned axis = 0; axis < 3; ++axis)
            p->velocity[axis] = ((b6[axis] * (int32_t)target_speed) / (int32_t)blen) << 6;
    } else {
        for (unsigned axis = 0; axis < 3; ++axis) p->velocity[axis] = blended[axis];
    }
}

static int32_t dist_q16(const int32_t a[3], const int32_t b[3])
{
    uint64_t d2 = distance_squared(a, b);
    return (int32_t)(isqrt32((uint32_t)(d2 > UINT32_MAX ? UINT32_MAX : d2)) << 8);
}

static MATCH_NOINLINE void projectile_follow_attached(MatchState *state, MatchProjectile *p)
{
    if (p->attached != MATCH_NONE) {
        follow_attachment(state, p);
        if (!state->actors[p->attached].alive) p->attached = MATCH_NONE;
        else if ((state->tick % 12u) == 0u) pulse_stuck_flash(state, p->attached);
    } else if (p->settled && p->attached_vehicle != MATCH_NONE) {
        void *vctx = state->world.vehicle_context ? state->world.vehicle_context : state->world.context;
        int32_t vpos[3];
        if (state->world.vehicle_pos && state->world.vehicle_pos(vctx, p->attached_vehicle, vpos)) {
            for (unsigned axis = 0; axis < 3; ++axis) p->position[axis] = vpos[axis] + p->attachment[axis];
            if ((state->tick % 12u) == 0u) pulse_vehicle_stuck(state, p->attached_vehicle);
        } else {
            p->attached_vehicle = MATCH_NONE;
        }
    }
}

static MATCH_NOINLINE bool projectile_try_vehicle_stick(MatchState *state, MatchProjectile *p,
                                                      const MatchGrenadeRule *rule, const int32_t next[3])
{
    if (p->grenade != 2 || !state->world.vehicle_hit) return false;
    void *vctx = state->world.vehicle_context ? state->world.vehicle_context : state->world.context;
    int32_t hit_pos[3], vpos[3];
    int vhit = state->world.vehicle_hit(vctx, p->position, next, hit_pos);
    if (vhit < 0 ||
        (p->owner < MATCH_ACTORS && state->actors[p->owner].vehicle == (unsigned)vhit) ||
        state->world.blocked(state->world.context, p->position, hit_pos)) return false;
    bool have_pos = state->world.vehicle_pos && state->world.vehicle_pos(vctx, (unsigned)vhit, vpos);
    for (unsigned axis = 0; axis < 3; ++axis) {
        p->position[axis] = hit_pos[axis];
        p->attachment[axis] = have_pos ? hit_pos[axis] - vpos[axis] : 0;
    }
    on_grenade_stick(state, p, MATCH_NONE, (unsigned)vhit);
    if (!p->remaining_ticks && rule) p->remaining_ticks = (uint16_t)(rule->fuse_ticks + 1u);
    return true;
}

static MATCH_NOINLINE void projectiles_step(MatchState *state)
{
    unsigned i;
    for (i = 0; i < MATCH_PROJECTILES; ++i) {
        MatchProjectile *p = &state->projectiles[i];
        unsigned axis;
        if (!p->active) continue;
        const MatchGrenadeRule *rule = p->grenade ? &state->rules->grenades[p->grenade - 1u] : NULL;
        bool source_grenade = rule && rule->timer_mode != MATCH_GRENADE_LEGACY;
        if (source_grenade) {
            if (p->age_ticks < rule->arming_ticks) ++p->age_ticks;
        } else if (p->age_ticks < UINT16_MAX) {
            ++p->age_ticks;
        }
        if (p->attached != MATCH_NONE || (p->settled && p->attached_vehicle != MATCH_NONE))
            projectile_follow_attached(state, p);
        if (!p->settled) {
            if (!p->grenade && (p->age_ticks <= 1u || (((state->tick + i) & 1u) == 0u))) {
                if (p->weapon == MATCH_WEAPON_NEEDLER) steer_homing(state, p, 2);
                else if (p->weapon == MATCH_CHARGED_PROJECTILE) steer_homing(state, p, 3);
            }
            MatchGrenadeContact contact = {.material = UINT8_MAX};
            int32_t next[3];
            int8_t entry_normal = 0;
            for (axis = 0; axis < 3; ++axis) next[axis] = p->position[axis] + p->velocity[axis];
            if (!bounded_position(next)) {
                p->active = 0;
                continue;
            }
            int32_t expand = p->grenade == 2 ? (state->rules->hit_radius_q16 * 3) / 5 : 0;
            unsigned target = trace_actor_radius(state, p->owner, p->position, next, expand,
                                                 contact.position, source_grenade ? &entry_normal : NULL, NULL);
            if (target == MATCH_NONE && projectile_try_vehicle_stick(state, p, rule, next)) {
                /* Attached to vehicle; fall through to fuse countdown. */
            } else {
                bool hit = target != MATCH_NONE;
                if (!hit) {
                    if (source_grenade && state->world.grenade_contact) {
                        for (axis = 0; axis < 3; ++axis) contact.position[axis] = p->position[axis];
                        hit = state->world.grenade_contact(state->world.context, p->position, next, &contact);
                    } else {
                        hit = projectile_contact(&state->world, p->position, next, contact.position);
                    }
                }
                if (hit) {
                    for (axis = 0; axis < 3; ++axis) p->position[axis] = contact.position[axis];
                    if (source_grenade) {
                        grenade_response(state, p, rule, target, entry_normal, &contact);
                    } else if (rule) {
                        p->settled = 1;
                        p->remaining_ticks = (uint16_t)(rule->fuse_ticks + 1u);
                        if (p->grenade == 2 && target != MATCH_NONE) on_grenade_stick(state, p, target, MATCH_NONE);
                    } else {
                        if (target == MATCH_NONE || !p->blast_q16) charged_impact(state, p);
                        if (target != MATCH_NONE && !p->blast_q16) {
                            if (p->weapon == MATCH_WEAPON_NEEDLER) {
                                MatchActor *vic = &state->actors[target];
                                if ((unsigned)vic->embedded_needles + 1u >= MATCH_NEEDLE_SUPERCOMBINE) {
                                    trigger_supercombine(state, target, p->owner);
                                } else {
                                    unsigned stick_dmg = p->damage_q8 ? p->damage_q8 : (state->rules->shield_q8 >> 5);
                                    damage_actor_ex(state, target, p->owner, stick_dmg, false,
                                                    contact.position, false, false);
                                    event_ex(state, MATCH_EVENT_IMPACT, p->owner, p->weapon, target, 0,
                                             contact.position, NULL);
                                    if (vic->alive) {
                                        ++vic->embedded_needles;
                                        vic->needle_timer = MATCH_NEEDLE_EXPIRE_TICKS;
                                        vic->needle_owner = p->owner;
                                    }
                                }
                                p->active = 0;
                                continue;
                            }
                            bool emp = p->weapon == MATCH_CHARGED_PROJECTILE;
                            damage_actor_ex(state, target, p->owner, p->damage_q8, false,
                                            contact.position, false, emp);
                            event_ex(state, MATCH_EVENT_IMPACT, p->owner, p->weapon, target, 0, contact.position, NULL);
                            p->active = 0;
                            continue;
                        }
                        if (target == MATCH_NONE && !p->blast_q16 && p->weapon == MATCH_WEAPON_NEEDLER)
                            event_ex(state, MATCH_EVENT_IMPACT, p->owner, p->weapon, MATCH_NONE, 0,
                                     contact.position, NULL);
                        p->remaining_ticks = 1;
                    }
                } else {
                    for (axis = 0; axis < 3; ++axis) p->position[axis] = next[axis];
                    if (source_grenade || p->velocity[2] > -Q16_ONE) p->velocity[2] -= p->gravity_q16;
                }
            }
        }
        if (!p->remaining_ticks ||
            (source_grenade && p->remaining_ticks == 1 && p->age_ticks < rule->arming_ticks)) continue;
        if (--p->remaining_ticks == 0) {
            if (p->blast_q16) explosion(state, p);
            p->active = 0;
        }
    }
}

static MatchProjectile *free_projectile(MatchState *state)
{
    unsigned i;
    for (i = 0; i < MATCH_PROJECTILES; ++i) {
        if (!state->projectiles[i].active) return &state->projectiles[i];
    }
    return NULL;
}

static void launch(MatchProjectile *p, const ViewCamera *camera, unsigned owner,
                   unsigned weapon, int32_t step, int32_t blast, uint16_t damage,
                   uint16_t duration, unsigned grenade, int32_t gravity)
{
    unsigned axis;
    *p = (MatchProjectile){ .owner = (uint8_t)owner, .weapon = (uint8_t)weapon,
        .attached = MATCH_NONE, .attached_vehicle = MATCH_NONE, .active = 1,
        .grenade = (uint8_t)grenade, .gravity_q16 = gravity, .blast_q16 = blast,
        .damage_q8 = damage, .remaining_ticks = duration };
    for (axis = 0; axis < 3; ++axis) {
        p->position[axis] = camera->position[axis];
        p->velocity[axis] = (int32_t)(((int64_t)camera->basis[6 + axis] * step) >> 30);
    }
}

static unsigned trace_forward_ex(MatchState *state, unsigned owner, const ViewCamera *camera,
                                 int32_t length, uint16_t spread, unsigned tracer,
                                 int32_t impact_out[3], bool *headshot_out)
{
    int32_t side = 0, vertical = 0, end[3], impact[3] = {0};
    unsigned axis;
    if (spread) {
        uint32_t noise = random_word(state);
        side = (((int32_t)(noise & 255u) - 128) * spread) >> 7;
        vertical = (((int32_t)((noise >> 8) & 255u) - 128) * spread) >> 7;
    }
    for (axis = 0; axis < 3; ++axis) {
        int64_t vector = camera->basis[6 + axis] +
            (((int64_t)camera->basis[axis] * side + (int64_t)camera->basis[3 + axis] * vertical) >> 16);
        end[axis] = camera->position[axis] + (int32_t)((vector * length) >> 30);
    }
    unsigned target = trace_actor_ex(state, owner, camera->position, end, impact, NULL, headshot_out);
    bool wall_hit = false;
    if (target == MATCH_NONE && tracer < MATCH_TRACER_KINDS) {
        wall_hit = projectile_contact(&state->world, camera->position, end, impact);
        if (!wall_hit) for (axis = 0; axis < 3; ++axis) impact[axis] = end[axis];
    }
    if (impact_out) {
        for (axis = 0; axis < 3; ++axis)
            impact_out[axis] = (target != MATCH_NONE || wall_hit) ? impact[axis] : 0;
    }
    if (tracer < MATCH_TRACER_KINDS && state->world.tracers && state->world.tracers[tracer].ticks) {
        const MatchTracerRule *rule = &state->world.tracers[tracer];
        MatchTracer *trail = &state->tracers[state->tracer_head];
        *trail = (MatchTracer){.tick = state->tick, .kind = (uint8_t)(tracer + 1u)};
        int32_t cap[3];
        int32_t span = rule->length_q16 < length ? div_q16(rule->length_q16, length) : Q16_ONE;
        for (axis = 0; axis < 3; ++axis) {
            cap[axis] = interpolate(camera->position[axis], end[axis], span);
            trail->start[axis] = camera->position[axis] + (int32_t)((
                (int64_t)camera->basis[6 + axis] * rule->origin[0] -
                (int64_t)camera->basis[axis] * rule->origin[1] +
                (int64_t)camera->basis[3 + axis] * rule->origin[2]) >> 30);
        }
        const int32_t *tip = distance_squared(camera->position, impact) < distance_squared(camera->position, cap) ? impact : cap;
        for (axis = 0; axis < 3; ++axis) trail->end[axis] = tip[axis];
        state->tracer_head = (uint8_t)((state->tracer_head + 1u) % MATCH_TRACERS);
    }
    (void)wall_hit;
    return target;
}

static bool fire_mount(MatchState *state, unsigned actor, uint8_t mount, const ViewCamera *shot,
                       uint16_t damage_q8, int32_t reach_q16, int32_t step_q16,
                       int32_t blast_q16, int32_t gravity_q16)
{
    unsigned target = MATCH_NONE;
    if (!state || !state->rules || state->phase != MATCH_RUNNING || actor >= MATCH_ACTORS ||
        !state->actors[actor].alive || !shot || !bounded_position(shot->position) ||
        !damage_q8 || reach_q16 <= 0 || reach_q16 > WORLD_LIMIT ||
        step_q16 < 0 || step_q16 > WORLD_LIMIT || blast_q16 < 0 || blast_q16 > WORLD_LIMIT ||
        gravity_q16 < 0 || gravity_q16 > Q16_ONE || ((blast_q16 || gravity_q16) && !step_q16)) return false;
    const ViewCamera *aim = &state->actors[actor].flight.current;
    if (shot != aim && state->world.blocked(state->world.context, aim->position, shot->position)) {
        event(state, MATCH_EVENT_MOUNT_FIRE, actor, mount, MATCH_NONE);
        return true;
    }
    if (step_q16) {
        MatchProjectile *projectile = free_projectile(state);
        int32_t duration = (reach_q16 + step_q16 - 1) / step_q16;
        if (!projectile) return false;
        if (duration > UINT16_MAX) duration = UINT16_MAX;
        launch(projectile, shot, actor, MATCH_MOUNTED_PROJECTILE_BASE + mount, step_q16,
               blast_q16, damage_q8, (uint16_t)duration, 0, gravity_q16);
    } else {
        int32_t hit[3];
        unsigned mtracer = (mount == MATCH_MOUNTED_SCORPION_ID || mount == 0u) ? MATCH_TRACER_SCORPION : MATCH_TRACER_ASSAULT_RIFLE;
        target = trace_forward_ex(state, actor, shot, reach_q16, 0, mtracer, hit, NULL);
        if (target != MATCH_NONE) {
            damage_actor_ex(state, target, actor, damage_q8, false, hit, false, false);
        } else if (hit[0] || hit[1] || hit[2]) {
            event_ex(state, MATCH_EVENT_IMPACT, actor, MATCH_MOUNTED_PROJECTILE_BASE + mount,
                     MATCH_NONE, 0, hit, NULL);
        }
    }
    unsigned layer = mount < MATCH_MOUNTED_IMPACT ? mount :
                     MATCH_MOUNTED_SCORPION_SECONDARY + mount - MATCH_MOUNTED_SCORPION_ID;
    mounted_fx(state, shot->position, layer, actor);
    event(state, MATCH_EVENT_MOUNT_FIRE, actor, mount, target);
    return true;
}

bool match_mounted_fire(MatchState *state, unsigned actor, uint8_t vehicle_kind, const ViewCamera *shot,
                        uint16_t damage_q8, int32_t reach_q16, int32_t step_q16, int32_t blast_q16)
{
    return vehicle_kind < MATCH_MOUNTED_IMPACT &&
           fire_mount(state, actor, vehicle_kind, shot, damage_q8, reach_q16, step_q16, blast_q16, 0);
}

bool match_mounted_fire_secondary(MatchState *state, unsigned actor, uint8_t mount, const ViewCamera *shot,
                                  uint16_t damage_q8, int32_t reach_q16, int32_t step_q16,
                                  int32_t blast_q16, int32_t gravity_q16)
{
    return (mount == MATCH_MOUNTED_SCORPION_ID || mount == MATCH_MOUNTED_BANSHEE_ID) &&
           fire_mount(state, actor, mount, shot, damage_q8, reach_q16, step_q16, blast_q16, gravity_q16);
}

static void reload(MatchState *state, MatchInventory *inventory, unsigned actor_id)
{
    const MatchWeaponRule *weapon = &state->rules->weapons[inventory->weapon];
    if (inventory->reload || !weapon->reload_amount || !inventory->reserve ||
        inventory->loaded >= weapon->capacity) return;
    inventory->reload = weapon->reload_ticks ? weapon->reload_ticks : 1;
    inventory->chamber_wait = 0;
    inventory->pose_action = inventory->loaded ? MATCH_POSE_RELOAD_FULL : MATCH_POSE_RELOAD_EMPTY;
    inventory->pose_started = state->tick;
    state->actors[actor_id].zoom_level = 0;
    state->actors[actor_id].reload_dip_ticks = (uint8_t)(inventory->reload > 30 ? 30 : inventory->reload);
    event(state, MATCH_EVENT_RELOAD, actor_id, inventory->weapon, inventory->loaded == 0);
}

static void inventory_tick(MatchState *state, unsigned actor_id, MatchInventory *inventory, bool equipped)
{
    const MatchWeaponRule *weapon;
    if (inventory->weapon == MATCH_NONE) return;
    weapon = &state->rules->weapons[inventory->weapon];
    if (inventory->cooldown) --inventory->cooldown;
    if (inventory->chamber_wait && --inventory->chamber_wait == 0 && equipped) {
        state->actors[actor_id].pump_rack_ticks = 8;
        event(state, MATCH_EVENT_PUMP_RACK, actor_id, inventory->weapon, MATCH_NONE);
    }
    if (inventory->reload && --inventory->reload == 0) {
        unsigned rounds = weapon->capacity - inventory->loaded;
        if (rounds > weapon->reload_amount) rounds = weapon->reload_amount;
        if (rounds > inventory->reserve) rounds = inventory->reserve;
        inventory->loaded = (uint16_t)(inventory->loaded + rounds);
        inventory->reserve = (uint16_t)(inventory->reserve - rounds);
        /* Shell-by-shell continuation for Shotgun until magazine full or interrupted by fire. */
        if (equipped && inventory->weapon == MATCH_WEAPON_SHOTGUN &&
            weapon->reload_amount == 1 && inventory->loaded < weapon->capacity && inventory->reserve) {
            inventory->reload = weapon->reload_ticks ? weapon->reload_ticks : 1;
            inventory->pose_action = MATCH_POSE_RELOAD_FULL;
            inventory->pose_started = state->tick;
            state->actors[actor_id].reload_dip_ticks = (uint8_t)(inventory->reload > 20 ? 20 : inventory->reload);
            event(state, MATCH_EVENT_RELOAD, actor_id, inventory->weapon, 0);
        }
    }
    inventory->heat = inventory->heat > weapon->cool_q16 ?
        (uint16_t)(inventory->heat - weapon->cool_q16) : 0;
    if (inventory->overheated && inventory->heat <= weapon->heat_recovery) inventory->overheated = 0;
}

static unsigned apply_headshot_bonus(unsigned weapon_id, unsigned base_damage, bool headshot,
                                     const MatchActor *victim)
{
    if (!headshot) return base_damage;
    if (weapon_id == MATCH_WEAPON_SNIPER_RIFLE) return base_damage * 3u;
    if (weapon_id == MATCH_WEAPON_PISTOL) {
        if (!victim->shield_q8 && !victim->overshield_q8) return (base_damage * 5u) >> 1;
        return base_damage + (base_damage >> 2);
    }
    if (!victim->shield_q8 && !victim->overshield_q8) return base_damage + (base_damage >> 2);
    return base_damage;
}

static MATCH_NOINLINE unsigned aim_assist_target(const MatchState *state, unsigned owner,
                                                 const ViewCamera *cam, int32_t reach_q16,
                                                 int32_t aim_point[3])
{
    if (owner >= MATCH_ACTORS || state->actors[owner].role != MATCH_HUMAN) return MATCH_NONE;
    bool teams = match_is_team(&state->config);
    unsigned best_id = MATCH_NONE;
    uint32_t best_err = UINT32_MAX;
    for (unsigned i = 0; i < MATCH_ACTORS; ++i) {
        const MatchActor *other = &state->actors[i];
        if (i == owner || !other->alive) continue;
        if (teams && state->config.teams[i] == state->config.teams[owner]) continue;
        int32_t center[3];
        actor_center(state->rules, other, center);
        int32_t half_h = actor_half_height(state->rules, other);
        int32_t dx = center[0] - cam->position[0];
        int32_t dy = center[1] - cam->position[1];
        int32_t dz = center[2] - cam->position[2];
        int32_t fwd = (int32_t)(((int64_t)dx * cam->basis[6] + (int64_t)dy * cam->basis[7] +
                                 (int64_t)dz * cam->basis[8]) >> 30);
        if (fwd <= 0 || fwd > reach_q16) continue;
        if (other->camo_ticks && !other->tracker_motion && fwd > 5 * Q16_ONE) continue;
        int32_t right = (int32_t)(((int64_t)dx * cam->basis[0] + (int64_t)dy * cam->basis[1] +
                                   (int64_t)dz * cam->basis[2]) >> 30);
        int32_t up = (int32_t)(((int64_t)dx * cam->basis[3] + (int64_t)dy * cam->basis[4] +
                                (int64_t)dz * cam->basis[5]) >> 30);
        int32_t ar = right < 0 ? -right : right;
        int32_t au = up < 0 ? -up : up;
        int32_t max_r = fwd / 20;
        if (max_r < state->rules->hit_radius_q16) max_r = state->rules->hit_radius_q16;
        int32_t max_u = fwd / 14;
        if (max_u < half_h) max_u = half_h;
        if (ar > max_r || au > max_u) continue;
        /* Preserve headshots when aiming near head height; otherwise assist toward torso. */
        int32_t ray_z = cam->position[2] + (int32_t)(((int64_t)cam->basis[8] * fwd) >> 30);
        int32_t pt[3] = {center[0], center[1], center[2]};
        if (ray_z >= center[2] + (half_h >> 1)) {
            int32_t head_z = center[2] + ((half_h * 3) >> 2);
            if (head_z > center[2] + half_h - 512) head_z = center[2] + half_h - 512;
            pt[2] = head_z;
        }
        uint32_t err = (uint32_t)div_q16((int64_t)ar + au, fwd);
        if (err >= best_err) continue;
        if (state->world.blocked(state->world.context, cam->position, pt)) continue;
        best_err = err;
        best_id = i;
        if (aim_point) {
            for (unsigned a = 0; a < 3; ++a) aim_point[a] = pt[a];
        }
    }
    return best_id;
}

static MATCH_NOINLINE void aim_camera_toward(const ViewCamera *base, const int32_t target_pt[3],
                                             ViewCamera *out)
{
    *out = *base;
    int32_t d8[3];
    uint32_t sum2 = 0;
    for (unsigned axis = 0; axis < 3; ++axis) {
        int32_t v = (target_pt[axis] - base->position[axis]) >> 8;
        if (v > 32767) v = 32767;
        if (v < -32767) v = -32767;
        d8[axis] = v;
        sum2 += (uint32_t)(v * v);
    }
    uint32_t len = isqrt32(sum2);
    if (!len) return;
    for (unsigned axis = 0; axis < 3; ++axis)
        out->basis[6 + axis] = div_q16(d8[axis], (int64_t)len) * 16384;
}

static bool fire(MatchState *state, unsigned actor_id, MatchInventory *inventory, bool charged)
{
    const MatchWeaponRule *weapon = &state->rules->weapons[inventory->weapon];
    MatchActor *actor = &state->actors[actor_id];
    MatchProjectile *p = NULL;
    unsigned i;
    /* Shotgun shell-by-shell reload is fire-interruptible when at least 1 shell is loaded! */
    if (inventory->reload) {
        if (inventory->weapon == MATCH_WEAPON_SHOTGUN && inventory->loaded >= weapon->rounds_per_shot) {
            inventory->reload = 0;
            actor->reload_dip_ticks = 0;
        } else return false;
    }
    if (inventory->cooldown || inventory->overheated || inventory->age == UINT16_MAX) return false;
    if (inventory->loaded < weapon->rounds_per_shot) {
        reload(state, inventory, actor_id);
        return true;
    }
    if (weapon->flags & MATCH_W_PROJECTILE) {
        p = free_projectile(state);
        /* Never starve the Flamethrower nozzle stream when pool fills: recycle oldest flame puff. */
        if (!p && inventory->weapon == MATCH_WEAPON_FLAMETHROWER) {
            unsigned oldest_age = 0;
            for (i = 0; i < MATCH_PROJECTILES; ++i) {
                MatchProjectile *cand = &state->projectiles[i];
                if (cand->active && !cand->grenade && cand->weapon == MATCH_WEAPON_FLAMETHROWER &&
                    (!p || cand->age_ticks >= oldest_age)) {
                    p = cand;
                    oldest_age = cand->age_ticks;
                }
            }
        }
        if (!p) return false;
    }
    inventory->loaded = (uint16_t)(inventory->loaded - weapon->rounds_per_shot);
    unsigned age = inventory->age + (charged ? weapon->charged_age_q16 : weapon->age_q16);
    inventory->age = (uint16_t)(age > UINT16_MAX ? UINT16_MAX : age);
    inventory->cooldown = weapon->interval_ticks;
    inventory->pose_action = charged ? MATCH_POSE_CHARGED : MATCH_POSE_FIRE;
    inventory->pose_started = state->tick;
    inventory->shot_started = state->tick;
    inventory->shot_variant = (uint8_t)(inventory->weapon == MATCH_WEAPON_PLASMA_RIFLE ?
                                        inventory->fired && !inventory->shot_variant : charged);
    inventory->fired = 1;
    /* 1P visual recoil kick, shotgun pump timer, sniper bolt timer. */
    actor->recoil_kick = (uint8_t)(inventory->weapon == MATCH_WEAPON_ROCKET ||
                                   inventory->weapon == MATCH_WEAPON_SHOTGUN ||
                                   inventory->weapon == MATCH_WEAPON_SNIPER_RIFLE ? 12 :
                                   charged ? 10 : 5);
    if (inventory->weapon == MATCH_WEAPON_SHOTGUN && inventory->loaded > 0) {
        inventory->chamber_wait = (uint8_t)(weapon->interval_ticks > 6 ? 6 : 2);
    } else if (inventory->weapon == MATCH_WEAPON_SNIPER_RIFLE) {
        actor->bolt_ticks = (uint8_t)(weapon->interval_ticks > 20 ? 20 : weapon->interval_ticks);
    }
    if (weapon->flags & MATCH_W_HEAT) {
        unsigned heat = inventory->heat + (charged ? weapon->charged_heat_q16 : weapon->heat_q16);
        if (heat >= weapon->heat_limit) {
            heat = weapon->heat_limit;
            inventory->overheated = 1;
            if (!charged) inventory->pose_action = MATCH_POSE_OVERHEATED;
        }
        inventory->heat = (uint16_t)heat;
    }
    event(state, charged ? MATCH_EVENT_CHARGED_FIRE : MATCH_EVENT_FIRE, actor_id, inventory->weapon, MATCH_NONE);
    if (inventory->overheated) event(state, MATCH_EVENT_OVERHEAT, actor_id, inventory->weapon, MATCH_NONE);
    ViewCamera aimed = actor->flight.current;
    int32_t assist_pt[3];
    int32_t reach = charged && weapon->charged_reach_q16 ? weapon->charged_reach_q16 : weapon->reach_q16;
    if (actor->role == MATCH_HUMAN &&
        (!p || (!charged && inventory->weapon != MATCH_WEAPON_NEEDLER &&
                inventory->weapon != MATCH_WEAPON_FLAMETHROWER)) &&
        aim_assist_target(state, actor_id, &actor->flight.current, reach, assist_pt) != MATCH_NONE) {
        aim_camera_toward(&actor->flight.current, assist_pt, &aimed);
    }
    if (p) {
        int32_t step = charged ? weapon->charged_step_q16 : weapon->step_q16;
        int32_t duration = (reach + step - 1) / step;
        int32_t gravity = (!charged && inventory->weapon == MATCH_WEAPON_FUEL_ROD) ? MATCH_FUEL_ROD_GRAVITY_Q16 : 0;
        if (!charged && inventory->weapon == MATCH_WEAPON_FLAMETHROWER && duration > 36) duration = 36;
        if (duration > UINT16_MAX) duration = UINT16_MAX;
        launch(p, &aimed, actor_id,
               charged ? MATCH_CHARGED_PROJECTILE : inventory->weapon, step,
               weapon->blast_q16, charged ? weapon->charged_damage_q8 : weapon->damage_q8,
               (uint16_t)duration, 0, gravity);
        if (!charged && inventory->weapon == MATCH_WEAPON_FLAMETHROWER) {
            /* Halo PC flamethrower.weapon (0x2020) & flame.projectile (0x70): spawn at 1P nozzle + inherit parent vel. */
            int32_t nozzle[3], hit[3];
            for (i = 0; i < 3; ++i) {
                nozzle[i] = aimed.position[i] + (int32_t)((
                    (int64_t)aimed.basis[6 + i] * 29491 +
                    (int64_t)aimed.basis[i] * 5898 -
                    (int64_t)aimed.basis[3 + i] * 4588) >> 30);
                p->velocity[i] += actor->move_delta[i];
            }
            if (projectile_contact(&state->world, aimed.position, nozzle, hit)) {
                for (i = 0; i < 3; ++i) p->position[i] = hit[i];
            } else {
                for (i = 0; i < 3; ++i) p->position[i] = nozzle[i];
            }
        }
        return true;
    }
    uint16_t spread = actor->zoom_level ? (uint16_t)(weapon->spread_q16 >> 1) : weapon->spread_q16;
    if (inventory->weapon == MATCH_WEAPON_PISTOL) {
        if (!actor->pistol_bloom_ticks) spread >>= 3;
        actor->pistol_bloom_ticks = 14;
    }
    bool impact_emitted = false;
    for (i = 0; i < weapon->pellets; ++i) {
        int32_t hit[3] = {0, 0, 0};
        bool headshot = false;
        unsigned tracer = inventory->weapon == MATCH_WEAPON_SNIPER_RIFLE ? MATCH_TRACER_SNIPER :
                          (inventory->weapon == MATCH_WEAPON_ASSAULT_RIFLE ||
                           inventory->weapon == MATCH_WEAPON_PISTOL ||
                           (inventory->weapon == MATCH_WEAPON_SHOTGUN && (i == 0 || i == 4)))
                          ? MATCH_TRACER_ASSAULT_RIFLE : MATCH_TRACER_KINDS;
        unsigned victim = trace_forward_ex(state, actor_id, &aimed,
                                           weapon->reach_q16, spread, tracer, hit, &headshot);
        if (victim != MATCH_NONE) {
            unsigned dmg = apply_headshot_bonus(inventory->weapon, weapon->damage_q8, headshot,
                                                &state->actors[victim]);
            damage_actor_ex(state, victim, actor_id, dmg, false, hit, headshot, false);
        } else if (!impact_emitted && (hit[0] || hit[1] || hit[2])) {
            event_ex(state, MATCH_EVENT_IMPACT, actor_id, inventory->weapon, MATCH_NONE, 0, hit, NULL);
            impact_emitted = true;
        }
    }
    return true;
}

static void consume_pickup(MatchState *state, unsigned actor_id, unsigned index)
{
    const MatchPickup *item = &state->world.pickups[index];
    state->pickup_ready_at[index] = !item->respawn_ticks ||
        UINT32_MAX - state->tick < item->respawn_ticks ? UINT32_MAX : state->tick + item->respawn_ticks;
    event(state, MATCH_EVENT_PICKUP, actor_id, item->weapon, MATCH_NONE);
}

static bool near_point_aabb(const int32_t a[3], const int32_t b[3], int32_t r_q16)
{
    for (unsigned axis = 0; axis < 3; ++axis) {
        int32_t d = a[axis] - b[axis];
        if (d < -r_q16 || d > r_q16) return false;
    }
    return true;
}

static MATCH_NOINLINE void powerup_step(MatchState *state, unsigned actor_id)
{
    MatchActor *actor = &state->actors[actor_id];
    unsigned capacity = state->rules->shield_q8 * 2u;
    if (actor->overshield_q8) {
        unsigned credit = actor->overshield_credit + capacity;
        unsigned drain = credit / actor->overshield_duration;
        actor->overshield_credit = (uint16_t)(credit % actor->overshield_duration);
        actor->overshield_q8 -= drain < actor->overshield_q8 ? drain : actor->overshield_q8;
    }
    if (actor->camo_ticks) --actor->camo_ticks;
    if (actor->vehicle != MATCH_NONE) return;
    if (actor->role == MATCH_BOT && (((state->tick + actor_id) & 3u) != 3u)) return;
    int32_t center[3];
    actor_center(state->rules, actor, center);
    int32_t range_q16 = state->rules->hit_radius_q16 * 3;
    uint32_t radius = (uint32_t)range_q16 >> 8;
    uint64_t r2 = (uint64_t)radius * radius;
    for (unsigned i = state->world.pickup_count; i-- > 0;) {
        const MatchPickup *item = &state->world.pickups[i];
        uint8_t kind = item->weapon;
        if (!near_point_aabb(center, item->position, range_q16) ||
            !match_pickup_available(state, i)) continue;
        unsigned match_slot = 2;
        if (match_pickup_is_powerup(kind)) {
            if (kind == MATCH_PICKUP_HEALTH && actor->health_q8 >= state->rules->health_q8) continue;
        } else if (kind == MATCH_PICKUP_FRAG || kind == MATCH_PICKUP_PLASMA) {
            unsigned g = kind - MATCH_PICKUP_FRAG;
            if (actor->grenades[g] >= state->rules->grenades[g].maximum) continue;
        } else if (kind < MATCH_WEAPONS) {
            for (unsigned s = 0; s < 2; ++s)
                if (actor->inventory[s].weapon == kind) { match_slot = s; break; }
            if (match_slot >= 2) continue;
            const MatchWeaponRule *rule = &state->rules->weapons[kind];
            const MatchInventory *inv = &actor->inventory[match_slot];
            if (rule->age_q16 && !rule->capacity) { if (!inv->age) continue; }
            else if (inv->reserve >= rule->reserve) continue;
        } else continue;
        if (distance_squared(center, item->position) >= r2 ||
            state->world.blocked(state->world.context, center, item->position)) continue;
        if (kind == MATCH_PICKUP_OVERSHIELD) {
            actor->shield_q8 = state->rules->shield_q8;
            actor->shield_trail = state->rules->shield_q8;
            actor->overshield_q8 = capacity;
            actor->overshield_duration = item->duration_seconds * MATCH_HZ;
            actor->overshield_credit = 0;
            actor->screen_flash_kind = MATCH_FLASH_OVERSHIELD;
            actor->screen_flash_ticks = 14;
        } else if (kind == MATCH_PICKUP_CAMO) {
            actor->camo_ticks = (uint16_t)(item->duration_seconds * MATCH_HZ);
        } else if (kind == MATCH_PICKUP_HEALTH) {
            actor->health_q8 = state->rules->health_q8;
            actor->screen_flash_kind = MATCH_FLASH_RECHARGE;
            actor->screen_flash_ticks = 8;
        } else if (kind == MATCH_PICKUP_FRAG || kind == MATCH_PICKUP_PLASMA) {
            unsigned g = kind - MATCH_PICKUP_FRAG;
            ++actor->grenades[g];
            if (!actor->grenades[actor->grenade]) actor->grenade = (uint8_t)g;
        } else {
            const MatchWeaponRule *rule = &state->rules->weapons[kind];
            MatchInventory *inv = &actor->inventory[match_slot];
            if (rule->age_q16 && !rule->capacity) {
                *inv = (MatchInventory){.weapon = kind};
            } else {
                unsigned reserve = inv->reserve + rule->capacity + rule->initial_reserve;
                inv->reserve = (uint16_t)(reserve > rule->reserve ? rule->reserve : reserve);
            }
        }
        consume_pickup(state, actor_id, i);
        break;
    }
    /* Auto-collect dynamic death grenade drops within 2.5 * hit_radius. */
    int32_t drop_q16 = (state->rules->hit_radius_q16 * 5) >> 1;
    uint32_t drop_r = (uint32_t)drop_q16 >> 8;
    uint64_t drop_r2 = (uint64_t)drop_r * drop_r;
    for (unsigned i = 0; i < MATCH_DROPS; ++i) {
        MatchDrop *drop = &state->drops[i];
        if (!drop->active || drop->kind > 1u) continue;
        unsigned max_g = state->rules->grenades[drop->kind].maximum;
        if (actor->grenades[drop->kind] >= max_g) continue;
        if (!near_point_aabb(center, drop->position, drop_q16) ||
            distance_squared(center, drop->position) > drop_r2 ||
            state->world.blocked(state->world.context, center, drop->position)) continue;
        unsigned space = max_g - actor->grenades[drop->kind];
        unsigned take = drop->count < space ? drop->count : space;
        actor->grenades[drop->kind] = (uint8_t)(actor->grenades[drop->kind] + take);
        if (!actor->grenades[actor->grenade]) actor->grenade = drop->kind;
        drop->count = (uint8_t)(drop->count - take);
        if (!drop->count) drop->active = 0;
        event(state, MATCH_EVENT_PICKUP, actor_id, MATCH_PICKUP_FRAG + drop->kind, MATCH_NONE);
    }
}

static MATCH_NOINLINE bool pickup(MatchState *state, unsigned actor_id)
{
    MatchActor *actor = &state->actors[actor_id];
    int32_t center[3];
    int32_t range_q16 = state->rules->hit_radius_q16 * 3;
    uint32_t range = (uint32_t)range_q16 >> 8;
    uint64_t best = (uint64_t)range * range;
    unsigned i, chosen = MATCH_MAX_PICKUPS, slot;
    actor_center(state->rules, actor, center);
    /* Manual B pickup is strictly for swapping in a DIFFERENT floor weapon. */
    for (i = 0; i < state->world.pickup_count; ++i) {
        const MatchPickup *candidate = &state->world.pickups[i];
        uint64_t distance;
        if (!near_point_aabb(center, candidate->position, range_q16)) continue;
        if (match_pickup_is_powerup(candidate->weapon)) continue;
        if (candidate->weapon >= MATCH_WEAPONS || !match_pickup_available(state, i)) continue;
        if (actor->inventory[0].weapon == candidate->weapon ||
            actor->inventory[1].weapon == candidate->weapon) continue;
        distance = distance_squared(center, candidate->position);
        if (distance >= best || state->world.blocked(state->world.context, center, candidate->position)) continue;
        best = distance;
        chosen = i;
    }
    if (chosen == MATCH_MAX_PICKUPS) return false;
    const MatchPickup *item = &state->world.pickups[chosen];
    const MatchWeaponRule *rule = &state->rules->weapons[item->weapon];
    slot = actor->inventory[actor->equipped ^ 1u].weapon == MATCH_NONE ?
        actor->equipped ^ 1u : actor->equipped;
    actor->inventory[slot] = (MatchInventory){ .weapon = item->weapon,
        .loaded = rule->capacity, .reserve = rule->initial_reserve };
    actor->equipped = (uint8_t)slot;
    actor->zoom_level = 0;
    consume_pickup(state, actor_id, chosen);
    return true;
}

static void holster(MatchInventory *inventory)
{
    inventory->charge = 0;
    inventory->charge_pose_age = 0;
    inventory->reload = 0;
    inventory->chamber_wait = 0;
    inventory->pose_action = MATCH_POSE_IDLE;
}

static bool is_back_smack(const MatchActor *attacker, const MatchActor *victim)
{
    const int32_t *af = &attacker->flight.current.basis[6];
    const int32_t *vf = &victim->flight.current.basis[6];
    int64_t dot = ((int64_t)af[0] * vf[0] + (int64_t)af[1] * vf[1]) >> 30;
    return dot > (INT32_C(1) << 29);
}

static void update_ball(MatchState *state)
{
    MatchFlag *ball = &state->ball;
    unsigned carrier = ball->carrier;
    if (carrier != MATCH_NONE) {
        MatchActor *actor = &state->actors[carrier];
        flag_feet(state, carrier, ball->position);
        if (actor->alive) {
            if (++state->ball_ticks[carrier] == MATCH_HZ) {
                state->ball_ticks[carrier] = 0;
                if (actor->score < INT16_MAX) ++actor->score;
            }
            return;
        }
        ball->carrier = MATCH_NONE;
        ball->dropped = 1;
        ball->dropped_at = state->tick;
    }
    if (ball->dropped && state->tick - ball->dropped_at > BALL_RESET_TICKS) {
        objective_position(fixed_ball_home(state->world.oddball), ball->position);
        ball->dropped = 0;
        state->ball_release_owner = MATCH_NONE;
    }
    unsigned released = state->ball_release_owner;
    if (released != MATCH_NONE &&
        (!state->actors[released].alive || !flag_contact(state, released, ball->position))) {
        state->ball_release_owner = MATCH_NONE;
    }
    for (unsigned i = 0; i < MATCH_ACTORS; ++i) {
        MatchActor *actor = &state->actors[i];
        if (i == state->ball_release_owner || !actor->alive || actor->vehicle != MATCH_NONE ||
            !flag_contact(state, i, ball->position)) continue;
        ball->carrier = (uint8_t)i;
        ball->dropped = 0;
        state->ball_release_owner = MATCH_NONE;
        actor->zoom_level = 0;
        holster(&actor->inventory[actor->equipped]);
        return;
    }
}

static unsigned overlapping_actor(const MatchState *state, unsigned moving, const int32_t point[3]);

static MATCH_NOINLINE unsigned melee_target_search(const MatchState *state, unsigned actor_id,
                                                   int32_t max_reach_q16, int32_t hit_pos[3],
                                                   int32_t *out_dist_q16)
{
    const MatchActor *attacker = &state->actors[actor_id];
    const ViewCamera *cam = &attacker->flight.current;
    bool teams = match_is_team(&state->config);
    unsigned best = MATCH_NONE;
    int32_t best_dist = max_reach_q16 + 1;
    int32_t vert_limit = 2 * state->rules->hit_half_height_q16 + (Q16_ONE >> 1);
    for (unsigned i = 0; i < MATCH_ACTORS; ++i) {
        const MatchActor *other = &state->actors[i];
        if (i == actor_id || !other->alive) continue;
        if (teams && state->config.teams[i] == state->config.teams[actor_id]) continue;
        int32_t center[3];
        actor_center(state->rules, other, center);
        int32_t half_h = actor_half_height(state->rules, other);
        int32_t target_z = cam->position[2];
        if (target_z < center[2] - half_h) target_z = center[2] - half_h;
        if (target_z > center[2] + half_h) target_z = center[2] + half_h;
        int32_t target_pt[3] = {center[0], center[1], target_z};
        int32_t dz = target_pt[2] - cam->position[2];
        if (dz < -vert_limit || dz > vert_limit) continue;
        int32_t dist = dist_q16(cam->position, target_pt);
        if (dist >= best_dist) continue;
        int32_t fwd = (int32_t)(((int64_t)(target_pt[0] - cam->position[0]) * cam->basis[6] +
                                 (int64_t)(target_pt[1] - cam->position[1]) * cam->basis[7] +
                                 (int64_t)dz * cam->basis[8]) >> 30);
        if (fwd <= 0) continue;
        /* ~28 deg forward cone (cos 28 deg ~ 7/8); allow full forward hemisphere point-blank. */
        if (dist > (Q16_ONE * 9) / 20 && fwd * 8 < dist * 7) continue;
        if (state->world.blocked(state->world.context, cam->position, target_pt)) continue;
        best_dist = dist;
        best = i;
        if (hit_pos) {
            for (unsigned a = 0; a < 3; ++a) hit_pos[a] = target_pt[a];
        }
    }
    if (out_dist_q16) *out_dist_q16 = best_dist;
    return best;
}

static void nudge_toward_xy(const MatchState *state, unsigned actor_id, int32_t dx, int32_t dy,
                            int32_t dist, int32_t amount)
{
    if (amount <= 0 || dist <= 0) return;
    int32_t scale = div_q16(amount, dist);
    int32_t sx = (int32_t)(((int64_t)dx * scale) >> 16);
    int32_t sy = (int32_t)(((int64_t)dy * scale) >> 16);
    MatchActor *actor = (MatchActor *)&state->actors[actor_id];
    int32_t *pos = actor->flight.current.position;
    for (unsigned shift = 0; shift < 2; ++shift) {
        int32_t dest[3] = {pos[0] + (sx >> shift), pos[1] + (sy >> shift), pos[2]};
        if (!bounded_position(dest) || state->world.blocked(state->world.context, pos, dest)) continue;
        if (state->world.route_clear && !state->world.route_clear(state->world.context, pos, dest)) continue;
        if (overlapping_actor(state, actor_id, dest) != MATCH_NONE) continue;
        pos[0] = dest[0];
        pos[1] = dest[1];
        actor->ground_probe_pending = 1;
        return;
    }
}

static MATCH_NOINLINE void execute_melee(MatchState *state, unsigned actor_id, unsigned weapon_sprite,
                                         unsigned base_dmg, bool always_lethal, bool is_ball)
{
    MatchActor *actor = &state->actors[actor_id];
    int32_t hit[3] = {0, 0, 0};
    int32_t dist = 0;
    int32_t hit_reach = state->rules->hit_radius_q16 * 7;
    int32_t lunge_reach = (state->rules->hit_radius_q16 * 33) >> 2;
    if (lunge_reach < hit_reach) lunge_reach = hit_reach;
    actor->melee_delay = MATCH_HZ / 2;
    actor->melee_lunge_ticks = 8;
    actor->zoom_level = 0;
    actor->melee_buf = 0;
    if (is_ball) {
        state->ball_melee_started = state->tick;
    } else if (weapon_sprite < MATCH_WEAPONS) {
        MatchInventory *inv = &actor->inventory[actor->equipped];
        inv->reload = 0;
        inv->chamber_wait = 0;
        inv->charge = 0;
        inv->charge_pose_age = 0;
        actor->reload_dip_ticks = 0;
        inv->pose_action = MATCH_POSE_MELEE;
        inv->pose_started = state->tick;
    }
    unsigned victim = melee_target_search(state, actor_id, lunge_reach, hit, &dist);
    if (victim != MATCH_NONE && dist > (Q16_ONE * 9) / 20 && actor->vehicle == MATCH_NONE) {
        int32_t pull = dist - (state->rules->hit_radius_q16 * 11) / 5;
        if (pull > (Q16_ONE * 3) / 4) pull = (Q16_ONE * 3) / 4;
        nudge_toward_xy(state, actor_id, hit[0] - actor->flight.current.position[0],
                        hit[1] - actor->flight.current.position[1], dist, pull);
        dist = dist_q16(actor->flight.current.position, hit);
    }
    if (victim != MATCH_NONE && dist > hit_reach) victim = MATCH_NONE;
    event(state, MATCH_EVENT_MELEE, actor_id, weapon_sprite, victim);
    if (victim != MATCH_NONE) {
        MatchActor *vic = &state->actors[victim];
        unsigned dmg = base_dmg;
        if (always_lethal || is_back_smack(actor, vic)) {
            unsigned lethal = (unsigned)state->rules->health_q8 + state->rules->shield_q8;
            dmg = always_lethal ? lethal : (lethal > dmg * 3u ? lethal : dmg * 3u);
        }
        damage_actor_ex(state, victim, actor_id, dmg, false, hit, false, false);
        if (vic->alive && vic->vehicle == MATCH_NONE) {
            int32_t dx = vic->flight.current.position[0] - actor->flight.current.position[0];
            int32_t dy = vic->flight.current.position[1] - actor->flight.current.position[1];
            int32_t d = dist_q16(actor->flight.current.position, vic->flight.current.position);
            if (d <= 1024) {
                dx = actor->flight.current.basis[6] >> 14;
                dy = actor->flight.current.basis[7] >> 14;
                d = Q16_ONE;
            }
            nudge_toward_xy(state, victim, dx, dy, d, (Q16_ONE * 3) / 10);
        }
    }
}

static void ball_actions(MatchState *state, unsigned actor_id, MatchCommand command)
{
    MatchActor *actor = &state->actors[actor_id];
    if (command.pressed & MATCH_SWAP) {
        flag_feet(state, actor_id, state->ball.position);
        state->ball.carrier = MATCH_NONE;
        state->ball.dropped = 1;
        state->ball.dropped_at = state->tick;
        state->ball_release_owner = (uint8_t)actor_id;
    } else if (((command.pressed & MATCH_MELEE) || actor->melee_buf) && !actor->melee_delay) {
        execute_melee(state, actor_id, MATCH_BALL_SPRITE, state->world.oddball->melee_q8, false, true);
    }
}

static void flag_actions(MatchState *state, unsigned actor_id, MatchCommand command)
{
    MatchActor *actor = &state->actors[actor_id];
    unsigned enemy = state->config.teams[actor_id] ^ 1u;
    if (command.pressed & MATCH_SWAP) {
        flag_feet(state, actor_id, state->flags[enemy].position);
        state->flags[enemy].carrier = MATCH_NONE;
        state->flags[enemy].dropped = 1;
        state->flags[enemy].dropped_at = state->tick;
        state->flag_release_owner[enemy] = (uint8_t)actor_id;
    } else if (((command.pressed & MATCH_MELEE) || actor->melee_buf) && !actor->melee_delay) {
        execute_melee(state, actor_id, MATCH_FLAG_SPRITE_BASE + enemy, 0, true, false);
    }
}

static bool actions(MatchState *state, unsigned actor_id, MatchCommand command)
{
    MatchActor *actor = &state->actors[actor_id];
    MatchInventory *inventory;
    const MatchWeaponRule *weapon;
    bool picked_up = false;
    if ((command.pressed & MATCH_NEXT_WEAPON) && state->config.weapon_test && actor->role == MATCH_HUMAN) {
        inventory = &actor->inventory[actor->equipped];
        unsigned next = inventory->weapon + 1u;
        if (next == MATCH_WEAPONS) next = 0;
        if (actor->inventory[actor->equipped ^ 1u].weapon == next) {
            holster(inventory);
            actor->equipped ^= 1;
            inventory = &actor->inventory[actor->equipped];
        }
        weapon = &state->rules->weapons[next];
        *inventory = (MatchInventory){.weapon = (uint8_t)next, .loaded = weapon->capacity,
                                      .reserve = weapon->initial_reserve};
        actor->zoom_level = 0;
        return false;
    }
    if (command.pressed & MATCH_SWAP && actor->inventory[actor->equipped ^ 1u].weapon != MATCH_NONE) {
        holster(&actor->inventory[actor->equipped]);
        actor->equipped ^= 1;
        actor->zoom_level = 0;
    }
    if (command.pressed & MATCH_PICKUP) picked_up = pickup(state, actor_id);
    inventory = &actor->inventory[actor->equipped];
    weapon = &state->rules->weapons[inventory->weapon];
    if (command.pressed & MATCH_ZOOM) {
        uint8_t max_zoom = weapon_max_zoom(inventory->weapon);
        actor->zoom_level = max_zoom ? (uint8_t)((actor->zoom_level + 1u) % (max_zoom + 1u)) : 0;
    }
    if (command.pressed & MATCH_RELOAD) reload(state, inventory, actor_id);
    if (command.pressed & MATCH_GRENADE_SWAP) actor->grenade ^= 1;
    if ((command.pressed & MATCH_GRENADE) || actor->grenade_buf) {
        if (!actor->grenades[actor->grenade] && actor->grenades[actor->grenade ^ 1u])
            actor->grenade ^= 1u;
        if (actor->grenades[actor->grenade]) {
            MatchProjectile *p = free_projectile(state);
            const MatchGrenadeRule *grenade = &state->rules->grenades[actor->grenade];
            if (p) {
                uint16_t duration = 0;
                if (grenade->timer_mode == MATCH_GRENADE_IMMEDIATELY) duration = grenade->fuse_ticks;
                if (grenade->timer_mode == MATCH_GRENADE_LEGACY)
                    duration = (uint16_t)(grenade->fuse_ticks + 2u * MATCH_HZ);
                launch(p, &actor->flight.current, actor_id, actor->grenade, grenade->step_q16,
                       grenade->blast_q16, grenade->damage_q8, duration,
                       (unsigned)actor->grenade + 1u, grenade->gravity_q16);
                --actor->grenades[actor->grenade];
                actor->zoom_level = 0;
                actor->grenade_buf = 0;
                event(state, MATCH_EVENT_THROW, actor_id, actor->grenade, MATCH_NONE);
                if (!actor->grenades[actor->grenade] && actor->grenades[actor->grenade ^ 1u])
                    actor->grenade ^= 1u;
            }
        } else {
            actor->grenade_buf = 0;
        }
    }
    if (((command.pressed & MATCH_MELEE) || actor->melee_buf) && !actor->melee_delay) {
        execute_melee(state, actor_id, inventory->weapon, weapon->melee_q8, false, false);
        return picked_up;
    }
    if (weapon->charge_ticks) {
        if (command.held & MATCH_FIRE) {
            actor->fire_buf = 0;
            if (!inventory->overheated && inventory->age < UINT16_MAX && inventory->charge < weapon->charge_ticks)
                ++inventory->charge;
            else if (inventory->charge == weapon->charge_ticks && inventory->charge_pose_age < UINT8_MAX)
                ++inventory->charge_pose_age;
        } else if (inventory->charge || (command.pressed & MATCH_FIRE) || actor->fire_buf) {
            if (fire(state, actor_id, inventory, inventory->charge == weapon->charge_ticks)) {
                inventory->charge = 0;
                inventory->charge_pose_age = 0;
                actor->fire_buf = 0;
            }
        }
    } else {
        bool pistol = inventory->weapon == MATCH_WEAPON_PISTOL;
        if (pistol && (command.pressed & MATCH_FIRE_MODE)) {
            actor->pistol_semi ^= 1;
            actor->pistol_mode_ticks = 45;
            actor->pistol_mode_lock = (command.held & MATCH_FIRE) != 0;
            return picked_up;
        }
        bool automatic = (weapon->flags & MATCH_W_AUTO) && !(pistol && actor->pistol_semi);
        if (!(pistol && actor->pistol_mode_lock) &&
            (((command.pressed | (automatic ? command.held : 0)) & MATCH_FIRE) || actor->fire_buf)) {
            if (fire(state, actor_id, inventory, false)) actor->fire_buf = 0;
        }
    }
    return picked_up;
}

static int64_t horizontal_dot(const ViewCamera *camera, const int32_t position[3], unsigned axis)
{
    return ((int64_t)camera->basis[axis] * (position[0] - camera->position[0]) +
            (int64_t)camera->basis[axis + 1] * (position[1] - camera->position[1])) >> 30;
}

static int8_t bot_yaw(int64_t forward, int64_t side)
{
    if (forward > 0 && side <= (forward >> 5) && side >= -(forward >> 5)) return 0;
    return side < 0 ? -1 : 1;
}

static bool bot_walk_clear(const MatchState *state, const int32_t from[3], const int32_t to[3])
{
    const MatchWorld *world = &state->world;
    return world->route_clear ? world->route_clear(world->context, from, to) :
                               !world->blocked(world->context, from, to);
}

static bool bot_muzzle_clear(const MatchState *state, const ViewCamera *camera, int32_t dist_q16)
{
    int32_t ahead[3];
    for (unsigned axis = 0; axis < 3; ++axis)
        ahead[axis] = camera->position[axis] + (int32_t)(((int64_t)camera->basis[6 + axis] * dist_q16) >> 30);
    return !state->world.blocked(state->world.context, camera->position, ahead);
}

static MATCH_NOINLINE uint16_t bot_detour(MatchState *state, MatchActor *bot,
                                          const int32_t goal[3], unsigned max_routes)
{
    enum { CANDIDATES = 2 };
    if (bot->bot_detour_cd || state->bot_detour_tick == state->tick) return MATCH_MAX_SPAWNS;
    state->bot_detour_tick = state->tick;
    bot->bot_detour_cd = 24;
    uint16_t candidates[CANDIDATES];
    uint64_t costs[CANDIDATES];
    unsigned count = 0;
    uint16_t nearest_wp = MATCH_MAX_SPAWNS;
    uint64_t nearest_dist = UINT64_MAX;
    const int32_t *eye = bot->flight.current.position;
    uint32_t radius = (uint32_t)state->rules->hit_radius_q16 * 2u / 256u;
    uint64_t r2 = (uint64_t)radius * radius;
    for (unsigned n = 0; n < state->world.spawn_count; ++n) {
        if (n == bot->bot_previous_waypoint) continue;
        const int32_t *point = state->world.spawns[n].position;
        uint64_t distance = distance_squared(eye, point);
        if (distance <= r2) continue;
        if (distance < nearest_dist) {
            nearest_dist = distance;
            nearest_wp = (uint16_t)n;
        }
        uint64_t to_goal = distance_squared(point, goal);
        if (to_goal <= r2) continue;
        int64_t dz = ((int64_t)point[2] - eye[2]) >> 8;
        uint64_t cost = distance + to_goal + (uint64_t)(dz * dz) * 4u;
        unsigned i = count;
        if (i == CANDIDATES) {
            --i;
            if (cost >= costs[i]) continue;
        } else ++count;
        while (i && cost < costs[i - 1]) {
            costs[i] = costs[i - 1];
            candidates[i] = candidates[i - 1];
            --i;
        }
        costs[i] = cost;
        candidates[i] = (uint16_t)n;
    }
    bool have_route = state->world.route_clear != NULL;
    unsigned routes_used = 0;
    uint16_t los_fallback = MATCH_MAX_SPAWNS;
    for (unsigned i = 0; i < count; ++i) {
        const int32_t *pt = state->world.spawns[candidates[i]].position;
        if (state->world.blocked(state->world.context, eye, pt)) continue;
        if (!have_route) return candidates[i];
        if (routes_used < max_routes) {
            ++routes_used;
            if (state->world.route_clear(state->world.context, eye, pt))
                return candidates[i];
        }
        /* Eye LOS already passed above; accept a same-level waypoint only if waist LOS clears. */
        if (los_fallback == MATCH_MAX_SPAWNS) {
            int32_t dz = pt[2] - eye[2];
            if (dz >= -Q16_ONE && dz <= Q16_ONE) {
                int32_t wa[3] = {eye[0], eye[1], eye[2] - 16384};
                int32_t wb[3] = {pt[0], pt[1], pt[2] - 16384};
                if (!state->world.blocked(state->world.context, wa, wb))
                    los_fallback = candidates[i];
            }
        }
    }
    if (los_fallback < state->world.spawn_count) return los_fallback;
    if (nearest_wp < state->world.spawn_count && (!have_route || routes_used < max_routes)) {
        bool already = false;
        for (unsigned i = 0; i < count; ++i)
            if (candidates[i] == nearest_wp) already = true;
        if (!already) {
            const int32_t *pt = state->world.spawns[nearest_wp].position;
            if (!state->world.blocked(state->world.context, eye, pt) &&
                (!have_route || state->world.route_clear(state->world.context, eye, pt)))
                return nearest_wp;
        }
    }
    return MATCH_MAX_SPAWNS;
}

static void bot_move_to(MatchState *state, MatchActor *bot, const int32_t goal[3],
                        ViewerFlightCommand *move, bool goal_is_waypoint, unsigned goal_wp)
{
    const ViewCamera *camera = &bot->flight.current;
    unsigned actor_id = (unsigned)(bot - state->actors);
    if (bot->bot_waypoint < state->world.spawn_count) {
        const int32_t *point = state->world.spawns[bot->bot_waypoint].position;
        uint32_t radius = (uint32_t)state->rules->hit_radius_q16 * 2u / 256u;
        if (distance_squared(camera->position, point) <= (uint64_t)radius * radius || bot->bot_blocked >= 6) {
            bot->bot_previous_waypoint = bot->bot_waypoint;
            bot->bot_waypoint = MATCH_MAX_SPAWNS;
        }
    }
    bool blocked_goal = false;
    if (bot->bot_waypoint >= state->world.spawn_count) {
        bool can_plan = !bot->bot_detour_cd && state->bot_detour_tick != state->tick;
        bool initial_plan = !state->world.set_turn_rate && state->tick <= 4u;
        if (bot->bot_blocked >= 6) {
            bot->bot_blocked = 0;
            if (can_plan) bot->bot_waypoint = bot_detour(state, bot, goal, 2u);
            if (bot->bot_waypoint == MATCH_MAX_SPAWNS) {
                bot->bot_escape = 24;
                bot->bot_side = (int8_t)-bot->bot_side;
                bot->bot_muzzle_ok = (uint8_t)bot_muzzle_clear(state, camera, 2 * Q16_ONE);
            }
        } else if (!bot->bot_escape && can_plan &&
                   (initial_plan || (((state->tick + actor_id) & 7u) == 2u))) {
            if (state->world.blocked(state->world.context, camera->position, goal)) {
                /* Never walk/stare blindly into a wall separating bot from goal. */
                bot->bot_waypoint = bot_detour(state, bot, goal, 2u);
                if (bot->bot_waypoint == MATCH_MAX_SPAWNS) {
                    blocked_goal = true;
                    bot->bot_escape = 24;
                    bot->bot_muzzle_ok = (uint8_t)bot_muzzle_clear(state, camera, 2 * Q16_ONE);
                }
            } else if (goal_is_waypoint && goal_wp < state->world.spawn_count) {
                int32_t dz = goal[2] - camera->position[2];
                int32_t wa[3] = {camera->position[0], camera->position[1], camera->position[2] - 16384};
                int32_t wb[3] = {goal[0], goal[1], goal[2] - 16384};
                if (dz >= -Q16_ONE && dz <= Q16_ONE &&
                    !state->world.blocked(state->world.context, wa, wb)) {
                    bot->bot_waypoint = (uint16_t)goal_wp;
                    state->bot_detour_tick = state->tick;
                } else if (bot_walk_clear(state, camera->position, goal)) {
                    bot->bot_waypoint = (uint16_t)goal_wp;
                    state->bot_detour_tick = state->tick;
                } else {
                    bot->bot_waypoint = bot_detour(state, bot, goal, 1u);
                }
                if (!bot->bot_detour_cd) bot->bot_detour_cd = 20;
            }
        }
    }
    if (bot->bot_waypoint < state->world.spawn_count) {
        goal = state->world.spawns[bot->bot_waypoint].position;
        blocked_goal = false;
    }
    if (!blocked_goal && !bot->bot_escape) {
        int64_t side = horizontal_dot(camera, goal, 0), forward = horizontal_dot(camera, goal, 6);
        move->yaw = forward || side ? bot_yaw(forward, side) : 0;
        move->forward = forward > 0 && forward >= side && forward >= -side;
    } else {
        /* Throttle escape sightline check to every 8 ticks on an orthogonal phase. */
        if (((state->tick + actor_id) & 7u) == 6u)
            bot->bot_muzzle_ok = (uint8_t)bot_muzzle_clear(state, camera, 2 * Q16_ONE);
        if (bot->bot_muzzle_ok) {
            move->forward = 1;
            move->yaw = 0;
            move->strafe = 0;
        } else {
            move->yaw = bot->bot_side;
            move->forward = 0;
            move->strafe = bot->bot_side;
        }
    }
}

static MatchCommand bot_command(MatchState *state, unsigned actor_id, bool move_skipped,
                                bool *los_verified)
{
    MatchActor *bot = &state->actors[actor_id];
    const ViewCamera *camera = &bot->flight.current;
    const MatchInventory *inventory = &bot->inventory[bot->equipped];
    const MatchWeaponRule *weapon = &state->rules->weapons[inventory->weapon];
    MatchCommand command = {0};
    const int32_t *goal = NULL;
    bool goal_is_waypoint = false;
    unsigned goal_wp = MATCH_MAX_SPAWNS;
    uint64_t nearest = UINT64_MAX;
    unsigned i, target = MATCH_NONE;
    bool ctf = state->config.mode == MATCH_CTF;
    bool koth = state->config.mode == MATCH_KOTH;
    unsigned team = state->config.teams[actor_id];
    bool carrying = ctf && state->flags[team ^ 1u].carrier == actor_id;
    bool oddball = state->config.mode == MATCH_ODDBALL;
    unsigned holder = oddball ? state->ball.carrier : MATCH_NONE;
    bool target_visible = false;
    *los_verified = false;

    if (holder == actor_id) {
        /* Preserve movement and defend with melee only if an opponent has clear LOS. */
        command.move.forward = 1;
        if (bot->bot_blocked) command.move.yaw = bot->bot_side;
        for (i = 0; i < MATCH_ACTORS; ++i) {
            if (i == actor_id || !state->actors[i].alive) continue;
            if (distance_squared(camera->position, state->actors[i].flight.current.position) <= UINT64_C(256) * 256) {
                int32_t center[3];
                actor_center(state->rules, &state->actors[i], center);
                if (!state->world.blocked(state->world.context, camera->position, center))
                    command.pressed |= MATCH_MELEE;
            }
        }
        return command;
    }

    /* Stagger non-engaged target-acquisition LOS scans onto zero-move odd phases
       orthogonal to bot_move_to planning (mod 8 == 2) while keeping combat 30 Hz. */
    bool initial_scan = state->world.set_turn_rate ? (state->tick == actor_id + 1u) : (state->tick == 1u);
    bool engaged = !carrying && bot->bot_target < MATCH_ACTORS && bot->bot_target_los;
    bool full_scan = initial_scan || (((state->tick + actor_id) & 7u) == 5u);
    bool check_active = full_scan || (engaged && !move_skipped) ||
                        (!carrying && bot->bot_target < MATCH_ACTORS && (((state->tick + actor_id) & 3u) == 1u));
    if (check_active) {
        if (!carrying) {
            if (!full_scan) {
                unsigned t = bot->bot_target;
                if (t < MATCH_ACTORS && t != actor_id) {
                    const MatchActor *other = &state->actors[t];
                    if (other->alive && !(oddball && holder != MATCH_NONE && t != holder) &&
                        !(match_is_team(&state->config) && team == state->config.teams[t])) {
                        uint64_t distance = distance_squared(camera->position, other->flight.current.position);
                        if (!(other->camo_ticks && !other->tracker_motion && distance > UINT64_C(1280) * 1280)) {
                            int32_t center[3];
                            actor_center(state->rules, other, center);
                            if (!state->world.blocked(state->world.context, camera->position, center)) {
                                nearest = distance;
                                target = t;
                                target_visible = true;
                                *los_verified = true;
                            }
                        }
                    }
                }
            } else {
                unsigned cand_id[MATCH_ACTORS];
                uint64_t cand_dist[MATCH_ACTORS];
                unsigned cand_count = 0;
                for (i = 0; i < MATCH_ACTORS; ++i) {
                    const MatchActor *other = &state->actors[i];
                    if (i == actor_id || !other->alive || (oddball && holder != MATCH_NONE && i != holder) ||
                        (match_is_team(&state->config) && team == state->config.teams[i]))
                        continue;
                    uint64_t distance = distance_squared(camera->position, other->flight.current.position);
                    /* Active Camo hides silent targets beyond 5 world units. */
                    if (other->camo_ticks && !other->tracker_motion && distance > UINT64_C(1280) * 1280) continue;
                    unsigned pos = cand_count++;
                    while (pos && distance < cand_dist[pos - 1u]) {
                        cand_dist[pos] = cand_dist[pos - 1u];
                        cand_id[pos] = cand_id[pos - 1u];
                        --pos;
                    }
                    cand_dist[pos] = distance;
                    cand_id[pos] = i;
                }
                for (unsigned c = 0; c < cand_count; ++c) {
                    unsigned id = cand_id[c];
                    int32_t center[3];
                    actor_center(state->rules, &state->actors[id], center);
                    if (state->world.blocked(state->world.context, camera->position, center)) continue;
                    nearest = cand_dist[c];
                    target = id;
                    target_visible = true;
                    *los_verified = true;
                    break;
                }
            }
        }
        bot->bot_target_los = (uint8_t)target_visible;
    } else if (!carrying && bot->bot_target_los && bot->bot_target < MATCH_ACTORS) {
        const MatchActor *other = &state->actors[bot->bot_target];
        if (other->alive && !(oddball && holder != MATCH_NONE && bot->bot_target != holder) &&
            !(match_is_team(&state->config) && team == state->config.teams[bot->bot_target])) {
            uint64_t distance = distance_squared(camera->position, other->flight.current.position);
            if (!(other->camo_ticks && !other->tracker_motion && distance > UINT64_C(1280) * 1280)) {
                nearest = distance;
                target = bot->bot_target;
                target_visible = true;
            }
        }
        if (!target_visible) bot->bot_target_los = 0;
    }

    /* Short pursuit memory ONLY via clear waypoints/doorways: NEVER aim or fire through walls. */
    if (target != MATCH_NONE) {
        bot->bot_target = (uint8_t)target;
        bot->bot_seen_ticks = 60;
    } else if (bot->bot_seen_ticks && bot->bot_target < MATCH_ACTORS && state->actors[bot->bot_target].alive &&
               !(match_is_team(&state->config) && team == state->config.teams[bot->bot_target])) {
        --bot->bot_seen_ticks;
        target = bot->bot_target;
    } else {
        bot->bot_target = MATCH_NONE;
        bot->bot_seen_ticks = 0;
        bot->bot_target_los = 0;
    }

    if (target != MATCH_NONE && target_visible) {
        const int32_t *position = state->actors[target].flight.current.position;
        int64_t side = horizontal_dot(camera, position, 0);
        int64_t forward = horizontal_dot(camera, position, 6);
        int32_t center[3];
        actor_center(state->rules, &state->actors[target], center);
        /* Drop stale patrol waypoint immediately when engaging a visible enemy. */
        bot->bot_waypoint = MATCH_MAX_SPAWNS;
        bot->bot_escape = 0;
        command.move.yaw = bot_yaw(forward, side);
        bool aimed_pitch = true;
        if (forward > 0) {
            int64_t above = horizontal_dot(camera, center, 3) +
                (((int64_t)camera->basis[5] * (center[2] - camera->position[2])) >> 30);
            int32_t tolerance = state->rules->hit_half_height_q16 >> 1;
            if (above > tolerance) command.move.pitch = 1;
            else if (above < -tolerance) command.move.pitch = -1;
            aimed_pitch = above <= state->rules->hit_half_height_q16 &&
                          above >= -state->rules->hit_half_height_q16;
        }
        uint32_t range = (uint32_t)weapon->reach_q16 >> 8;
        bool in_range = nearest <= (uint64_t)range * range;
        if (in_range && forward > 0) {
            /* Stay in active combat strafe/range-management across cooldown & reload ticks! */
            bool explosive = (weapon->flags & MATCH_W_EXPLOSIVE) != 0;
            bool close_weapon = inventory->weapon == MATCH_WEAPON_SHOTGUN ||
                                inventory->weapon == MATCH_WEAPON_FLAMETHROWER;
            int32_t ideal_close = explosive ? (weapon->blast_q16 + Q16_ONE) :
                                  close_weapon ? Q16_ONE : (3 * Q16_ONE) / 2;
            if (forward < state->rules->hit_radius_q16 * 5 && !command.move.yaw) {
                command.pressed |= MATCH_MELEE;
            } else if (explosive && forward < weapon->blast_q16) {
                command.move.forward = -1;
            } else if (forward > ideal_close) {
                command.move.forward = 1;
            }
            if (!bot->bot_strafe_ticks) {
                bot->bot_side = (int8_t)-bot->bot_side;
                bot->bot_strafe_ticks = (uint8_t)(16u + (random_word(state) & 31u));
            } else --bot->bot_strafe_ticks;
            command.move.strafe = bot->bot_side;
            if (bot->grounded && (random_word(state) & 63u) == 0) command.pressed |= MATCH_JUMP;
            bool aimed_yaw = !command.move.yaw || (side <= (forward >> 3) && side >= -(forward >> 3));
            if (aimed_yaw && aimed_pitch) {
                if (!inventory->cooldown && !inventory->reload && !inventory->overheated) {
                    if (explosive && (forward < weapon->blast_q16 || !bot_muzzle_clear(state, camera, 81920))) {
                        const MatchInventory *other = &bot->inventory[bot->equipped ^ 1u];
                        if (other->weapon < MATCH_WEAPONS && !(state->rules->weapons[other->weapon].flags & MATCH_W_EXPLOSIVE))
                            command.pressed |= MATCH_SWAP;
                    } else {
                        if (!weapon->charge_ticks || inventory->charge < weapon->charge_ticks)
                            command.held = MATCH_FIRE;
                        if (!weapon->charge_ticks && (state->tick & 1u) == 0)
                            command.pressed |= MATCH_FIRE;
                    }
                }
                if (forward > 3 * Q16_ONE && forward < 8 * Q16_ONE &&
                    (bot->grenades[0] || bot->grenades[1]) && (state->tick & 63u) == ((actor_id * 13u) & 63u) &&
                    bot_muzzle_clear(state, camera, 81920))
                    command.pressed |= MATCH_GRENADE;
            }
            goal = NULL;
        } else {
            /* Visible enemy is beyond weapon range or behind us: turn/close toward clear sightline. */
            goal = position;
        }
    } else if (target != MATCH_NONE) {
        /* Enemy stepped behind cover: route strictly to a clear doorway/waypoint, NEVER face the wall! */
        if (bot->bot_waypoint >= state->world.spawn_count &&
            !bot->bot_detour_cd && state->bot_detour_tick != state->tick) {
            bot->bot_waypoint = bot_detour(state, bot, state->actors[target].flight.current.position, 2u);
            if (bot->bot_waypoint >= state->world.spawn_count) {
                bot->bot_target = MATCH_NONE;
                bot->bot_seen_ticks = 0;
                bot->bot_target_los = 0;
                target = MATCH_NONE;
            }
        }
        if (bot->bot_waypoint < state->world.spawn_count) {
            goal = state->world.spawns[bot->bot_waypoint].position;
            goal_is_waypoint = true;
            goal_wp = bot->bot_waypoint;
        }
    }

    if (carrying) {
        /* Defend flag carrier with 1-hit melee only when enemy has clear LOS. */
        for (i = 0; i < MATCH_ACTORS; ++i) {
            if (i == actor_id || !state->actors[i].alive || state->config.teams[i] == team) continue;
            if (distance_squared(camera->position, state->actors[i].flight.current.position) <= UINT64_C(256) * 256) {
                int32_t center[3];
                actor_center(state->rules, &state->actors[i], center);
                if (!state->world.blocked(state->world.context, camera->position, center))
                    command.pressed |= MATCH_MELEE;
            }
        }
    }

    if (ctf && (goal || target == MATCH_NONE)) {
        const MatchFlag *own = &state->flags[team], *enemy = &state->flags[team ^ 1u];
        goal = carrying || enemy->carrier != MATCH_NONE ? own->position : enemy->position;
        if (own->dropped) goal = own->position;
        if (own->carrier != MATCH_NONE) goal = state->actors[own->carrier].flight.current.position;
        goal_is_waypoint = false;
    }
    if (koth && (!target_visible || goal)) {
        uint32_t r8 = (uint32_t)state->hill.radius_q16 >> 8;
        if (distance_squared(camera->position, state->hill.position) > (uint64_t)r8 * r8) {
            goal = state->hill.position;
            goal_is_waypoint = false;
        }
    }
    if (oddball && holder == MATCH_NONE) {
        goal = state->ball.position;
        goal_is_waypoint = false;
        command = (MatchCommand){0};
    }
    /* When patrolling with no visible target or objective, roam map spawn waypoints! */
    if (!move_skipped) {
        if (!goal && target == MATCH_NONE && state->world.spawn_count > 1) {
            /* Zero-BSP-sweep enemy-seeking patrol: pick spawn waypoint nearest closest alive enemy. */
            const int32_t *seek = NULL;
            uint64_t best_e = UINT64_MAX;
            for (i = 0; i < MATCH_ACTORS; ++i) {
                const MatchActor *other = &state->actors[i];
                if (i == actor_id || !other->alive ||
                    (match_is_team(&state->config) && team == state->config.teams[i]))
                    continue;
                uint64_t d = distance_squared(camera->position, other->flight.current.position);
                if (d < best_e) { best_e = d; seek = other->flight.current.position; }
            }
            if (bot->bot_waypoint < state->world.spawn_count) {
                goal_wp = bot->bot_waypoint;
            } else if (seek) {
                unsigned step_s = state->world.spawn_count > 24u ? 3u : 1u;
                uint64_t best_w = UINT64_MAX;
                goal_wp = (bot->bot_previous_waypoint + 1u) % state->world.spawn_count;
                for (i = (state->tick + actor_id) % step_s; i < state->world.spawn_count; i += step_s) {
                    if (i == bot->bot_previous_waypoint) continue;
                    uint64_t dw = distance_squared(state->world.spawns[i].position, seek);
                    if (dw < best_w) { best_w = dw; goal_wp = i; }
                }
            } else {
                unsigned step_wp = state->world.spawn_count > 4u
                                   ? 1u + ((actor_id + (state->tick >> 6)) % (state->world.spawn_count - 1u))
                                   : 1u;
                goal_wp = (bot->bot_previous_waypoint + step_wp) % state->world.spawn_count;
            }
            goal = state->world.spawns[goal_wp].position;
            goal_is_waypoint = true;
        }
        if (goal) {
            bot_move_to(state, bot, goal, &command.move, goal_is_waypoint, goal_wp);
            if (bot->bot_blocked == 3 && bot->grounded) command.pressed |= MATCH_JUMP;
        }
        /* Level gaze back toward horizon when not aiming at a visible target. */
        if (!target_visible && !command.move.pitch) {
            if (bot->flight.pitch_turn32 > 20000000) command.move.pitch = -1;
            else if (bot->flight.pitch_turn32 < -20000000) command.move.pitch = 1;
        }
    }
    /* Keep a charged shot until aim and clearance are confirmed. */
    if (inventory->charge && (goal || !target_visible)) command.held |= MATCH_FIRE;
    if (!inventory->reload &&
        (inventory->loaded < weapon->rounds_per_shot || inventory->age == UINT16_MAX)) {
        const MatchInventory *other = &bot->inventory[bot->equipped ^ 1u];
        if (inventory->reserve && inventory->loaded < weapon->capacity) command.pressed |= MATCH_RELOAD;
        else if (other->weapon < MATCH_WEAPONS && other->age != UINT16_MAX &&
                 (other->reserve || other->loaded >= state->rules->weapons[other->weapon].rounds_per_shot))
            command.pressed |= MATCH_SWAP;
    }
    if (((state->tick + actor_id) & 15u) == 7u) command.pressed |= MATCH_PICKUP;
    return command;
}

static unsigned overlapping_actor(const MatchState *state, unsigned moving, const int32_t point[3])
{
    int64_t diameter = 2 * state->rules->hit_radius_q16;
    int32_t height = 2 * state->rules->hit_half_height_q16;
    unsigned i;
    for (i = 0; i < MATCH_ACTORS; ++i) {
        const MatchActor *other = &state->actors[i];
        const int32_t *position = other->flight.current.position;
        int64_t x, y, z;
        if (i == moving || !other->alive || other->vehicle != MATCH_NONE) continue;
        x = (int64_t)position[0] - point[0];
        y = (int64_t)position[1] - point[1];
        z = (int64_t)position[2] - point[2];
        if (z > -height && z < height && x * x + y * y < diameter * diameter) return i;
    }
    return MATCH_NONE;
}

static unsigned legacy_teleporter(const MatchTeleporters *portals, const int32_t eye[3])
{
    enum { RADIUS = 32768, VERTICAL = 49152 };
    const uint8_t *row = portals->rows;
    unsigned selected = MATCH_NONE;
    uint32_t best = RADIUS * RADIUS + 1u;
    for (unsigned i = 0; i < portals->count; ++i, row += TELEPORT_RECORD) {
        int32_t dx = eye[0] - (int32_t)read32(row), dy = eye[1] - (int32_t)read32(row + 4);
        int32_t dz = eye[2] - (int32_t)read32(row + 8);
        if (dx < -RADIUS || dx > RADIUS || dy < -RADIUS || dy > RADIUS ||
            dz < -VERTICAL || dz > VERTICAL) continue;
        uint32_t distance = (uint32_t)(dx * dx) + (uint32_t)(dy * dy);
        if (distance < best) {
            best = distance;
            selected = i;
        }
    }
    return selected;
}

static bool teleporter_radius(const uint8_t *row, const int32_t feet[3], int32_t radius)
{
    int64_t squared = 0;
    for (unsigned axis = 0; axis < 3; ++axis) {
        int32_t delta = feet[axis] - (int32_t)read32(row + axis * 4);
        if (delta < -radius || delta > radius) return false;
        squared += (int64_t)delta * delta;
    }
    return squared <= (int64_t)radius * radius;
}

static unsigned authored_teleporter(const MatchTeleporters *portals, const int32_t feet[3], int32_t radius)
{
    for (unsigned i = 0; i < portals->count; ++i)
        if (teleporter_radius(portals->rows + i * TELEPORT_RECORD, feet, radius)) return i;
    return MATCH_NONE;
}

static void teleport_actor(MatchState *state, unsigned id, unsigned block_ticks[MATCH_ACTORS])
{
    MatchActor *actor = &state->actors[id];
    const MatchTeleporters *portals = state->world.teleporters;
    actor->teleport_blocked = 0;
    if (!actor->alive || actor->vehicle != MATCH_NONE) return;
    unsigned selected;
    if (portals->authored) {
        int32_t feet[3];
        flag_feet(state, id, feet);
        unsigned latched = actor->teleport_delay;
        if (latched && !teleporter_radius(portals->rows + (latched - 1) * TELEPORT_RECORD, feet, Q16_ONE))
            latched = actor->teleport_delay = 0;
        selected = authored_teleporter(portals, feet, Q16_ONE / 2);
        if (selected == MATCH_NONE || selected + 1 == latched) return;
    } else {
        if (actor->teleport_delay > 1) {
            --actor->teleport_delay;
            return;
        }
        selected = legacy_teleporter(portals, actor->flight.current.position);
        if (selected == MATCH_NONE) actor->teleport_delay = 0;
        if (selected == MATCH_NONE || actor->teleport_delay) return;
    }
    const uint8_t *row = portals->rows + selected * TELEPORT_RECORD;
    ViewCamera exit = actor->flight.initial;
    for (unsigned axis = 0; axis < 3; ++axis)
        exit.position[axis] = (int32_t)read32(row + 12 + axis * 4);
    unsigned blocker = overlapping_actor(state, id, exit.position);
    if (blocker != MATCH_NONE ||
        !state->world.teleport_clear(state->world.context, state->world.vehicle_context, exit.position)) {
        actor->teleport_blocked = 1;
        if (portals->authored && blocker != MATCH_NONE) ++block_ticks[blocker];
        return;
    }
    ViewerFlightState next;
    if (portals->authored) {
        if (viewer_flight_initialize(&exit, &next) != VIEWER_FLIGHT_OK) return;
        /* Source facing turns counterclockwise; flight yaw turns toward screen right. */
        next.yaw_turn32 = actor->flight.yaw_turn32 - read32(row + 24);
        next.pitch_turn32 = actor->flight.pitch_turn32;
        const ViewerFlightCommand idle = {0};
        const ViewerFlightRates rates = {1, 1, (1u << 30) - 1};
        if (viewer_flight_step(&next, &idle, &rates, 0, &exit) != VIEWER_FLIGHT_OK) return;
    } else {
        int32_t cosine = (int32_t)read32(row + 24), sine = (int32_t)read32(row + 28);
        const int32_t unit = INT32_C(1073741824);
        if (cosine < -unit || cosine > unit || sine < -unit || sine > unit) return;
        exit = (ViewCamera){{exit.position[0], exit.position[1], exit.position[2]},
                           {sine, -cosine, 0, 0, 0, unit, cosine, sine, 0}};
        if (viewer_flight_initialize(&exit, &next) != VIEWER_FLIGHT_OK) return;
    }
    actor->flight = next;
    actor->ground_probe_pending = 1;
    actor->vz_q16 = 0;
    actor->fall_peak_z = actor->flight.current.position[2];
    if (portals->authored) {
        int32_t feet[3];
        flag_feet(state, id, feet);
        unsigned latch = authored_teleporter(portals, feet, Q16_ONE);
        actor->teleport_delay = latch == MATCH_NONE ? 0 : (uint8_t)(latch + 1);
    } else actor->teleport_delay = MATCH_HZ + 1;
    actor->tracker_motion = TRACKER_TICKS;
    actor->bot_blocked = actor->bot_escape = 0;
    actor->bot_waypoint = actor->bot_previous_waypoint = MATCH_MAX_SPAWNS;
    event(state, MATCH_EVENT_TELEPORT, id, MATCH_NONE, MATCH_NONE);
}

static void bot_motion_result(MatchActor *actor, const ViewerFlightCommand *command,
                              bool moved, bool forward_progress)
{
    if (actor->role != MATCH_BOT) return;
    if (actor->bot_escape) {
        --actor->bot_escape;
        return;
    }
    if (command->forward > 0) {
        if (forward_progress) actor->bot_blocked = 0;
        else if (actor->bot_blocked < 6) ++actor->bot_blocked;
        return;
    }
    if (!moved && command->strafe) {
        actor->bot_side = (int8_t)-actor->bot_side;
        actor->bot_strafe_ticks = 16;
    }
    if (moved) actor->bot_blocked = 0;
}

int32_t match_team_score(const MatchState *state, unsigned team)
{
    if (team >= 2) return 0;
    if (state->config.mode == MATCH_CTF) return state->captures[team];
    int32_t score = 0;
    for (unsigned i = 0; i < MATCH_ACTORS; ++i)
        if (state->actors[i].role != MATCH_INACTIVE && state->config.teams[i] == team)
            score += state->actors[i].score;
    return score;
}

static void finish_if_needed(MatchState *state)
{
    if (state->config.weapon_test) return;
    unsigned i, winner = MATCH_NONE;
    bool finished = state->config.time_limit_ticks && state->tick >= state->config.time_limit_ticks;
    int32_t top = INT32_MIN;
    bool teams = match_is_team(&state->config);
    unsigned entrants = teams ? 2 : MATCH_ACTORS;
    for (i = 0; i < entrants; ++i) {
        const MatchActor *actor = &state->actors[i];
        if (!teams && actor->role == MATCH_INACTIVE) continue;
        int32_t score = teams ? match_team_score(state, i) : actor->score;
        if (state->config.score_limit && score >= state->config.score_limit) finished = true;
        if (score > top) {
            top = score;
            winner = i;
        } else if (score == top) winner = MATCH_NONE;
    }
    if (finished) {
        state->phase = MATCH_RESULTS;
        state->winner = (uint8_t)winner;
        event(state, MATCH_EVENT_FINISH, winner, MATCH_NONE, MATCH_NONE);
    }
}

static void update_body_pose(MatchActor *actor, const ViewerFlightCommand *command,
                             bool moved, uint32_t tick)
{
    unsigned weapon = actor->inventory[actor->equipped].weapon;
    uint8_t idle = idle_body_pose(weapon), pose = idle;
    if (moved) {
        if (command->forward) pose = command->forward > 0 ? MATCH_BODY_MOVE_FORWARD : MATCH_BODY_MOVE_BACK;
        else if (command->strafe) pose = command->strafe > 0 ? MATCH_BODY_MOVE_RIGHT : MATCH_BODY_MOVE_LEFT;
        if (idle == MATCH_BODY_PISTOL_IDLE && pose >= MATCH_BODY_MOVE_FORWARD)
            pose += MATCH_BODY_PISTOL_FORWARD - MATCH_BODY_MOVE_FORWARD;
    }
    if (actor->body_pose != pose) {
        actor->body_pose = pose;
        actor->body_pose_started = tick;
    }
}

static bool tracker_moving(const int32_t before[3], const int32_t after[3])
{
    /* The Xbox and PC default HUD use 0.0002 squared units per second.
       At 30 Hz the first whole squared Q16 displacement above it is 955. */
    unsigned square = 0;
    for (unsigned axis = 0; axis < 3; ++axis) {
        int32_t delta = after[axis] - before[axis];
        if (delta >= 31 || delta <= -31) return true;
        square += (unsigned)(delta * delta);
    }
    return square >= 955;
}

static void apply_fall_damage(MatchState *state, unsigned actor_id, int32_t land_speed_q16)
{
    if (land_speed_q16 <= MATCH_FALL_SAFE_Q16) return;
    uint32_t excess = (uint32_t)(land_speed_q16 - MATCH_FALL_SAFE_Q16);
    uint32_t total = (uint32_t)state->rules->health_q8 + state->rules->shield_q8;
    unsigned dmg = (unsigned)((excess * total) >> 13);
    if (!dmg) return;
    event_ex(state, MATCH_EVENT_FALL_DAMAGE, actor_id, MATCH_NONE, MATCH_NONE, 0,
             state->actors[actor_id].flight.current.position, NULL);
    damage_actor(state, actor_id, MATCH_NONE, dmg, false);
}

static void step_vertical_physics(MatchState *state, unsigned actor_id, bool jump_req,
                                  bool crouch_toggle, bool moved)
{
    MatchActor *actor = &state->actors[actor_id];
    int32_t *pos = actor->flight.current.position;
    if (crouch_toggle) {
        if (!actor->crouched) {
            actor->crouched = 1;
            pos[2] -= MATCH_CROUCH_DROP_Q16;
            actor->jump_floor_z -= MATCH_CROUCH_DROP_Q16;
        } else {
            int32_t raised[3] = {pos[0], pos[1], pos[2] + MATCH_CROUCH_DROP_Q16};
            bool clear_head = state->world.can_stand
                              ? state->world.can_stand(state->world.context, raised)
                              : !state->world.blocked(state->world.context, pos, raised);
            if (bounded_position(raised) && clear_head) {
                actor->crouched = 0;
                pos[2] = raised[2];
                actor->jump_floor_z += MATCH_CROUCH_DROP_Q16;
            }
        }
    }

    bool do_jump = jump_req && actor->grounded;
    if (do_jump) actor->jump_buf = 0;
    int32_t land_speed = 0;
    if (state->world.vertical_step) {
        if (moved) actor->ground_probe_pending = 1;
        /* Always settle on tick 1; thereafter skip redundant downward capsule sweeps
           while resting on static ground and pace walk drop probes to 10 Hz. */
        if (state->tick > 1u && actor->grounded && actor->vz_q16 == 0 && !do_jump && !crouch_toggle) {
            bool skip_probe = (((state->tick + actor_id) & (actor->role == MATCH_BOT ? 3u : 1u)) != 0u);
            if (!actor->ground_probe_pending || skip_probe) return;
        }
        actor->ground_probe_pending = !state->world.vertical_step(state->world.context, pos, &actor->vz_q16,
                                   do_jump, actor->crouched != 0,
                                   &actor->grounded, &land_speed);
        if (land_speed > 0) apply_fall_damage(state, actor_id, land_speed);
        return;
    }

    /* Lightweight fallback vertical physics when no BSP vertical_step is provided. */
    if (do_jump) {
        actor->jump_floor_z = pos[2];
        actor->fall_peak_z = pos[2];
        actor->vz_q16 = MATCH_JUMP_VEL_Q16;
        actor->grounded = 0;
    }
    if (!actor->grounded || actor->vz_q16 != 0) {
        int32_t next[3] = {pos[0], pos[1], pos[2] + actor->vz_q16};
        if (actor->vz_q16 > 0 && (!bounded_position(next) ||
            state->world.blocked(state->world.context, pos, next))) {
            actor->vz_q16 = 0;
        } else if (actor->vz_q16 < 0 && next[2] <= actor->jump_floor_z) {
            land_speed = -actor->vz_q16;
            pos[2] = actor->jump_floor_z;
            actor->vz_q16 = 0;
            actor->grounded = 1;
            apply_fall_damage(state, actor_id, land_speed);
        } else if (bounded_position(next)) {
            pos[2] = next[2];
            if (pos[2] > actor->fall_peak_z) actor->fall_peak_z = pos[2];
        }
        if (!actor->grounded) {
            actor->vz_q16 -= MATCH_GRAVITY_Q16;
            if (actor->vz_q16 < MATCH_TERMINAL_VEL_Q16) actor->vz_q16 = MATCH_TERMINAL_VEL_Q16;
        }
    }
}

static MATCH_NOINLINE void update_reticle(const MatchState *state, unsigned actor_id)
{
    MatchActor *actor = (MatchActor *)&state->actors[actor_id];
    if (actor->role != MATCH_HUMAN || !actor->alive) {
        actor->reticle_state = MATCH_RETICLE_NEUTRAL;
        return;
    }
    const MatchWeaponRule *weapon = &state->rules->weapons[actor->inventory[actor->equipped].weapon];
    int32_t end[3], impact[3];
    const ViewCamera *cam = &actor->flight.current;
    for (unsigned axis = 0; axis < 3; ++axis)
        end[axis] = cam->position[axis] + (int32_t)(((int64_t)cam->basis[6 + axis] * weapon->reach_q16) >> 30);
    unsigned hit = trace_actor_ex(state, actor_id, cam->position, end, impact, NULL, NULL);
    if (hit == MATCH_NONE) {
        hit = aim_assist_target(state, actor_id, cam, weapon->reach_q16, NULL);
    }
    if (hit == MATCH_NONE) {
        actor->reticle_state = MATCH_RETICLE_NEUTRAL;
    } else if (match_is_team(&state->config) && state->config.teams[hit] == state->config.teams[actor_id]) {
        actor->reticle_state = MATCH_RETICLE_ALLY;
    } else if (state->actors[hit].camo_ticks && !state->actors[hit].tracker_motion) {
        actor->reticle_state = MATCH_RETICLE_NEUTRAL;
    } else {
        actor->reticle_state = MATCH_RETICLE_ENEMY;
    }
}

void match_step_serviced(MatchState *state, const MatchCommand commands[MATCH_ACTORS],
                         void (*service)(void *), void *context)
{
    MatchCommand applied[MATCH_ACTORS];
    int32_t previous[MATCH_ACTORS][3];
    uint8_t vehicle_flags[MATCH_ACTORS] = {0};
    uint8_t moved_actors[MATCH_ACTORS] = {0};
    bool bot_los_verified[MATCH_ACTORS] = {0};
    bool picked_up[MATCH_ACTORS] = {0};
    unsigned i;
    if (!state || !state->rules || state->phase != MATCH_RUNNING || !commands) return;
    ++state->tick;
    bool can_stagger_bots = state->tick > 2u && state->world.move_crouched && state->world.set_turn_rate;
    for (i = 0; i < MATCH_DROPS; ++i) {
        if (state->drops[i].active && state->drops[i].ttl && --state->drops[i].ttl == 0)
            state->drops[i].active = 0;
    }
    for (i = 0; i < MATCH_ACTORS; ++i) {
        if (service) service(context);
        MatchActor *actor = &state->actors[i];
        if (actor->role == MATCH_INACTIVE) continue;
        if (!actor->alive) {
            if (state->world.vehicle_step && actor->vehicle != MATCH_NONE) {
                const MatchCommand idle = {0};
                state->world.vehicle_step(state->world.vehicle_context, state, i, &idle);
            }
            if (actor->respawn_ticks) {
                unsigned remaining = actor->respawn_ticks--;
                if (actor->role == MATCH_HUMAN && remaining <= 3 * MATCH_HZ && remaining % MATCH_HZ == 0)
                    event(state, MATCH_EVENT_RESPAWN_COUNTDOWN, i, MATCH_NONE, MATCH_NONE);
            }
            if (!actor->respawn_ticks) spawn_actor(state, i, service, context);
        }
        if (!actor->alive) continue;
        previous[i][0] = actor->flight.current.position[0];
        previous[i][1] = actor->flight.current.position[1];
        previous[i][2] = actor->flight.current.position[2];
        if (actor->bot_detour_cd) --actor->bot_detour_cd;
        bool move_skipped = can_stagger_bots && actor->role == MATCH_BOT &&
                            actor->vehicle == MATCH_NONE && (((state->tick + i) & 1u) != 0u);
        applied[i] = actor->role == MATCH_BOT ? bot_command(state, i, move_skipped, &bot_los_verified[i]) : commands[i];
        if (state->config.mode == MATCH_CTF && state->flags[state->config.teams[i] ^ 1u].carrier == i) {
            applied[i].held &= MATCH_CROUCH;
            applied[i].pressed &= MATCH_SWAP | MATCH_MELEE | MATCH_JUMP | MATCH_CROUCH;
        }
        if (state->config.mode == MATCH_ODDBALL && state->ball.carrier == i) {
            applied[i].held &= MATCH_CROUCH;
            applied[i].pressed &= MATCH_SWAP | MATCH_MELEE | MATCH_JUMP | MATCH_CROUCH;
        }
        if (actor->tracker_motion) --actor->tracker_motion;
        if (!(applied[i].held & MATCH_FIRE)) actor->pistol_mode_lock = 0;
        if (actor->pistol_mode_ticks) --actor->pistol_mode_ticks;
        if (actor->pistol_bloom_ticks) --actor->pistol_bloom_ticks;
        if (actor->hit_confirm_ticks && --actor->hit_confirm_ticks == 0)
            actor->hit_confirm_kind = 0;
        /* Decay visual/HUD feedback timers. */
        if (actor->shield_hit_ticks) --actor->shield_hit_ticks;
        if (actor->shield_pop_ticks) --actor->shield_pop_ticks;
        if (actor->screen_flash_ticks && --actor->screen_flash_ticks == 0)
            actor->screen_flash_kind = MATCH_FLASH_NONE;
        if (actor->recoil_kick) --actor->recoil_kick;
        if (actor->pump_rack_ticks) --actor->pump_rack_ticks;
        if (actor->bolt_ticks) --actor->bolt_ticks;
        if (actor->reload_dip_ticks) --actor->reload_dip_ticks;
        if (actor->melee_lunge_ticks) --actor->melee_lunge_ticks;
        for (unsigned d = 0; d < 4; ++d) {
            if (actor->damage_dir_ticks[d] && --actor->damage_dir_ticks[d] == 0)
                actor->damage_dir_mask &= (uint8_t)~(1u << d);
        }
        if (actor->needle_timer && --actor->needle_timer == 0 && actor->embedded_needles) {
            unsigned count = actor->embedded_needles;
            unsigned owner = actor->needle_owner;
            int32_t center[3];
            actor_center(state->rules, actor, center);
            actor->embedded_needles = 0;
            actor->needle_owner = MATCH_NONE;
            unsigned pop_dmg = (state->rules->shield_q8 >> 4) * count;
            event_ex(state, MATCH_EVENT_IMPACT, owner, MATCH_WEAPON_NEEDLER, MATCH_NONE, 0, center, NULL);
            damage_actor_ex(state, i, owner, pop_dmg, false, center, false, false);
        }
        if (actor->shield_q8 > actor->shield_trail) actor->shield_trail = actor->shield_q8;
        else if (actor->shield_trail > actor->shield_q8 && !actor->shield_hit_ticks) {
            unsigned step = state->rules->shield_restore_q8 > 128u ? state->rules->shield_restore_q8 : 128u;
            actor->shield_trail = actor->shield_trail > actor->shield_q8 + step ?
                                  (uint16_t)(actor->shield_trail - step) : actor->shield_q8;
        }
    }
    for (i = 0; i < MATCH_ACTORS; ++i) {
        MatchActor *actor = &state->actors[i];
        ViewerFlightState next;
        actor->move_delta[0] = actor->move_delta[1] = actor->move_delta[2] = 0;
        if (service) service(context);
        if (!actor->alive) continue;
        if (state->world.vehicle_step) {
            vehicle_flags[i] = state->world.vehicle_step(state->world.vehicle_context, state, i, &applied[i]);
            if (vehicle_flags[i] & MATCH_VEHICLE_MOVE) {
                actor->crouched = 0;
                actor->zoom_level = 0;
                actor->vz_q16 = 0;
                actor->grounded = 1;
                actor->ground_probe_pending = 1;
            }
        }
        if (!(vehicle_flags[i] & MATCH_VEHICLE_MOVE)) {
            const ViewerFlightCommand *command = &applied[i].move;
            bool bot_stagger = can_stagger_bots && actor->role == MATCH_BOT;
            if (bot_stagger && (((state->tick + i) & 1u) != 0u)) {
                moved_actors[i] = 2u;
            } else {
                bool moved = false, forward_progress = false;
                next = actor->flight;
                if (state->world.set_turn_rate)
                    state->world.set_turn_rate(state->world.context,
                                               bot_stagger ? 1u : applied[i].turn_rate_q32);
                bool step_ok = state->world.move_crouched
                               ? state->world.move_crouched(state->world.context, &next, command, actor->crouched != 0)
                               : state->world.move(state->world.context, &next, command);
                if (state->world.set_turn_rate) state->world.set_turn_rate(state->world.context, 0u);
                if (step_ok && bounded_position(next.current.position)) {
                    const int32_t *before = actor->flight.current.position;
                    const int32_t *fwd = &actor->flight.current.basis[6];
                    moved = next.current.position[0] != before[0] || next.current.position[1] != before[1];
                    if ((moved || next.current.position[2] > before[2]) &&
                        overlapping_actor(state, i, next.current.position) != MATCH_NONE) {
                        next.current.position[0] = before[0];
                        next.current.position[1] = before[1];
                        next.current.position[2] = before[2];
                        moved = false;
                    }
                    if (moved && command->forward > 0) {
                        int64_t prog = ((int64_t)(next.current.position[0] - before[0]) * fwd[0] +
                                        (int64_t)(next.current.position[1] - before[1]) * fwd[1]) >> 30;
                        forward_progress = prog >= 1536;
                    }
                    actor->move_delta[0] = next.current.position[0] - before[0];
                    actor->move_delta[1] = next.current.position[1] - before[1];
                    actor->move_delta[2] = next.current.position[2] - before[2];
                    actor->flight = next;
                }
                bot_motion_result(actor, command, moved, forward_progress);
                if (bot_stagger && actor->bot_escape) --actor->bot_escape;
                moved_actors[i] = (uint8_t)moved;
                if (moved && actor->grounded) actor->walk_bob_phase = (uint8_t)(actor->walk_bob_phase + 1u);
            }
        }
        if (actor->shield_delay) {
            --actor->shield_delay;
        } else if (actor->shield_q8 < state->rules->shield_q8) {
            if (!actor->shield_recharge_ticks) {
                actor->screen_flash_kind = MATCH_FLASH_RECHARGE;
                actor->screen_flash_ticks = 8;
                event(state, MATCH_EVENT_SHIELD_RECHARGE, i, MATCH_NONE, MATCH_NONE);
                actor->shield_recharge_ticks = 1;
            } else if (actor->shield_recharge_ticks < 18) {
                ++actor->shield_recharge_ticks;
            } else if (actor->shield_recharge_ticks == 18) {
                actor->shield_recharge_ticks = 255;
            }
            unsigned shield = actor->shield_q8 + state->rules->shield_restore_q8;
            actor->shield_q8 = (uint16_t)(shield > state->rules->shield_q8 ? state->rules->shield_q8 : shield);
            if (actor->shield_q8 == state->rules->shield_q8) actor->shield_recharge_ticks = 0;
        } else {
            actor->shield_recharge_ticks = 0;
        }
        if (actor->melee_delay) --actor->melee_delay;
        inventory_tick(state, i, &actor->inventory[0], actor->equipped == 0);
        inventory_tick(state, i, &actor->inventory[1], actor->equipped == 1);
    }
    if (state->world.teleporters) {
        unsigned block_ticks[MATCH_ACTORS] = {0};
        for (i = 0; i < MATCH_ACTORS; ++i) teleport_actor(state, i, block_ticks);
        for (i = 0; i < MATCH_ACTORS; ++i) {
            MatchActor *actor = &state->actors[i];
            if (service) service(context);
            if (!actor->alive) continue;
            if (!block_ticks[i]) {
                if (actor->telefrag_ticks) --actor->telefrag_ticks;
                continue;
            }
            unsigned ticks = actor->telefrag_ticks + block_ticks[i];
            if (ticks >= 3 * MATCH_HZ) {
                damage_actor(state, i, MATCH_NONE, UINT32_MAX, false);
                actor->telefragged = !actor->alive;
            } else actor->telefrag_ticks = (uint8_t)ticks;
        }
    }
    if (service) service(context);
    projectiles_step(state);
    for (i = 0; i < MATCH_ACTORS; ++i) {
        if (service) service(context);
        MatchActor *actor = &state->actors[i];
        if (!actor->alive) continue;
        powerup_step(state, i);
        if (vehicle_flags[i] & MATCH_VEHICLE_ACTIONS) {
            actor->fire_buf = actor->melee_buf = actor->grenade_buf = actor->jump_buf = 0;
        } else {
            if (actor->role == MATCH_HUMAN) {
                bool mode_toggle = actor->inventory[actor->equipped].weapon == MATCH_WEAPON_PISTOL &&
                                   (applied[i].pressed & MATCH_FIRE_MODE);
                if ((applied[i].pressed & MATCH_FIRE) && !mode_toggle) actor->fire_buf = MATCH_INPUT_BUF_TICKS;
                if (applied[i].pressed & MATCH_MELEE) actor->melee_buf = MATCH_INPUT_BUF_TICKS;
                if (applied[i].pressed & MATCH_GRENADE) actor->grenade_buf = MATCH_INPUT_BUF_TICKS;
                if (applied[i].pressed & (MATCH_RELOAD | MATCH_SWAP | MATCH_NEXT_WEAPON)) actor->fire_buf = 0;
            }
            if (state->config.mode == MATCH_ODDBALL && state->ball.carrier == i)
                ball_actions(state, i, applied[i]);
            else if (state->config.mode == MATCH_CTF &&
                     state->flags[state->config.teams[i] ^ 1u].carrier == i)
                flag_actions(state, i, applied[i]);
            else {
                if (actor->role == MATCH_BOT) {
                    const MatchInventory *inv = &actor->inventory[actor->equipped];
                    const MatchWeaponRule *w = &state->rules->weapons[inv->weapon];
                    bool releasing_charge = inv->charge && w->charge_ticks && !(applied[i].held & MATCH_FIRE);
                    bool firing_now = !inv->cooldown && !inv->reload && !inv->overheated &&
                                      ((applied[i].held | applied[i].pressed) & MATCH_FIRE);
                    bool act_combat = releasing_charge || firing_now ||
                                      (applied[i].pressed & (MATCH_GRENADE | MATCH_MELEE));
                    if (act_combat) {
                        /* Strict post-move BSP LOS guard: never fire/release charge/throw/melee into a wall. */
                        bool clear_shot = false;
                        if (actor->bot_target < MATCH_ACTORS && state->actors[actor->bot_target].alive) {
                            unsigned tgt = actor->bot_target;
                            if (bot_los_verified[i] && actor->bot_target_los &&
                                !(moved_actors[i] & 1u) && !(moved_actors[tgt] & 1u)) {
                                clear_shot = true;
                            } else {
                                int32_t center[3];
                                actor_center(state->rules, &state->actors[tgt], center);
                                clear_shot = !state->world.blocked(state->world.context,
                                                                   actor->flight.current.position, center);
                            }
                        }
                        if (!clear_shot) {
                            actor->bot_target_los = 0;
                            applied[i].pressed &= (uint16_t)~(MATCH_FIRE | MATCH_GRENADE | MATCH_MELEE);
                            if (w->charge_ticks && inv->charge)
                                applied[i].held |= MATCH_FIRE;
                            else
                                applied[i].held &= (uint16_t)~MATCH_FIRE;
                        } else if ((applied[i].pressed & MATCH_GRENADE) &&
                                   !bot_muzzle_clear(state, &actor->flight.current, 81920)) {
                            applied[i].pressed &= (uint16_t)~MATCH_GRENADE;
                        }
                    }
                }
                picked_up[i] = actions(state, i, applied[i]);
            }
        }
        if (!(vehicle_flags[i] & MATCH_VEHICLE_MOVE) && actor->alive) {
            if (actor->role == MATCH_HUMAN && !picked_up[i] && (applied[i].pressed & MATCH_JUMP))
                actor->jump_buf = MATCH_INPUT_BUF_TICKS;
            bool jump_req = actor->role == MATCH_HUMAN ? (actor->jump_buf != 0)
                                                       : (!picked_up[i] && ((applied[i].pressed & MATCH_JUMP) != 0));
            bool crouch_toggle = (applied[i].pressed & MATCH_CROUCH) != 0;
            step_vertical_physics(state, i, jump_req, crouch_toggle,
                                  (moved_actors[i] & 1u) != 0u || actor->move_delta[2] != 0);
        }
        if (!actor->alive) continue;
        if (actor->fire_buf) --actor->fire_buf;
        if (actor->melee_buf) --actor->melee_buf;
        if (actor->grenade_buf) --actor->grenade_buf;
        if (actor->jump_buf) --actor->jump_buf;
        const int32_t *position = actor->flight.current.position;
        /* Crouching suppresses motion-tracker walk blip (firing/throwing still registers!). */
        if ((!actor->crouched && tracker_moving(previous[i], position)) ||
            (!(vehicle_flags[i] & MATCH_VEHICLE_ACTIONS) && (applied[i].held & MATCH_FIRE)))
            actor->tracker_motion = TRACKER_TICKS;
        if (!(moved_actors[i] & 2u))
            update_body_pose(actor, &applied[i].move, (moved_actors[i] & 1u) != 0u, state->tick);
        if (actor->role == MATCH_HUMAN && (!can_stagger_bots || (((state->tick + i) & 1u) == 0u)))
            update_reticle(state, i);
    }
    if (state->config.mode == MATCH_CTF) update_flags(state);
    if (state->config.mode == MATCH_ODDBALL) update_ball(state);
    if (state->config.mode == MATCH_KOTH) update_koth(state);
    finish_if_needed(state);
}

void match_step(MatchState *state, const MatchCommand commands[MATCH_ACTORS])
{
    match_step_serviced(state, commands, NULL, NULL);
}
