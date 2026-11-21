#include "vehicles.h"

enum {
    VEHICLE_HEADER = 16, VEHICLE_RULE_V1_ROW = 176, VEHICLE_RULE_V2_ROW = 240,
    VEHICLE_SECONDARY_ROW = 56, VEHICLE_SECONDARIES = 2, VEHICLE_PLACEMENT_ROW = 32,
    SEAT_LOCKED = 2, SEAT_DRIVER = 4, SEAT_GUNNER = 8,
    SEAT_PERSONAL_WEAPONS = 32, SEAT_NEEDS_DRIVER = 512,
    SUPPRESS_WALK = MATCH_VEHICLE_MOVE | MATCH_VEHICLE_ACTIONS,
    Q16 = 65536, MAX_COORDINATE = 1 << 28
};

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

bool game_vehicle_rules_open(const uint8_t *packet, size_t bytes, GameVehicleRule out[GAME_VEHICLE_TYPES])
{
    unsigned i, j, stride;
    if (!packet || !out || bytes < VEHICLE_HEADER || dword(packet + 8) != bytes ||
        dword(packet + 12) != GAME_VEHICLE_TYPES) return false;
    bool secondary = dword(packet) == 0x47565233u && dword(packet + 4) == 3;
    bool modern = secondary || (dword(packet) == 0x47565232u && dword(packet + 4) == 2);
    if (!modern && (dword(packet) != 0x47565231u || dword(packet + 4) != 1)) return false;
    stride = modern ? VEHICLE_RULE_V2_ROW : VEHICLE_RULE_V1_ROW;
    unsigned fixed = VEHICLE_HEADER + GAME_VEHICLE_TYPES * stride;
    if (bytes != fixed + (secondary ? VEHICLE_SECONDARIES * VEHICLE_SECONDARY_ROW : 0)) return false;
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
    if (mode != MATCH_SLAYER && mode != MATCH_CTF && mode != MATCH_ODDBALL) return false;
    unsigned default_bit = mode == MATCH_CTF ? 2u : mode == MATCH_ODDBALL ? 8u : 1u;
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
        *v = (GameVehicle){
            .position = {(int32_t)dword(row), (int32_t)dword(row + 4), (int32_t)dword(row + 8)},
            .yaw = dword(row + 12), .pitch = dword(row + 16), .roll = dword(row + 20),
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

static bool vehicle_pose(const GameVehicle *v, ViewCamera *out)
{
    const ViewerFlightRates rates = {1, 1, 0};
    const ViewerFlightCommand still = {0};
    ViewCamera initial = {{v->position[0], v->position[1], v->position[2]},
                         {0, -1073741824, 0, 0, 0, 1073741824, 1073741824, 0, 0}};
    ViewerFlightState flight;
    if (viewer_flight_initialize(&initial, &flight) != VIEWER_FLIGHT_OK) return false;
    flight.yaw_turn32 = 0u - v->yaw;
    return viewer_flight_step(&flight, &still, &rates, 0, out) == VIEWER_FLIGHT_OK;
}

static void camera_offset(const ViewCamera *body, const int32_t offset[3], int32_t position[3])
{
    unsigned axis;
    for (axis = 0; axis < 3; ++axis) {
        int64_t value = (int64_t)body->basis[6 + axis] * offset[0] -
                        (int64_t)body->basis[axis] * offset[1] +
                        (int64_t)body->basis[3 + axis] * offset[2];
        position[axis] += (int32_t)(value / (1L << 30));
    }
}

static void seat_camera(const ViewCamera *body, const GameVehicleSeat *seat, ViewCamera *out)
{
    *out = *body;
    camera_offset(body, seat->camera, out->position);
}

static uint64_t distance2(const int32_t a[3], const int32_t b[3])
{
    uint64_t result = 0;
    unsigned axis;
    for (axis = 0; axis < 3; ++axis) {
        int64_t value = ((int64_t)a[axis] - b[axis]) / 256;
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

static void leave(GameVehicle *v, MatchActor *actor)
{
    v->occupants[actor->seat] = MATCH_NONE;
    actor->vehicle = actor->seat = MATCH_NONE;
}

static bool exit_seat(GameVehicle *v, const GameVehicleRule *rule, MatchState *match, MatchActor *actor)
{
    ViewCamera exit = actor->flight.current;
    ViewCamera body;
    int direction;
    if (!vehicle_pose(v, &body)) return false;
    for (direction = -1; direction <= 1; direction += 2) {
        unsigned axis;
        int32_t clear = rule->radius_q16 + 2 * match->rules->hit_radius_q16;
        exit.position[2] = v->position[2] + match->rules->eye_to_center_q16 + match->rules->hit_half_height_q16;
        for (axis = 0; axis < 2; ++axis) {
            exit.position[axis] = v->position[axis] +
                (int32_t)((int64_t)body.basis[axis] * clear * direction / (1L << 30));
        }
        if (!bounded(exit.position) || match->world.blocked(match->world.context, actor->flight.current.position, exit.position)) continue;
        if (viewer_flight_initialize(&exit, &actor->flight) == VIEWER_FLIGHT_OK) {
            leave(v, actor);
            return true;
        }
    }
    return false;
}

static bool enter_seat(GameVehicles *garage, MatchState *match, unsigned actor_id)
{
    MatchActor *actor = &match->actors[actor_id];
    unsigned i, chosen = GAME_VEHICLE_MAX, chosen_seat = 0;
    uint64_t best = UINT64_MAX;
    ViewCamera best_camera;
    for (i = 0; i < garage->count; ++i) {
        GameVehicle *v = &garage->vehicles[i];
        const GameVehicleRule *rule = &garage->rules[v->kind];
        unsigned seat;
        uint32_t reach = (uint32_t)(rule->radius_q16 + 2 * match->rules->hit_radius_q16) / 256u;
        ViewCamera body;
        if (!v->available || distance2(actor->flight.current.position, v->position) > (uint64_t)reach * reach ||
            !vehicle_pose(v, &body)) continue;
        for (seat = 0; seat < rule->seat_count; ++seat) {
            const GameVehicleSeat *binding = &rule->seats[seat];
            ViewCamera camera;
            uint64_t distance;
            if (v->occupants[seat] != MATCH_NONE || (binding->flags & SEAT_LOCKED) ||
                ((binding->flags & SEAT_NEEDS_DRIVER) && !has_driver(v, rule))) continue;
            seat_camera(&body, binding, &camera);
            distance = distance2(actor->flight.current.position, camera.position);
            if (distance >= best || distance > (uint64_t)reach * reach ||
                match->world.blocked(match->world.context, actor->flight.current.position, camera.position)) continue;
            chosen = i;
            chosen_seat = seat;
            best_camera = camera;
            best = distance;
        }
    }
    if (chosen == GAME_VEHICLE_MAX || viewer_flight_initialize(&best_camera, &actor->flight) != VIEWER_FLIGHT_OK) return false;
    garage->vehicles[chosen].occupants[chosen_seat] = (uint8_t)actor_id;
    actor->vehicle = (uint8_t)chosen;
    actor->seat = (uint8_t)chosen_seat;
    return true;
}

static int32_t approach(int32_t current, int32_t target, int32_t delta)
{
    if (!delta) return target;
    if (current < target) return target - current < delta ? target : current + delta;
    if (current > target) return current - target < delta ? target : current - delta;
    return current;
}

static void drive(GameVehicle *v, const GameVehicleRule *rule, const GameVehicleSeat *seat,
                  MatchState *match, const ViewerFlightCommand *control)
{
    ViewCamera body, previous, destination;
    int32_t goal = control->forward > 0 ? rule->forward_q16 : control->forward < 0 ? -rule->reverse_q16 : 0;
    unsigned axis;
    if (control->yaw > 0) v->yaw -= seat->yaw_per_tick;
    else if (control->yaw < 0) v->yaw += seat->yaw_per_tick;
    if (!vehicle_pose(v, &body)) return;
    v->speed_q16 = approach(v->speed_q16, goal, goal ? rule->accel_q16 : rule->decel_q16);
    if (!v->speed_q16) return;
    seat_camera(&body, seat, &previous);
    destination = previous;
    for (axis = 0; axis < 2; ++axis) {
        destination.position[axis] += (int32_t)((int64_t)body.basis[6 + axis] * v->speed_q16 / (1L << 30));
    }
    if (!bounded(destination.position) || match->world.blocked(match->world.context, previous.position, destination.position)) {
        v->speed_q16 = 0;
        return;
    }
    for (axis = 0; axis < 2; ++axis) v->position[axis] += destination.position[axis] - previous.position[axis];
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
           (rule->seats[actor->seat].flags & SEAT_GUNNER);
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
    if (!actor->alive) {
        leave(vehicle, actor);
        return SUPPRESS_WALK;
    }
    if (command->pressed & MATCH_VEHICLE) {
        exit_seat(vehicle, rule, match, actor);
        return SUPPRESS_WALK;
    }
    bool drives = (seat->flags & SEAT_DRIVER) && vehicle->kind != GAME_VEHICLE_STATIONARY_TURRET;
    if (drives) drive(vehicle, rule, seat, match, &command->move);
    if (!vehicle_pose(vehicle, &body)) return SUPPRESS_WALK;
    seat_camera(&body, seat, &camera);
    if (drives) viewer_flight_initialize(&camera, &actor->flight);
    else {
        ViewerFlightCommand look = { .yaw = command->move.yaw, .pitch = command->move.pitch };
        ViewerFlightRates rate = {1, seat->yaw_per_tick ? seat->yaw_per_tick : 1, 0x30000000u};
        unsigned i;
        for (i = 0; i < 3; ++i) actor->flight.current.position[i] = camera.position[i];
        if (seat->yaw_per_tick) viewer_flight_step(&actor->flight, &look, &rate, 65536, &camera);
    }
    if (seat->flags & SEAT_GUNNER) {
        if (vehicle->kind == GAME_VEHICLE_ROCKET_HOG || vehicle->kind == GAME_VEHICLE_STATIONARY_TURRET) {
            int32_t x = actor->flight.current.basis[6] >> 16, y = actor->flight.current.basis[7] >> 16;
            int32_t front = x * (body.basis[6] >> 16) + y * (body.basis[7] >> 16);
            int32_t left = -x * (body.basis[0] >> 16) - y * (body.basis[1] >> 16);
            vehicle->turret_heading = ((front < 0 ? -front : front) >= (left < 0 ? -left : left))
                ? (front < 0 ? 2 : 0) : (left < 0 ? 3 : 1);
        }
        mounted_actions(vehicle, rule, match, actor_id, command, &body);
    }
    return seat->flags & SEAT_PERSONAL_WEAPONS ? MATCH_VEHICLE_MOVE : SUPPRESS_WALK;
}
