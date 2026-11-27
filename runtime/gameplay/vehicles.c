#include "vehicles.h"

enum {
    VEHICLE_HEADER = 16, VEHICLE_RULE_V1_ROW = 176, VEHICLE_RULE_V2_ROW = 240,
    VEHICLE_SECONDARY_ROW = 56, VEHICLE_SECONDARIES = 2, VEHICLE_PLACEMENT_ROW = 32,
    SEAT_LOCKED = 2, SEAT_DRIVER = 4, SEAT_NEEDS_DRIVER = 512,
    SUPPRESS_WALK = MATCH_VEHICLE_MOVE | MATCH_VEHICLE_ACTIONS,
    Q16 = 65536, MAX_COORDINATE = 1 << 28,
    BANSHEE_PITCH_STEP = 0x01c00000,
    BANSHEE_PITCH_MAX = 0x20000000,
    DRIVER_PITCH_STEP = 0x01400000,
    DRIVER_PITCH_MAX = 0x10000000,
    GHOST_PITCH_MAX = 0x12000000,
    SCORPION_PITCH_MAX = 0x14000000,
    TURRET_PITCH_MIN = -0x12000000,
    TURRET_PITCH_MAX = 0x1c000000,
    TURRET_YAW_MIN = 0x02600000u,
    GROUND_STEP_UP_Q16 = 20480,
    GROUND_SLOPE_COS_Q30 = 759250125,
    GROUND_DROP_STEP_Q16 = Q16 / 4,
    GROUND_FALL_STEP_Q16 = Q16 / 6
};

typedef struct {
    int32_t pivot_z_q16, back_q16, up_q16;
} ChaseSpec;

static uint16_t word(const uint8_t *p)
{
    return (uint16_t)((uint16_t)p[0] << 8 | p[1]);
}

static uint32_t dword(const uint8_t *p)
{
    return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3];
}

static bool bounded(const int32_t position[3])
{
    unsigned i;
    for (i = 0; i < 3; ++i) if (position[i] < -MAX_COORDINATE || position[i] > MAX_COORDINATE) return false;
    return true;
}

#ifndef __sh__
static bool secondary_valid(const uint8_t *p)
{
    if (!word(p) || !word(p + 2) || word(p + 8) > word(p + 4) || word(p + 12) > word(p + 4) ||
        (word(p + 8) && !word(p + 10)) || p[14] > 1 || !p[15] || p[15] > 2 ||
        !dword(p + 16) || dword(p + 16) > MAX_COORDINATE || dword(p + 20) > MAX_COORDINATE ||
        dword(p + 24) > MAX_COORDINATE || dword(p + 28) > Q16 ||
        ((dword(p + 24) || dword(p + 28)) && !dword(p + 20))) return false;
    for (unsigned i = 0; i < 6; ++i) {
        int32_t coordinate = (int32_t)dword(p + 32 + i * 4);
        if (coordinate < -16 * Q16 || coordinate > 16 * Q16 ||
            (i >= p[15] * 3u && coordinate)) return false;
    }
    return true;
}
#endif

bool game_vehicle_rules_open(const uint8_t *packet, size_t bytes, GameVehicleRule out[GAME_VEHICLE_TYPES])
{
    unsigned i, j, stride;
    if (!packet || !out || bytes < VEHICLE_HEADER || dword(packet + 8) != bytes ||
        dword(packet + 12) != GAME_VEHICLE_TYPES) return false;
#ifdef __sh__
    bool secondary = true, modern = true;
    if (dword(packet) != 0x47565233u || dword(packet + 4) != 3) return false;
#else
    bool secondary = dword(packet) == 0x47565233u && dword(packet + 4) == 3;
    bool modern = secondary || (dword(packet) == 0x47565232u && dword(packet + 4) == 2);
    if (!modern && (dword(packet) != 0x47565231u || dword(packet + 4) != 1)) return false;
#endif
    stride = modern ? VEHICLE_RULE_V2_ROW : VEHICLE_RULE_V1_ROW;
    unsigned fixed = VEHICLE_HEADER + GAME_VEHICLE_TYPES * stride;
    if (bytes != fixed + (secondary ? VEHICLE_SECONDARIES * VEHICLE_SECONDARY_ROW : 0)) return false;
#ifndef __sh__
    if (secondary) for (i = 0; i < VEHICLE_SECONDARIES; ++i)
        if (!secondary_valid(packet + fixed + i * VEHICLE_SECONDARY_ROW)) return false;
    for (i = 0; i < GAME_VEHICLE_TYPES; ++i) {
        const uint8_t *row = packet + VEHICLE_HEADER + i * stride;
        if (dword(row) > 6 || !dword(row + 4) || dword(row + 4) > 16 * Q16 ||
            !word(row + 24) || word(row + 24) > GAME_VEHICLE_SEATS || row[30] > 1 || row[31] ||
            dword(row + 32) > MAX_COORDINATE || dword(row + 36) > MAX_COORDINATE ||
            dword(row + 40) > MAX_COORDINATE || (dword(row + 40) && !dword(row + 36)) ||
            (word(row + 26) && (!word(row + 28) || !dword(row + 32))) ||
            word(row + 48) > word(row + 44) || word(row + 52) > word(row + 44) ||
            (word(row + 48) && !word(row + 50)) || word(row + 54)) return false;
        for (j = 8; j < 24; j += 4) if (dword(row + j) > 4 * Q16) return false;
        for (j = 0; j < GAME_VEHICLE_SEATS; ++j) {
            const uint8_t *seat = row + 56 + j * 20;
            int32_t camera[3] = {(int32_t)dword(seat), (int32_t)dword(seat + 4), (int32_t)dword(seat + 8)};
            if (!bounded(camera) || dword(seat + 12) > 0x40000000u || (word(seat + 16) & ~0x7ffu) ||
                word(seat + 18)) return false;
        }
        if (modern) {
            const uint8_t *muzzle = row + VEHICLE_RULE_V1_ROW;
            if (!muzzle[0] || muzzle[0] > 4 || muzzle[1] > 1 || word(muzzle + 2)) return false;
            for (j = 0; j < 15; ++j) {
                int32_t coordinate = (int32_t)dword(muzzle + 4 + 4 * j);
                if (coordinate < -16 * Q16 || coordinate > 16 * Q16 ||
                    (j >= 3u * (muzzle[0] + 1u) && coordinate)) return false;
            }
        }
    }
#endif
    for (i = 0; i < GAME_VEHICLE_TYPES; ++i) {
        const uint8_t *row = packet + VEHICLE_HEADER + i * stride;
        GameVehicleRule *rule = &out[i];
        rule->secondary = (GameVehicleSecondary){0};
        rule->source_type = dword(row);
        rule->radius_q16 = (int32_t)dword(row + 4);
        rule->forward_q16 = (int32_t)dword(row + 8);
        rule->reverse_q16 = (int32_t)dword(row + 12);
        rule->accel_q16 = (int32_t)dword(row + 16);
        rule->decel_q16 = (int32_t)dword(row + 20);
        rule->seat_count = word(row + 24);
        rule->gun_damage_q8 = word(row + 26);
        rule->gun_interval = word(row + 28);
        rule->gun_auto = row[30];
        rule->gun_reach_q16 = (int32_t)dword(row + 32);
        rule->gun_step_q16 = (int32_t)dword(row + 36);
        rule->gun_blast_q16 = (int32_t)dword(row + 40);
        rule->gun_capacity = word(row + 44);
        rule->gun_reserve = word(row + 46);
        rule->gun_rounds = word(row + 48);
        rule->gun_reload_ticks = word(row + 50);
        rule->gun_refill = word(row + 52);
        const uint8_t *muzzle = row + VEHICLE_RULE_V1_ROW;
        rule->muzzle_count = modern ? muzzle[0] : 0;
        rule->muzzle_articulated = modern ? muzzle[1] : 0;
        if (modern) for (j = 0; j < 3; ++j) {
            rule->muzzle_pivot[j] = (int32_t)dword(muzzle + 4 + j * 4);
            for (unsigned k = 0; k < 4; ++k)
                rule->muzzles[k][j] = (int32_t)dword(muzzle + 16 + k * 12 + j * 4);
        }
        for (j = 0; j < GAME_VEHICLE_SEATS; ++j) {
            const uint8_t *seat = row + 56 + j * 20;
            rule->seats[j] = (GameVehicleSeat){
                .camera = {(int32_t)dword(seat), (int32_t)dword(seat + 4), (int32_t)dword(seat + 8)},
                .yaw_per_tick = dword(seat + 12), .flags = word(seat + 16)
            };
        }
    }
    if (secondary) for (i = 0; i < VEHICLE_SECONDARIES; ++i) {
        const uint8_t *p = packet + fixed + i * VEHICLE_SECONDARY_ROW;
        GameVehicleSecondary *rule = &out[GAME_VEHICLE_SCORPION + i].secondary;
        *rule = (GameVehicleSecondary){
            .damage_q8 = word(p), .interval = word(p + 2),
            .capacity = word(p + 4), .reserve = word(p + 6), .rounds = word(p + 8),
            .reload_ticks = word(p + 10), .refill = word(p + 12), .automatic = p[14], .muzzle_count = p[15],
            .reach_q16 = (int32_t)dword(p + 16), .step_q16 = (int32_t)dword(p + 20),
            .blast_q16 = (int32_t)dword(p + 24), .gravity_q16 = (int32_t)dword(p + 28)
        };
        for (j = 0; j < 6; ++j) rule->muzzles[j / 3][j % 3] = (int32_t)dword(p + 32 + j * 4);
    }
    return true;
}

bool game_vehicles_open_mode(const uint8_t *packet, size_t bytes,
                             const GameVehicleRule rules[GAME_VEHICLE_TYPES],
                             MatchMode mode, bool include_allowed, GameVehicles *out)
{
    unsigned i, count;
    if (mode != MATCH_SLAYER && mode != MATCH_CTF && mode != MATCH_ODDBALL && mode != MATCH_KOTH) return false;
    unsigned default_bit = mode == MATCH_CTF ? 2u : mode == MATCH_KOTH ? 4u : mode == MATCH_ODDBALL ? 8u : 1u;
    unsigned spawn_bits = default_bit | (include_allowed ? default_bit << 8 : 0);
    if (!packet || !rules || !out || bytes < VEHICLE_HEADER || dword(packet) != 0x47565031u ||
        dword(packet + 4) != 1 || dword(packet + 8) != bytes ||
        dword(packet + 12) > GAME_VEHICLE_MAX) return false;
    count = dword(packet + 12);
    if (bytes != VEHICLE_HEADER + VEHICLE_PLACEMENT_ROW * count) return false;
    for (i = 0; i < count; ++i) {
        const uint8_t *row = packet + VEHICLE_HEADER + VEHICLE_PLACEMENT_ROW * i;
        int32_t position[3] = {(int32_t)dword(row), (int32_t)dword(row + 4), (int32_t)dword(row + 8)};
        if (!bounded(position) || row[28] >= GAME_VEHICLE_TYPES) return false;
    }
    out->rules = rules;
    out->count = (uint16_t)count;
    for (i = 0; i < count; ++i) {
        const uint8_t *row = packet + VEHICLE_HEADER + VEHICLE_PLACEMENT_ROW * i;
        uint16_t flags = word(row + 26);
        GameVehicle *v = &out->vehicles[i];
        unsigned seat;
        uint32_t yaw = dword(row + 12);
        *v = (GameVehicle){
            .position = {(int32_t)dword(row), (int32_t)dword(row + 4), (int32_t)dword(row + 8)},
            .yaw = yaw, .pitch = dword(row + 16), .roll = dword(row + 20), .turret_yaw = yaw,
            .source_index = word(row + 30), .kind = row[28],
            .gun_loaded = rules[row[28]].gun_capacity, .gun_reserve = rules[row[28]].gun_reserve,
            .secondary_loaded = rules[row[28]].secondary.capacity, .secondary_reserve = rules[row[28]].secondary.reserve,
            .available = !(word(row + 24) & 1u) && (!flags || (flags & spawn_bits))
        };
        for (seat = 0; seat < GAME_VEHICLE_SEATS; ++seat) v->occupants[seat] = MATCH_NONE;
    }
    return true;
}

bool game_vehicles_open(const uint8_t *packet, size_t bytes,
                        const GameVehicleRule rules[GAME_VEHICLE_TYPES],
                        bool include_allowed, GameVehicles *out)
{
    return game_vehicles_open_mode(packet, bytes, rules, MATCH_SLAYER, include_allowed, out);
}

static bool pose_from_angles(const int32_t position[3], uint32_t yaw, int32_t pitch, ViewCamera *out)
{
    const ViewerFlightRates rates = {1, 1, 0x30000000u};
    const ViewerFlightCommand still = {0};
    ViewCamera initial = {{position[0], position[1], position[2]},
                         {0, -1073741824, 0, 0, 0, 1073741824, 1073741824, 0, 0}};
    ViewerFlightState flight;
    if (viewer_flight_initialize(&initial, &flight) != VIEWER_FLIGHT_OK) return false;
    flight.yaw_turn32 = 0u - yaw;
    flight.pitch_turn32 = pitch;
    return viewer_flight_step(&flight, &still, &rates, 0, out) == VIEWER_FLIGHT_OK;
}

static int32_t clamp_pitch(int32_t pitch, int32_t low, int32_t high)
{
    if (pitch < low) return low;
    if (pitch > high) return high;
    return pitch;
}

static bool seat_is_third_person(const GameVehicleSeat *seat)
{
    return !(seat->flags & GAME_VEHICLE_SEAT_PERSONAL_WEAPONS) &&
           !!(seat->flags & (SEAT_DRIVER | GAME_VEHICLE_SEAT_GUNNER));
}

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
#define VEH_NOINLINE __attribute__((noinline))
#else
#define VEH_NOINLINE
#endif

static const ChaseSpec CHASE_SPECS[6] = {
    {45875, 180224, 44564}, /* 0: Warthog / R-Hog driver: pivot 0.70u, back 2.75u, up 0.68u */
    {29491, 180224, 44564}, /* 1: Ghost: pivot 0.45u, back 2.75u, up 0.68u */
    {65536, 268698, 68813}, /* 2: Scorpion: pivot 1.00u, back 4.10u, up 1.05u */
    {52429, 245760, 49152}, /* 3: Banshee: pivot 0.80u, back 3.75u, up 0.75u */
    {47841, 140902, 31457}, /* 4: Shade Turret: pivot 0.73u, back 2.15u, up 0.48u */
    {53084, 147456, 40632}, /* 5: Warthog / R-Hog gunner: pivot 0.81u, back 2.25u, up 0.62u */
};

static const ChaseSpec *chase_spec(uint8_t kind, const GameVehicleSeat *seat)
{
    if (kind == GAME_VEHICLE_GHOST) return &CHASE_SPECS[1];
    if (kind == GAME_VEHICLE_SCORPION) return &CHASE_SPECS[2];
    if (kind == GAME_VEHICLE_BANSHEE) return &CHASE_SPECS[3];
    if (kind == GAME_VEHICLE_STATIONARY_TURRET) return &CHASE_SPECS[4];
    if ((seat->flags & GAME_VEHICLE_SEAT_GUNNER) && !(seat->flags & SEAT_DRIVER)) return &CHASE_SPECS[5];
    return &CHASE_SPECS[0];
}

static bool vehicle_pose(const GameVehicle *v, ViewCamera *out)
{
    int32_t pitch = v->kind == GAME_VEHICLE_BANSHEE
        ? clamp_pitch((int32_t)v->pitch, -BANSHEE_PITCH_MAX, BANSHEE_PITCH_MAX) : 0;
    return pose_from_angles(v->position, v->yaw, pitch, out);
}

static void camera_offset(const ViewCamera *body, const int32_t offset[3], int32_t position[3])
{
    unsigned axis;
    for (axis = 0; axis < 3; ++axis) {
        int64_t value = (int64_t)body->basis[6 + axis] * offset[0] -
                        (int64_t)body->basis[axis] * offset[1] +
                        (int64_t)body->basis[3 + axis] * offset[2];
        position[axis] += (int32_t)(value >> 30);
    }
}

static void seat_camera(const ViewCamera *body, const GameVehicleSeat *seat, ViewCamera *out)
{
    *out = *body;
    camera_offset(body, seat->camera, out->position);
}

static uint64_t distance2(const int32_t a[3], const int32_t b[3]);

static VEH_NOINLINE bool chase_camera(const GameVehicle *vehicle, const GameVehicleSeat *seat,
                                      const MatchState *match, const ViewCamera *body,
                                      uint32_t aim_yaw, int32_t pitch_turn32, ViewCamera *out)
{
    const ChaseSpec *spec = chase_spec(vehicle->kind, seat);
    int32_t pivot[3] = {vehicle->position[0], vehicle->position[1], vehicle->position[2] + spec->pivot_z_q16};
    /* Authentic Halo CE trak chase camera: subtle downward look tilt keeps own vehicle & road cleanly framed. */
    int32_t view_pitch = pitch_turn32;
    if (vehicle->kind != GAME_VEHICLE_BANSHEE) {
        bool turret_only = vehicle->kind == GAME_VEHICLE_STATIONARY_TURRET ||
                           ((seat->flags & GAME_VEHICLE_SEAT_GUNNER) && !(seat->flags & SEAT_DRIVER));
        view_pitch = clamp_pitch(pitch_turn32 - (turret_only ? 0x02000000 : 0x03200000), -0x28000000, 0x28000000);
    }
    ViewCamera aim;
    if (!bounded(pivot) || !pose_from_angles(pivot, aim_yaw, view_pitch, &aim)) {
        seat_camera(body, seat, out);
        return false;
    }
    /* Step 1: Lift straight along world +Z (clamped to ceiling) so wall pull-in never pushes hull over reticle. */
    int32_t lifted[3] = {pivot[0], pivot[1], pivot[2] + spec->up_q16};
    if (bounded(lifted) && match->world.projectile_contact) {
        int32_t hit[3];
        if (match->world.projectile_contact(match->world.context, pivot, lifted, hit)) {
            for (unsigned a = 0; a < 3; ++a)
                lifted[a] = pivot[a] + (hit[a] - pivot[a]) - ((hit[a] - pivot[a]) >> 3);
        }
    } else if (!bounded(lifted) || match->world.blocked(match->world.context, pivot, lifted)) {
        for (unsigned a = 0; a < 3; ++a) lifted[a] = pivot[a];
    }
    /* Step 2: Pull back from lifted pivot, keeping camera Z >= lifted Z on pitch-up so terrain never hides hull. */
    ViewCamera desired = aim;
    for (unsigned a = 0; a < 3; ++a) desired.position[a] = lifted[a];
    int32_t back_off[3] = {-spec->back_q16, 0, 0};
    camera_offset(&aim, back_off, desired.position);
    if (vehicle->kind != GAME_VEHICLE_BANSHEE && desired.position[2] < lifted[2])
        desired.position[2] = lifted[2];
    if (bounded(desired.position)) {
        if (match->world.projectile_contact) {
            int32_t hit[3];
            if (match->world.projectile_contact(match->world.context, lifted, desired.position, hit)) {
                for (unsigned a = 0; a < 3; ++a) {
                    int32_t d = hit[a] - lifted[a];
                    desired.position[a] = lifted[a] + d - (d >> 3);
                }
            }
        } else if (match->world.blocked(match->world.context, lifted, desired.position)) {
            int32_t mid[3] = {
                lifted[0] + ((desired.position[0] - lifted[0]) >> 1),
                lifted[1] + ((desired.position[1] - lifted[1]) >> 1),
                lifted[2] + ((desired.position[2] - lifted[2]) >> 1)
            };
            if (!match->world.blocked(match->world.context, lifted, mid)) {
                for (unsigned a = 0; a < 3; ++a) desired.position[a] = mid[a];
            } else {
                for (unsigned a = 0; a < 3; ++a) desired.position[a] = lifted[a];
            }
        }
    } else {
        for (unsigned a = 0; a < 3; ++a) desired.position[a] = lifted[a];
    }
    *out = desired;
    /* Only render own vehicle sprite when camera is >= 75% of nominal back distance so hull never hides reticle. */
    uint32_t min_back = (uint32_t)((spec->back_q16 * 3) >> 2) >> 8;
    return distance2(desired.position, lifted) >= (uint64_t)min_back * min_back;
}

static uint64_t distance2(const int32_t a[3], const int32_t b[3])
{
    uint64_t result = 0;
    unsigned axis;
    for (axis = 0; axis < 3; ++axis) {
        int64_t value = ((int64_t)a[axis] - b[axis]) >> 8;
        result += (uint64_t)(value * value);
    }
    return result;
}

static bool has_driver(const GameVehicle *v, const GameVehicleRule *rule)
{
    unsigned seat;
    for (seat = 0; seat < rule->seat_count; ++seat) {
        if ((rule->seats[seat].flags & SEAT_DRIVER) && v->occupants[seat] != MATCH_NONE) return true;
    }
    return false;
}

static bool any_occupant(const GameVehicle *v, const GameVehicleRule *rule)
{
    for (unsigned s = 0; s < rule->seat_count; ++s)
        if (v->occupants[s] != MATCH_NONE) return true;
    return false;
}

static void leave(GameVehicle *v, MatchActor *actor)
{
    v->occupants[actor->seat] = MATCH_NONE;
    actor->vehicle = actor->seat = MATCH_NONE;
}

static VEH_NOINLINE bool exit_seat(GameVehicle *v, const GameVehicleRule *rule, MatchState *match, MatchActor *actor)
{
    ViewCamera body, pivot;
    if (!vehicle_pose(v, &body)) return false;
    seat_camera(&body, &rule->seats[actor->seat], &pivot);
    int32_t clear = rule->radius_q16 + 2 * match->rules->hit_radius_q16;
    int32_t exit_z = v->position[2] + match->rules->eye_to_center_q16 + match->rules->hit_half_height_q16;
    uint32_t facing_yaw = (v->kind == GAME_VEHICLE_SCORPION || v->kind == GAME_VEHICLE_STATIONARY_TURRET ||
                           ((rule->seats[actor->seat].flags & GAME_VEHICLE_SEAT_GUNNER) &&
                            !(rule->seats[actor->seat].flags & SEAT_DRIVER)))
                          ? v->turret_yaw : v->yaw;
    /* Try left side, right side, then rear behind vehicle so cramped walls never trap riders. */
    for (int attempt = 0; attempt < 3; ++attempt) {
        int32_t pos[3] = {v->position[0], v->position[1], exit_z};
        if (attempt < 2) {
            int dir = attempt == 0 ? -1 : 1;
            for (unsigned axis = 0; axis < 2; ++axis)
                pos[axis] += (int32_t)(((int64_t)body.basis[axis] * clear * dir) >> 30);
        } else {
            for (unsigned axis = 0; axis < 2; ++axis)
                pos[axis] -= (int32_t)(((int64_t)body.basis[6 + axis] * clear) >> 30);
        }
        ViewCamera exit_cam;
        if (!bounded(pos) || match->world.blocked(match->world.context, pivot.position, pos) ||
            !pose_from_angles(pos, facing_yaw, 0, &exit_cam)) continue;
        if (viewer_flight_initialize(&exit_cam, &actor->flight) == VIEWER_FLIGHT_OK) {
            leave(v, actor);
            return true;
        }
    }
    return false;
}

static uint32_t seat_aim_yaw(const GameVehicle *v, const GameVehicleSeat *seat)
{
    bool uses_turret = v->kind == GAME_VEHICLE_SCORPION ||
                       v->kind == GAME_VEHICLE_STATIONARY_TURRET ||
                       ((seat->flags & GAME_VEHICLE_SEAT_GUNNER) && !(seat->flags & SEAT_DRIVER));
    return uses_turret ? v->turret_yaw : v->yaw;
}

static void init_seat_camera(GameVehicle *v, const GameVehicleRule *rule, unsigned seat_idx,
                             const MatchState *match, MatchActor *actor, const ViewCamera *body)
{
    const GameVehicleSeat *seat = &rule->seats[seat_idx];
    ViewCamera cam, seat_pos;
    (void)match;
    seat_camera(body, seat, &seat_pos);
    if (seat_is_third_person(seat)) {
        uint32_t aim_yaw = seat_aim_yaw(v, seat);
        int32_t pitch = (int32_t)v->pitch;
        if (!pose_from_angles(seat_pos.position, aim_yaw, pitch, &cam)) cam = seat_pos;
        if (viewer_flight_initialize(&cam, &actor->flight) == VIEWER_FLIGHT_OK)
            actor->flight.pitch_turn32 = pitch;
    } else {
        viewer_flight_initialize(&seat_pos, &actor->flight);
    }
}

static VEH_NOINLINE bool enter_seat(GameVehicles *garage, MatchState *match, unsigned actor_id)
{
    MatchActor *actor = &match->actors[actor_id];
    unsigned i, chosen = GAME_VEHICLE_MAX, chosen_seat = 0;
    uint64_t best = UINT64_MAX;
    ViewCamera best_body;
    for (i = 0; i < garage->count; ++i) {
        GameVehicle *v = &garage->vehicles[i];
        const GameVehicleRule *rule = &garage->rules[v->kind];
        unsigned seat;
        uint32_t reach = (uint32_t)(rule->radius_q16 + 2 * match->rules->hit_radius_q16) >> 8;
        ViewCamera body;
        if (!v->available || distance2(actor->flight.current.position, v->position) > (uint64_t)reach * reach ||
            !vehicle_pose(v, &body)) continue;
        bool driver_empty = !has_driver(v, rule);
        for (seat = 0; seat < rule->seat_count; ++seat) {
            const GameVehicleSeat *binding = &rule->seats[seat];
            ViewCamera camera;
            uint64_t distance;
            if (v->occupants[seat] != MATCH_NONE || (binding->flags & SEAT_LOCKED) ||
                ((binding->flags & SEAT_NEEDS_DRIVER) && driver_empty)) continue;
            seat_camera(&body, binding, &camera);
            distance = distance2(actor->flight.current.position, camera.position);
            if (distance > (uint64_t)reach * reach ||
                match->world.blocked(match->world.context, actor->flight.current.position, camera.position)) continue;
            /* When boarding an empty multi-seat vehicle, always prefer driver over gunner/passenger
               so a solo player can immediately drive (and still swap seats to gunner anytime). */
            uint64_t score = distance;
            if (driver_empty && !(binding->flags & SEAT_DRIVER))
                score += (uint64_t)reach * reach;
            if (score >= best) continue;
            chosen = i;
            chosen_seat = seat;
            best_body = body;
            best = score;
        }
    }
    if (chosen == GAME_VEHICLE_MAX) return false;
    GameVehicle *v = &garage->vehicles[chosen];
    const GameVehicleRule *rule = &garage->rules[v->kind];
    if (!any_occupant(v, rule)) {
        v->pitch = 0;
        v->strafe_q16 = 0;
        if (v->kind != GAME_VEHICLE_STATIONARY_TURRET && v->kind != GAME_VEHICLE_SCORPION)
            v->turret_yaw = v->yaw;
        vehicle_pose(v, &best_body);
    }
    v->occupants[chosen_seat] = (uint8_t)actor_id;
    actor->vehicle = (uint8_t)chosen;
    actor->seat = (uint8_t)chosen_seat;
    init_seat_camera(v, rule, chosen_seat, match, actor, &best_body);
    return true;
}

static VEH_NOINLINE bool switch_seat(GameVehicle *v, const GameVehicleRule *rule, const MatchState *match,
                        MatchActor *actor, unsigned actor_id)
{
    if (rule->seat_count < 2) return false;
    const GameVehicleSeat *current = &rule->seats[actor->seat];
    if (current->flags & GAME_VEHICLE_SEAT_PERSONAL_WEAPONS) return false;
    unsigned target = MATCH_NONE;
    bool cur_driver = (current->flags & SEAT_DRIVER) != 0;
    /* Strictly toggle Driver <-> Gunner on Warthog / Rocket Warthog; never dump a sole driver onto a passenger seat. */
    for (unsigned s = 0; s < rule->seat_count; ++s) {
        if (s == actor->seat || v->occupants[s] != MATCH_NONE) continue;
        uint16_t f = rule->seats[s].flags;
        if (f & (SEAT_LOCKED | GAME_VEHICLE_SEAT_PERSONAL_WEAPONS)) continue;
        if (cur_driver && (f & GAME_VEHICLE_SEAT_GUNNER) && !(f & SEAT_NEEDS_DRIVER)) { target = s; break; }
        if (!cur_driver && (f & SEAT_DRIVER)) { target = s; break; }
    }
    if (target == MATCH_NONE) return false;
    v->occupants[actor->seat] = MATCH_NONE;
    v->occupants[target] = (uint8_t)actor_id;
    actor->seat = (uint8_t)target;
    if (cur_driver && (rule->seats[target].flags & GAME_VEHICLE_SEAT_GUNNER)) {
        v->turret_yaw = v->yaw;
        v->pitch = 0;
    } else if (rule->seats[target].flags & SEAT_DRIVER) {
        v->pitch = 0;
    }
    ViewCamera body;
    if (vehicle_pose(v, &body)) init_seat_camera(v, rule, target, match, actor, &body);
    return true;
}

static int32_t approach(int32_t current, int32_t target, int32_t delta)
{
    if (!delta) return target;
    if (current < target) return target - current < delta ? target : current + delta;
    if (current > target) return current - target < delta ? target : current - delta;
    return current;
}

static int32_t ground_clearance_q16(uint8_t kind)
{
    if (kind == GAME_VEHICLE_GHOST) return 24576;    /* 0.375u hover height */
    if (kind == GAME_VEHICLE_SCORPION) return 14336; /* 0.219u tread clearance */
    return 9830;                                     /* 0.150u wheel clearance */
}

static VEH_NOINLINE bool move_ground_vehicle_probe(const GameVehicle *v, const MatchState *match,
                                                   const int32_t probe[3], int32_t waist_z,
                                                   int32_t *out_z, bool *out_hit)
{
    *out_hit = false;
    *out_z = v->position[2];
    if (!match->world.grenade_contact && !match->world.projectile_contact) return true;
    int32_t probe_end[3] = {probe[0], probe[1], probe[2] - waist_z - Q16};
    if (!bounded(probe_end)) return false;
    int32_t hit_z;
    int32_t nz_q30 = INT32_C(1073741824);
    if (match->world.grenade_contact) {
        MatchGrenadeContact gc = {{0}, {0, 0, INT32_C(1073741824)}, UINT8_MAX};
        if (!match->world.grenade_contact(match->world.context, probe, probe_end, &gc)) return true;
        hit_z = gc.position[2];
        nz_q30 = gc.normal_q30[2];
    } else {
#ifndef __sh__
        int32_t hit[3];
        if (!match->world.projectile_contact(match->world.context, probe, probe_end, hit)) return true;
        hit_z = hit[2];
#else
        return true;
#endif
    }
    *out_hit = true;
    int32_t target_z = hit_z + ground_clearance_q16(v->kind);
    /* Halo CE warthog/ghost/scorpion.phys: reject climbing slopes steeper than 45 deg or sheer ledges. */
    if (target_z > v->position[2] + 1024 &&
        (nz_q30 < GROUND_SLOPE_COS_Q30 || hit_z > v->position[2] + 16384))
        return false;
    *out_z = target_z;
    return true;
}

static VEH_NOINLINE bool move_ground_vehicle(GameVehicle *v, const GameVehicleRule *rule,
                                const GameVehicleSeat *seat, MatchState *match,
                                int32_t dx, int32_t dy)
{
    int32_t waist_z = seat->camera[2];
    if (waist_z < 42598) waist_z = 42598; /* >= 0.65u */
    if (waist_z > 81920) waist_z = 81920; /* <= 1.25u */
    int32_t start[3] = {v->position[0], v->position[1], v->position[2] + waist_z};
    int32_t moved[3] = {start[0] + dx, start[1] + dy, start[2]};
    int32_t target_z = v->position[2];
    bool has_ground = false;
    bool ok = false;
    bool slid = false;

    /* 1. Direct horizontal move with drivable-slope ground probe (rejects >45 deg cliffs). */
    if (bounded(moved) && !match->world.blocked(match->world.context, start, moved) &&
        move_ground_vehicle_probe(v, match, moved, waist_z, &target_z, &has_ground)) {
        ok = true;
    }

    /* 2. Gentle ramp / hillside step-up (<= 0.3125u and <= 45 deg slope). */
    if (!ok) {
        int32_t l0[3] = {start[0], start[1], start[2] + GROUND_STEP_UP_Q16};
        int32_t l1[3] = {start[0] + dx, start[1] + dy, l0[2]};
        if (bounded(l1) && !match->world.blocked(match->world.context, start, l0) &&
            !match->world.blocked(match->world.context, l0, l1) &&
            move_ground_vehicle_probe(v, match, l1, waist_z, &target_z, &has_ground)) {
            moved[0] = l1[0];
            moved[1] = l1[1];
            moved[2] = l1[2];
            ok = true;
        }
    }

    /* 3. Single-axis wall slide (dominant axis first, then minor axis) for smooth canyon wall grazing. */
    if (!ok && (dx || dy)) {
        int32_t ax = dx < 0 ? -dx : dx;
        int32_t ay = dy < 0 ? -dy : dy;
        int32_t tries[2][2];
        if (ax >= ay) {
            tries[0][0] = dx; tries[0][1] = 0;
            tries[1][0] = 0;  tries[1][1] = dy;
        } else {
            tries[0][0] = 0;  tries[0][1] = dy;
            tries[1][0] = dx; tries[1][1] = 0;
        }
        for (unsigned t = 0; t < 2; ++t) {
            if (!tries[t][0] && !tries[t][1]) continue;
            int32_t cand[3] = {start[0] + tries[t][0], start[1] + tries[t][1], start[2]};
            if (bounded(cand) && !match->world.blocked(match->world.context, start, cand) &&
                move_ground_vehicle_probe(v, match, cand, waist_z, &target_z, &has_ground)) {
                moved[0] = cand[0];
                moved[1] = cand[1];
                moved[2] = cand[2];
                ok = true;
                slid = true;
                break;
            }
        }
    }

    if (!ok) {
        v->speed_q16 = 0;
        v->strafe_q16 = 0;
        return false;
    }

    v->position[0] = moved[0];
    v->position[1] = moved[1];
    if (slid) {
        v->speed_q16 -= v->speed_q16 >> 3;
        v->strafe_q16 -= v->strafe_q16 >> 3;
    }

    /* 4. Settle cleanly onto terrain height using the validated probe result. */
    if (has_ground) {
        if (target_z >= v->position[2]) {
            v->position[2] = target_z;
        } else {
            v->position[2] = approach(v->position[2], target_z, GROUND_DROP_STEP_Q16);
        }
    } else if (match->world.grenade_contact || match->world.projectile_contact) {
        int32_t fall[3] = {v->position[0], v->position[1], v->position[2] - GROUND_FALL_STEP_Q16};
        if (bounded(fall) && !match->world.blocked(match->world.context, moved, fall))
            v->position[2] = fall[2];
    }
    (void)rule;
    return true;
}

static bool banshee_near_ground(const GameVehicle *v, const MatchState *match)
{
    int32_t below[3] = {v->position[0], v->position[1], v->position[2] - 2 * Q16};
    if (!bounded(below)) return true;
    return match->world.blocked(match->world.context, v->position, below);
}

static void drive(GameVehicle *v, const GameVehicleRule *rule, const GameVehicleSeat *seat,
                  MatchState *match, const MatchCommand *cmd)
{
    const ViewerFlightCommand *control = &cmd->move;
    ViewCamera body;
    uint32_t base_yaw = seat->yaw_per_tick ? seat->yaw_per_tick : 0x01800000u;
    int32_t eff_rev = rule->reverse_q16 ? rule->reverse_q16 : (rule->forward_q16 * 3) >> 2;
    int32_t eff_acc = rule->accel_q16;
    int32_t min_acc = rule->forward_q16 >> 4;
    if (eff_acc < min_acc) eff_acc = min_acc;
    if (v->kind == GAME_VEHICLE_GHOST || v->kind == GAME_VEHICLE_BANSHEE) eff_acc += eff_acc >> 1;
    int32_t eff_dec = rule->decel_q16 ? rule->decel_q16 : (eff_acc << 1);
    if (eff_dec < eff_acc) eff_dec = eff_acc;
    bool c_modifier = control->pitch != 0 || control->strafe != 0 ||
                      !!(cmd->held & MATCH_SECONDARY) || !!(cmd->pressed & MATCH_SECONDARY);

    if (v->kind == GAME_VEHICLE_SCORPION) {
        /* Independent Scorpion turret yaw; C+Left/Right pivots hull, driving aligns hull smoothly. */
        uint32_t yaw_step = base_yaw + (base_yaw >> 1);
        if (control->yaw > 0) v->turret_yaw -= yaw_step;
        else if (control->yaw < 0) v->turret_yaw += yaw_step;
        if (control->strafe > 0) v->yaw -= yaw_step >> 1;
        else if (control->strafe < 0) v->yaw += yaw_step >> 1;
        else if (control->forward != 0) {
            int32_t diff = (int32_t)(v->turret_yaw - v->yaw);
            int32_t hull_step = (int32_t)(yaw_step >> 1);
            if (diff > hull_step) v->yaw += (uint32_t)hull_step;
            else if (diff < -hull_step) v->yaw -= (uint32_t)hull_step;
            else v->yaw = v->turret_yaw;
        }
    } else if (v->kind == GAME_VEHICLE_BANSHEE) {
        /* Allow banking yaw BOTH normally (Left/Right) AND while holding C (C+Left/Right). */
        uint32_t yaw_step = base_yaw + (base_yaw >> 2);
        int8_t turn = control->yaw ? control->yaw : control->strafe;
        if (turn > 0) v->yaw -= yaw_step;
        else if (turn < 0) v->yaw += yaw_step;
        int32_t p = (int32_t)v->pitch;
        if (control->pitch > 0) p += BANSHEE_PITCH_STEP;
        else if (control->pitch < 0) p -= BANSHEE_PITCH_STEP;
        v->pitch = (uint32_t)clamp_pitch(p, -BANSHEE_PITCH_MAX, BANSHEE_PITCH_MAX);
        v->roll = (uint32_t)(turn * 0x06000000);
    } else if (v->kind == GAME_VEHICLE_GHOST) {
        uint32_t yaw_step = base_yaw + (base_yaw >> 2);
        if (control->yaw > 0) v->yaw -= yaw_step;
        else if (control->yaw < 0) v->yaw += yaw_step;
    } else {
        uint32_t yaw_step = base_yaw + (base_yaw >> 1);
        if (control->yaw > 0) v->yaw -= yaw_step;
        else if (control->yaw < 0) v->yaw += yaw_step;
    }

    if (!vehicle_pose(v, &body)) return;

    /* Longitudinal speed update with cruise preservation while holding C on Banshee. */
    int32_t goal = control->forward > 0 ? rule->forward_q16 : control->forward < 0 ? -eff_rev : 0;
    if (v->kind == GAME_VEHICLE_BANSHEE) {
        if (control->forward > 0) {
            /* Crisp takeoff thrust so forward quickly lifts off terrain. */
            int32_t min_takeoff = rule->forward_q16 >> 2;
            if (v->speed_q16 >= 0 && v->speed_q16 < min_takeoff)
                v->speed_q16 = approach(v->speed_q16, min_takeoff, eff_acc << 1);
            else
                v->speed_q16 = approach(v->speed_q16, goal, eff_acc);
        } else if (control->forward < 0) {
            v->speed_q16 = approach(v->speed_q16, goal, eff_dec);
        } else if (c_modifier) {
            /* Preserve forward cruise speed while pitching (C+Up/Down), banking, or firing Fuel Rod (C+A). */
            int32_t cruise = rule->forward_q16 >> 1;
            if (control->pitch > 0 && v->speed_q16 < cruise)
                v->speed_q16 = approach(v->speed_q16, cruise, eff_acc);
        } else {
            /* Gentle air-glide slowdown when coasting in mid-air without pressing Down. */
            int32_t glide_dec = eff_dec >> 2;
            v->speed_q16 = approach(v->speed_q16, 0, glide_dec ? glide_dec : 1);
        }
    } else {
        /* Preserve forward momentum while holding C (Scorpion Coax MG / Ghost hover-strafe) instead of braking hard. */
        int32_t step = goal ? eff_acc : (c_modifier ? (eff_dec >> 3) : eff_dec);
        v->speed_q16 = approach(v->speed_q16, goal, step ? step : 1);
    }

    /* Ghost lateral hover strafe (C+Left/Right along right axis at ~3/4 forward speed). */
    if (v->kind == GAME_VEHICLE_GHOST) {
        int32_t strafe_max = (rule->forward_q16 * 3) >> 2;
        int32_t strafe_goal = control->strafe > 0 ? strafe_max : control->strafe < 0 ? -strafe_max : 0;
        v->strafe_q16 = approach(v->strafe_q16, strafe_goal, strafe_goal ? eff_acc : eff_dec);
    } else {
        v->strafe_q16 = 0;
    }

    if (v->kind == GAME_VEHICLE_BANSHEE) {
        int32_t vertical_nudge = 0;
        if ((cmd->held & MATCH_JUMP) || (cmd->pressed & MATCH_JUMP)) vertical_nudge = rule->forward_q16 >> 2;
        else if ((cmd->held & MATCH_CROUCH) || (cmd->pressed & MATCH_CROUCH)) vertical_nudge = -(rule->forward_q16 >> 2);
        if (!v->speed_q16 && !vertical_nudge) return;
        ViewCamera previous;
        seat_camera(&body, seat, &previous);
        int32_t dx = (int32_t)(((int64_t)body.basis[6] * v->speed_q16) >> 30);
        int32_t dy = (int32_t)(((int64_t)body.basis[7] * v->speed_q16) >> 30);
        int32_t dz = (int32_t)(((int64_t)body.basis[8] * v->speed_q16) >> 30) + vertical_nudge;
        int32_t dest[3] = {previous.position[0] + dx, previous.position[1] + dy, previous.position[2] + dz};
        if (bounded(dest) && !match->world.blocked(match->world.context, previous.position, dest)) {
            v->position[0] += dx;
            v->position[1] += dy;
            v->position[2] += dz;
            return;
        }
        /* 1. Takeoff ridge auto-lift when flying forward low over uneven terrain. */
        if (v->speed_q16 > 0 && (dx || dy)) {
            int32_t lift = (dz > 0 ? dz : 0) + (Q16 >> 2);
            int32_t lifted[3] = {previous.position[0] + dx, previous.position[1] + dy, previous.position[2] + lift};
            if (bounded(lifted) && !match->world.blocked(match->world.context, previous.position, lifted)) {
                v->position[0] += dx;
                v->position[1] += dy;
                v->position[2] += lift;
                return;
            }
        }
        /* 2. Horizontal slide along ceiling/floor if vertical component hit surface. */
        if (dz && (dx || dy)) {
            int32_t flat[3] = {previous.position[0] + dx, previous.position[1] + dy, previous.position[2]};
            if (bounded(flat) && !match->world.blocked(match->world.context, previous.position, flat)) {
                v->position[0] += dx;
                v->position[1] += dy;
                return;
            }
        }
        /* 3. Dominant-axis horizontal canyon wall slide. */
        if (dx && dy) {
            int32_t ax = dx < 0 ? -dx : dx, ay = dy < 0 ? -dy : dy;
            int32_t sx = ax >= ay ? dx : 0, sy = ax >= ay ? 0 : dy;
            int32_t slid[3] = {previous.position[0] + sx, previous.position[1] + sy, previous.position[2]};
            if (bounded(slid) && !match->world.blocked(match->world.context, previous.position, slid)) {
                v->position[0] += sx;
                v->position[1] += sy;
                v->speed_q16 -= v->speed_q16 >> 2;
                return;
            }
        }
        v->speed_q16 = 0;
        return;
    }

    if (!v->speed_q16 && !v->strafe_q16) return;
    int32_t dx = (int32_t)(((int64_t)body.basis[6] * v->speed_q16 +
                            (int64_t)body.basis[0] * v->strafe_q16) >> 30);
    int32_t dy = (int32_t)(((int64_t)body.basis[7] * v->speed_q16 +
                            (int64_t)body.basis[1] * v->strafe_q16) >> 30);
    move_ground_vehicle(v, rule, seat, match, dx, dy);
}

static bool magazine_ready(uint32_t tick, uint32_t *reload_at, uint16_t *loaded, uint16_t *reserve,
                           unsigned capacity, unsigned rounds, unsigned refill, unsigned reload_ticks, bool reload)
{
    if (*reload_at && tick >= *reload_at) {
        unsigned amount = capacity - *loaded;
        if (amount > refill) amount = refill;
        if (amount > *reserve) amount = *reserve;
        *loaded = (uint16_t)(*loaded + amount);
        *reserve = (uint16_t)(*reserve - amount);
        *reload_at = 0;
    }
    if (*reload_at) return false;
    if (reload || *loaded < rounds) {
        if (*reserve && *loaded < capacity) *reload_at = tick + reload_ticks;
        return false;
    }
    return true;
}

static const ViewCamera *mounted_aim(ViewCamera *shot, const ViewCamera *aim, const ViewCamera *body,
                                    const GameVehicleRule *rule, const int32_t muzzle[3])
{
    if (!muzzle) return aim;
    *shot = *aim;
    for (unsigned i = 0; i < 3; ++i) shot->position[i] = body->position[i];
    camera_offset(body, rule->muzzle_pivot, shot->position);
    camera_offset(rule->muzzle_articulated ? shot : body, muzzle, shot->position);
    return shot;
}

bool game_vehicle_has_secondary(const GameVehicles *garage, const MatchActor *actor)
{
    if (!garage || !garage->rules || !actor || actor->vehicle >= garage->count) return false;
    const GameVehicleRule *rule = &garage->rules[garage->vehicles[actor->vehicle].kind];
    return rule->secondary.muzzle_count && actor->seat < rule->seat_count &&
           (rule->seats[actor->seat].flags & GAME_VEHICLE_SEAT_GUNNER);
}

uint8_t game_vehicle_weapon_id(const GameVehicles *garage, const MatchActor *actor, bool secondary)
{
    if (!garage || !garage->rules || !actor || actor->vehicle >= garage->count) return MATCH_NONE;
    const GameVehicle *vehicle = &garage->vehicles[actor->vehicle];
    const GameVehicleRule *rule = &garage->rules[vehicle->kind];
    if (actor->seat >= rule->seat_count || !(rule->seats[actor->seat].flags & GAME_VEHICLE_SEAT_GUNNER))
        return MATCH_NONE;
    if (secondary) {
        if (!rule->secondary.muzzle_count) return MATCH_NONE;
        return (uint8_t)(MATCH_MOUNTED_SCORPION_ID + vehicle->kind - GAME_VEHICLE_SCORPION);
    }
    return rule->gun_damage_q8 ? vehicle->kind : MATCH_NONE;
}

bool game_vehicle_camera_is_third_person(const GameVehicles *garage, const MatchActor *actor)
{
    if (!garage || !garage->rules || !actor || actor->vehicle >= garage->count) return false;
    const GameVehicle *vehicle = &garage->vehicles[actor->vehicle];
    const GameVehicleRule *rule = &garage->rules[vehicle->kind];
    return actor->seat < rule->seat_count && seat_is_third_person(&rule->seats[actor->seat]);
}

bool game_vehicle_view_camera(const GameVehicles *garage, const MatchState *match,
                              unsigned actor_id, ViewCamera *out, bool *show_own_vehicle)
{
    if (show_own_vehicle) *show_own_vehicle = false;
    if (!garage || !garage->rules || !match || !out || actor_id >= MATCH_ACTORS) return false;
    const MatchActor *actor = &match->actors[actor_id];
    if (actor->vehicle >= garage->count) return false;
    const GameVehicle *vehicle = &garage->vehicles[actor->vehicle];
    const GameVehicleRule *rule = &garage->rules[vehicle->kind];
    if (actor->seat >= rule->seat_count || !seat_is_third_person(&rule->seats[actor->seat]))
        return false;
    ViewCamera body;
    if (!vehicle_pose(vehicle, &body)) return false;
    const GameVehicleSeat *seat = &rule->seats[actor->seat];
    bool clear = chase_camera(vehicle, seat, match, &body, seat_aim_yaw(vehicle, seat),
                              (int32_t)vehicle->pitch, out);
    if (show_own_vehicle) *show_own_vehicle = clear;
    return true;
}

static void mounted_actions(GameVehicle *vehicle, const GameVehicleRule *rule,
                            MatchState *match, unsigned actor, const MatchCommand *command, const ViewCamera *body)
{
    const GameVehicleSecondary *secondary = &rule->secondary;
    bool reload = !!(command->pressed & MATCH_RELOAD);
    bool primary_ready = magazine_ready(match->tick, &vehicle->reload_at, &vehicle->gun_loaded,
                                        &vehicle->gun_reserve, rule->gun_capacity, rule->gun_rounds,
                                        rule->gun_refill, rule->gun_reload_ticks, reload);
    const ViewCamera *aim = &match->actors[actor].flight.current;
    ViewCamera shot;
    if (secondary->muzzle_count) {
        bool secondary_ready = magazine_ready(match->tick, &vehicle->secondary_reload_at, &vehicle->secondary_loaded,
                                              &vehicle->secondary_reserve, secondary->capacity, secondary->rounds,
                                              secondary->refill, secondary->reload_ticks, reload);
        if ((command->pressed & (MATCH_SECONDARY | MATCH_GRENADE)) || (command->held & MATCH_SECONDARY)) {
            if (!secondary_ready || match->tick < vehicle->secondary_ready_tick ||
                !((command->pressed | (secondary->automatic ? command->held : 0)) &
                  (MATCH_SECONDARY | MATCH_GRENADE))) return;
            uint8_t mount = (uint8_t)(MATCH_MOUNTED_SCORPION_ID + vehicle->kind - GAME_VEHICLE_SCORPION);
            aim = mounted_aim(&shot, aim, body, rule, secondary->muzzles[vehicle->next_secondary_muzzle]);
            if (!match_mounted_fire_secondary(match, actor, mount, aim, secondary->damage_q8, secondary->reach_q16,
                                              secondary->step_q16, secondary->blast_q16, secondary->gravity_q16)) return;
            if (++vehicle->next_secondary_muzzle >= secondary->muzzle_count) vehicle->next_secondary_muzzle = 0;
            vehicle->secondary_loaded = (uint16_t)(vehicle->secondary_loaded - secondary->rounds);
            vehicle->secondary_ready_tick = match->tick + secondary->interval;
            return;
        }
    }
    if (!rule->gun_damage_q8 || !primary_ready || match->tick < vehicle->ready_tick ||
        !((command->pressed | (rule->gun_auto ? command->held : 0)) & MATCH_FIRE)) return;
    aim = mounted_aim(&shot, aim, body, rule, rule->muzzle_count ? rule->muzzles[vehicle->next_muzzle] : NULL);
    if (!match_mounted_fire(match, actor, vehicle->kind, aim, rule->gun_damage_q8,
                            rule->gun_reach_q16, rule->gun_step_q16, rule->gun_blast_q16)) return;
    if (++vehicle->next_muzzle >= rule->muzzle_count) vehicle->next_muzzle = 0;
    vehicle->gun_loaded = (uint16_t)(vehicle->gun_loaded - rule->gun_rounds);
    vehicle->ready_tick = match->tick + rule->gun_interval;
    if (vehicle->kind == GAME_VEHICLE_SCORPION) {
        vehicle->recoil_ticks = 12;
        match->actors[actor].recoil_kick = 14;
    }
}

static void update_turret_heading(GameVehicle *vehicle, const ViewCamera *aim, const ViewCamera *body)
{
    int32_t x = aim->basis[6] >> 16, y = aim->basis[7] >> 16;
    int32_t front = x * (body->basis[6] >> 16) + y * (body->basis[7] >> 16);
    int32_t left = -x * (body->basis[0] >> 16) - y * (body->basis[1] >> 16);
    vehicle->turret_heading = ((front < 0 ? -front : front) >= (left < 0 ? -left : left))
        ? (front < 0 ? 2 : 0) : (left < 0 ? 3 : 1);
}

uint8_t game_vehicle_tick(void *context, MatchState *match, unsigned actor_id, const MatchCommand *command)
{
    GameVehicles *garage = context;
    MatchActor *actor;
    GameVehicle *vehicle;
    const GameVehicleRule *rule;
    const GameVehicleSeat *seat;
    ViewCamera body, camera;
    if (!garage || !garage->rules || !match || !command || actor_id >= MATCH_ACTORS) return 0;
    actor = &match->actors[actor_id];
    if (actor->vehicle == MATCH_NONE) {
        if (actor->alive && (command->pressed & MATCH_VEHICLE) && enter_seat(garage, match, actor_id)) return SUPPRESS_WALK;
        return 0;
    }
    if (actor->vehicle >= garage->count) return SUPPRESS_WALK;
    vehicle = &garage->vehicles[actor->vehicle];
    rule = &garage->rules[vehicle->kind];
    if (actor->seat >= rule->seat_count || vehicle->occupants[actor->seat] != actor_id) return SUPPRESS_WALK;
    seat = &rule->seats[actor->seat];
    if (vehicle->recoil_ticks) --vehicle->recoil_ticks;
    if (!actor->alive) {
        leave(vehicle, actor);
        return SUPPRESS_WALK;
    }
    /* Exit check: in a flying Banshee, plain B (MATCH_VEHICLE | MATCH_JUMP) boosts climb instead
       of ejecting mid-air; exit via B when slow/near ground, C+B (MATCH_GRENADE_SWAP), or pure MATCH_VEHICLE. */
    bool wants_exit = false;
    if (vehicle->kind == GAME_VEHICLE_BANSHEE) {
        if (command->pressed & MATCH_GRENADE_SWAP) {
            wants_exit = true;
        } else if (command->pressed & MATCH_VEHICLE) {
            int32_t slow = rule->forward_q16 >> 2;
            bool landed = vehicle->speed_q16 <= slow && vehicle->speed_q16 >= -slow &&
                          banshee_near_ground(vehicle, match);
            if (!(command->pressed & MATCH_JUMP) || landed) wants_exit = true;
        }
    } else if (command->pressed & MATCH_VEHICLE) {
        wants_exit = true;
    }
    if (wants_exit) {
        exit_seat(vehicle, rule, match, actor);
        return SUPPRESS_WALK;
    }
    /* Instant solo seat-swap (Y / C+B) between Warthog / Rocket Warthog Driver <-> Gunner! */
    if (rule->seat_count > 1 && !(seat->flags & GAME_VEHICLE_SEAT_PERSONAL_WEAPONS) &&
        (command->pressed & (MATCH_SWAP | MATCH_GRENADE_SWAP))) {
        if (switch_seat(vehicle, rule, match, actor, actor_id)) return SUPPRESS_WALK;
    }

    bool drives = (seat->flags & SEAT_DRIVER) && vehicle->kind != GAME_VEHICLE_STATIONARY_TURRET;
    if (drives) {
        drive(vehicle, rule, seat, match, command);
    } else if (vehicle->kind != GAME_VEHICLE_STATIONARY_TURRET && !has_driver(vehicle, rule) &&
               vehicle->speed_q16) {
        /* Coast an unoccupied driver's chassis smoothly to a stop while solo player mans the turret. */
        int32_t dec = rule->decel_q16 ? rule->decel_q16 : (Q16 >> 6);
        vehicle->speed_q16 = approach(vehicle->speed_q16, 0, dec);
        if (vehicle->speed_q16 && vehicle_pose(vehicle, &body)) {
            int32_t dx = (int32_t)(((int64_t)body.basis[6] * vehicle->speed_q16) >> 30);
            int32_t dy = (int32_t)(((int64_t)body.basis[7] * vehicle->speed_q16) >> 30);
            move_ground_vehicle(vehicle, rule, seat, match, dx, dy);
        }
    }

    if (!vehicle_pose(vehicle, &body)) return SUPPRESS_WALK;

    if (seat_is_third_person(seat)) {
        bool turret_seat = vehicle->kind == GAME_VEHICLE_STATIONARY_TURRET ||
                           ((seat->flags & GAME_VEHICLE_SEAT_GUNNER) && !(seat->flags & SEAT_DRIVER));
        int32_t pitch = (int32_t)vehicle->pitch;
        uint32_t aim_yaw;
        if (vehicle->kind == GAME_VEHICLE_BANSHEE) {
            aim_yaw = vehicle->yaw;
        } else if (vehicle->kind == GAME_VEHICLE_SCORPION) {
            if (command->move.pitch > 0) pitch += DRIVER_PITCH_STEP;
            else if (command->move.pitch < 0) pitch -= DRIVER_PITCH_STEP;
            pitch = clamp_pitch(pitch, -SCORPION_PITCH_MAX, SCORPION_PITCH_MAX);
            vehicle->pitch = (uint32_t)pitch;
            aim_yaw = vehicle->turret_yaw;
        } else if (turret_seat) {
            /* Warthog/Rocket Hog Gunner & Shade Turret: direct D-pad 360 yaw & pitch (no C chord needed). */
            uint32_t yaw_step = seat->yaw_per_tick > TURRET_YAW_MIN ? seat->yaw_per_tick : TURRET_YAW_MIN;
            int8_t look_yaw = command->move.yaw ? command->move.yaw : command->move.strafe;
            int8_t look_pitch = command->move.pitch ? command->move.pitch : command->move.forward;
            if (look_yaw > 0) vehicle->turret_yaw -= yaw_step;
            else if (look_yaw < 0) vehicle->turret_yaw += yaw_step;
            if (look_pitch > 0) pitch += DRIVER_PITCH_STEP;
            else if (look_pitch < 0) pitch -= DRIVER_PITCH_STEP;
            pitch = clamp_pitch(pitch, TURRET_PITCH_MIN, TURRET_PITCH_MAX);
            vehicle->pitch = (uint32_t)pitch;
            aim_yaw = vehicle->turret_yaw;
        } else {
            /* Warthog / Rocket Hog Driver & Ghost Driver: elevated 3P chase cam with C+Up/Down pitch. */
            int32_t pmax = vehicle->kind == GAME_VEHICLE_GHOST ? GHOST_PITCH_MAX : DRIVER_PITCH_MAX;
            if (command->move.pitch > 0) pitch += DRIVER_PITCH_STEP;
            else if (command->move.pitch < 0) pitch -= DRIVER_PITCH_STEP;
            pitch = clamp_pitch(pitch, -pmax, pmax);
            vehicle->pitch = (uint32_t)pitch;
            aim_yaw = vehicle->yaw;
        }
        /* Keep actor->flight.current anchored at the seat (preserving hitboxes, splash, KOTH, radar,
           and fire_mount seat->muzzle LOS); main.c renders from game_vehicle_view_camera(). */
        ViewCamera seat_pos;
        seat_camera(&body, seat, &seat_pos);
        if (!pose_from_angles(seat_pos.position, aim_yaw, pitch, &camera)) camera = seat_pos;
        viewer_flight_initialize(&camera, &actor->flight);
        actor->flight.pitch_turn32 = pitch;
    } else {
        /* 1P passenger seats (Warthog side passenger, Scorpion tread riders). */
        seat_camera(&body, seat, &camera);
        ViewerFlightCommand look = { .yaw = command->move.yaw, .pitch = command->move.pitch };
        ViewerFlightRates rate = {1, seat->yaw_per_tick ? seat->yaw_per_tick : 1, 0x30000000u};
        for (unsigned i = 0; i < 3; ++i) actor->flight.current.position[i] = camera.position[i];
        if (seat->yaw_per_tick) viewer_flight_step(&actor->flight, &look, &rate, 65536, &camera);
    }

    if (seat->flags & GAME_VEHICLE_SEAT_GUNNER) {
        /* Only Rocket Warthog (4) and Shade Turret (5) carry 32-angle 4-heading turret sprite sheets.
           Scorpion (2) and Warthog (0/6) carry 24-angle sheets; keep turret_heading = 0 so they never vanish. */
        if (vehicle->kind == GAME_VEHICLE_ROCKET_HOG ||
            vehicle->kind == GAME_VEHICLE_STATIONARY_TURRET) {
            update_turret_heading(vehicle, &actor->flight.current, &body);
        } else {
            vehicle->turret_heading = 0;
        }
        mounted_actions(vehicle, rule, match, actor_id, command, &body);
    }
    return seat->flags & GAME_VEHICLE_SEAT_PERSONAL_WEAPONS ? MATCH_VEHICLE_MOVE : SUPPRESS_WALK;
}

static int32_t veh_div_q16(int64_t num, int64_t den)
{
    bool neg = (num < 0) ^ (den < 0);
    uint64_t un = num < 0 ? (uint64_t)-num : (uint64_t)num;
    uint64_t ud = den < 0 ? (uint64_t)-den : (uint64_t)den;
    while (un > (UINT32_MAX >> 16) || ud > UINT32_MAX) {
        un >>= 1;
        ud >>= 1;
    }
    if (!ud) return neg ? -Q16 : Q16;
    uint32_t q = ((uint32_t)un << 16) / (uint32_t)ud;
    if (q > (uint32_t)INT32_MAX) q = (uint32_t)INT32_MAX;
    return neg ? -(int32_t)q : (int32_t)q;
}

bool game_vehicles_position(const GameVehicles *garage, unsigned index, int32_t out_pos[3])
{
    if (!garage || !out_pos || index >= garage->count) return false;
    const GameVehicle *v = &garage->vehicles[index];
    if (!v->available) return false;
    for (unsigned axis = 0; axis < 3; ++axis) out_pos[axis] = v->position[axis];
    return true;
}

int game_vehicles_segment_hit(const GameVehicles *garage, const int32_t a[3], const int32_t b[3],
                              int32_t expand_q16, int32_t hit_pos[3])
{
    if (!garage || !garage->rules || !a || !b) return -1;
    int best_idx = -1;
    int32_t best_t = Q16 + 1;
    for (unsigned i = 0; i < garage->count; ++i) {
        const GameVehicle *v = &garage->vehicles[i];
        if (!v->available) continue;
        int32_t r = garage->rules[v->kind].radius_q16 + expand_q16;
        if (r < Q16 / 4) r = Q16 / 4;
        int32_t low[3] = {v->position[0] - r, v->position[1] - r, v->position[2] - (Q16 >> 2)};
        int32_t high[3] = {v->position[0] + r, v->position[1] + r, v->position[2] + r + (Q16 >> 1)};
        int32_t enter = 0, exit_t = Q16;
        bool miss = false;
        for (unsigned axis = 0; axis < 3; ++axis) {
            int32_t s = a[axis], e = b[axis];
            if ((s < low[axis] && e < low[axis]) || (s > high[axis] && e > high[axis])) {
                miss = true;
                break;
            }
            int64_t d = (int64_t)e - s;
            if (!d) continue;
            int32_t n = veh_div_q16((int64_t)(d > 0 ? low[axis] : high[axis]) - s, d);
            int32_t f = veh_div_q16((int64_t)(d > 0 ? high[axis] : low[axis]) - s, d);
            if (n > exit_t || f < enter) {
                miss = true;
                break;
            }
            if (n > enter) enter = n;
            if (f < exit_t) exit_t = f;
        }
        if (!miss && enter >= 0 && enter < best_t) {
            if (enter == 0) {
                /* Do not self-stick when throwing outward from inside/touching a vehicle hull. */
                int64_t toward = (int64_t)(b[0] - a[0]) * (v->position[0] - a[0]) +
                                 (int64_t)(b[1] - a[1]) * (v->position[1] - a[1]);
                if (toward <= 0) continue;
            }
            best_t = enter;
            best_idx = (int)i;
        }
    }
    if (best_idx >= 0 && hit_pos) {
        for (unsigned axis = 0; axis < 3; ++axis)
            hit_pos[axis] = a[axis] + (int32_t)(((int64_t)(b[axis] - a[axis]) * best_t) >> 16);
    }
    return best_idx;
}
