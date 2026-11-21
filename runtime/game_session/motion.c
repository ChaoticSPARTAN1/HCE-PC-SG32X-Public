#include "motion.h"
#include "match.h"
#include "vehicles.h"

static uint32_t read_be32(const uint8_t *p)
{
    return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 |
           (uint32_t)p[2] << 8 | p[3];
}

static int32_t read_signed(const uint8_t *p)
{
    uint32_t value = read_be32(p);
    return value <= INT32_MAX ? (int32_t)value : -1 - (int32_t)~value;
}

static bool capsule_center(const GameMotion *motion, const int32_t eye[3], int32_t center[3])
{
    int64_t z = (int64_t)eye[2] - motion->eye_to_center;
    if (z < INT32_MIN) return false;
    center[0] = eye[0];
    center[1] = eye[1];
    center[2] = (int32_t)z;
    return true;
}

static bool sweep(const GameMotion *motion, const int32_t start[3], const int32_t end[3],
                  NavCollisionHit *hit)
{
    int32_t a[3], b[3];
    return capsule_center(motion, start, a) && capsule_center(motion, end, b) &&
           nav_collision_sweep(motion->tree, a, b, motion->radius, motion->half_segment,
                               hit) == NAV_COLLISION_OK;
}

static bool clear(const GameMotion *motion, const int32_t start[3], const int32_t end[3])
{
    NavCollisionHit hit;
    return sweep(motion, start, end, &hit) && !hit.blocked;
}

static int32_t ladder_feet(const GameMotion *motion, const int32_t eye[3])
{
    return eye[2] - (int32_t)(motion->eye_to_center + motion->radius + motion->half_segment);
}

static bool ladder_reachable(const GameMotion *motion, const int32_t eye[3], const GameLadderContact *contact)
{
    /* Reach across the ladder gap only through known space. */
    const int32_t guard = 4096;
    int32_t reach = contact->distance_q16 - guard;
    if (reach <= (int32_t)motion->radius) return true;
    int32_t body[3], target[3];
    if (!capsule_center(motion, eye, body)) return false;
    target[0] = body[0] - (int32_t)((int64_t)contact->normal_x * reach >> 14);
    target[1] = body[1] - (int32_t)((int64_t)contact->normal_y * reach >> 14);
    target[2] = body[2];
    return !game_motion_blocked((void *)motion, body, target);
}

static bool ladder_exit(const GameMotion *motion, int32_t eye[3],
                        const GameLadderContact *contact, int32_t step)
{
    /* Prefer crossing the lip, then adjacent landings on either side. */
    int32_t x = contact->normal_x, y = contact->normal_y;
    const int32_t directions[][2] = {{-x, -y}, {-y, x}, {y, -x}, {x, y}};
    int32_t feet = ladder_feet(motion, eye);
    if (feet < contact->upper_feet_q16 - 65536) return false;
    for (unsigned i = 0; i < sizeof(directions) / sizeof(*directions); ++i) {
        int32_t target[3] = {eye[0], eye[1], eye[2]};
        int32_t dx = (int32_t)((int64_t)directions[i][0] * step >> 14);
        int32_t dy = (int32_t)((int64_t)directions[i][1] * step >> 14);
        target[0] += dx * 6;
        target[1] += dy * 6;
        if (!clear(motion, eye, target)) continue;
        int32_t below[3] = {target[0], target[1], target[2] - 32768};
        NavCollisionHit support;
        if (!sweep(motion, target, below, &support) || !support.blocked || support.initial_overlap)
            continue;
        GameLadderContact landing;
        if (game_ladder_contact(&motion->ladders, target, feet, motion->radius, &landing) &&
            landing.upper_feet_q16 == contact->upper_feet_q16 &&
            landing.distance_q16 <= contact->distance_q16)
            continue;
        eye[0] += dx;
        eye[1] += dy;
        return true;
    }
    return false;
}

static bool ladder_move(const GameMotion *motion, ViewerFlightState *next, const ViewerFlightCommand *command)
{
    int32_t *eye = next->current.position;
    int32_t feet = ladder_feet(motion, eye);
    GameLadderContact contact;
    if (!game_ladder_contact(&motion->ladders, eye, feet, motion->radius, &contact) ||
        !ladder_reachable(motion, eye, &contact))
        return false;
    int32_t step = (int32_t)((int64_t)motion->rates.linear_q16_per_second * motion->step_time_q16 >> 16);
    int32_t rise = (int32_t)(2 * motion->step_time_q16);
    if (motion->ladder_mode == GAME_LADDER_CLASSIC) {
        const int32_t *forward = &next->current.basis[6];
        int64_t facing = (int64_t)forward[0] * contact.normal_x + (int64_t)forward[1] * contact.normal_y;
        if (facing > (INT64_C(1) << 43)) return false;
        rise = command->forward * step;
    }
    if (!rise) return true;
    int32_t target[3] = {eye[0], eye[1], eye[2] + rise};
    if (rise < 0 && feet + rise < contact.lower_feet_q16) return false;
    bool vertical_clear = clear(motion, eye, target);
    if (rise > 0 && (feet >= contact.upper_feet_q16 || !vertical_clear)) {
        if (ladder_exit(motion, eye, &contact, step)) return true;
        if (feet >= contact.upper_feet_q16 + 4096) return true;
        if (!vertical_clear) {
            /* Search the immediate climb gap for clearance around a lip. */
            int32_t x = contact.normal_x, y = contact.normal_y;
            const int32_t directions[][2] = {{x, y}, {-y, x}, {y, -x}};
            for (unsigned i = 0; i < sizeof(directions) / sizeof(*directions); ++i) {
                target[0] = eye[0] + (int32_t)((int64_t)directions[i][0] * step >> 14);
                target[1] = eye[1] + (int32_t)((int64_t)directions[i][1] * step >> 14);
                GameLadderContact nearby;
                if (!game_ladder_contact(&motion->ladders, target, feet + rise, motion->radius, &nearby) ||
                    !clear(motion, eye, target))
                    continue;
                for (unsigned axis = 0; axis < 3; ++axis) eye[axis] = target[axis];
                break;
            }
            return true;
        }
    }
    if (vertical_clear) eye[2] = target[2];
    return true;
}

static bool spawn_camera(const uint8_t *record, ViewCamera *out)
{
    const int32_t unit = INT32_C(1073741824);
    ViewCamera base = {{read_signed(record), read_signed(record + 4), read_signed(record + 8)},
                       {0, -unit, 0, 0, 0, unit, unit, 0, 0}};
    ViewerFlightState state;
    ViewerFlightCommand command = {0};
    ViewerFlightRates rates = {1, 1, 1};
    if (viewer_flight_initialize(&base, &state) != VIEWER_FLIGHT_OK) return false;
    /* The flight camera turns toward its right vector for positive yaw. */
    state.yaw_turn32 = 0u - read_be32(record + 12);
    return viewer_flight_step(&state, &command, &rates, 0, out) == VIEWER_FLIGHT_OK;
}

bool game_spawns_open_mode(const uint8_t *data, uint32_t bytes, const GameMotion *motion,
                           ViewCamera *cameras, uint16_t capacity, uint16_t *count, uint8_t *ctf_teams,
                           unsigned mode)
{
    uint32_t records;
    uint16_t used = 0;
    if (!data || !motion || !cameras || !count || bytes < 16 ||
        mode > MATCH_ODDBALL || (mode == MATCH_CTF && !ctf_teams) ||
        read_be32(data) != UINT32_C(0x53504e31) || read_be32(data + 4) != 1 ||
        read_be32(data + 8) != bytes || (bytes - 16) % 32)
        return false;
    records = read_be32(data + 12);
    if (records != (bytes - 16) / 32 || records > capacity) return false;
    unsigned source_mode = mode == MATCH_SLAYER ? 2u : mode == MATCH_CTF ? 1u : 3u;
    for (uint32_t i = 0; i < records; ++i) {
        const uint8_t *record = data + 16 + 32 * i;
        bool eligible = false;
        unsigned team = (unsigned)record[18] << 8 | record[19];
        ViewCamera camera;
        NavCollisionHit hit;
        for (unsigned j = 0; j < 4; ++j) {
            unsigned type = (unsigned)record[20 + 2 * j] << 8 | record[21 + 2 * j];
            if (type > 14) return false;
            eligible |= type == 12 || type == source_mode || (mode != MATCH_CTF && (type == 13 || type == 14));
        }
        if (!eligible || (ctf_teams && team > 1)) continue;
        if (!spawn_camera(record, &camera) ||
            !sweep(motion, camera.position, camera.position, &hit) || hit.blocked)
            return false;
        if (ctf_teams) ctf_teams[used] = (uint8_t)team;
        cameras[used++] = camera;
    }
    if (!used) return false;
    *count = used;
    return true;
}

bool game_spawns_open(const uint8_t *data, uint32_t bytes, const GameMotion *motion,
                      ViewCamera *cameras, uint16_t capacity, uint16_t *count, uint8_t *ctf_teams)
{
    return game_spawns_open_mode(data, bytes, motion, cameras, capacity, count, ctf_teams,
                                 ctf_teams ? MATCH_CTF : MATCH_SLAYER);
}

bool game_motion_move(void *context, ViewerFlightState *flight,
                      const ViewerFlightCommand *command)
{
    const GameMotion *motion = context;
    ViewerFlightState next = *flight;
    ViewCamera view;
    NavCollisionHit hit;
    ViewerFlightCommand yaw_move = *command;
    ViewerFlightCommand pitch_only = {0};
    int32_t pitch = next.pitch_turn32;

    bool yaw_changed = command->forward || command->strafe || command->yaw;
    if (yaw_changed) {
        next.pitch_turn32 = 0;
        yaw_move.pitch = 0;
        if (viewer_flight_step(&next, &yaw_move, &motion->rates, motion->step_time_q16,
                               &view) != VIEWER_FLIGHT_OK)
            return false;
        if (command->forward || command->strafe) {
            if (!sweep(motion, flight->current.position, view.position, &hit)) return false;
            if (hit.blocked) {
                for (unsigned i = 0; i < 3; ++i) next.current.position[i] = flight->current.position[i];
            }
        }
    }
    if (motion->ladders.count && command->forward > 0) {
        const int32_t *before = flight->current.position;
        GameLadderContact current;
        if (game_ladder_contact(&motion->ladders, before, ladder_feet(motion, before), motion->radius, &current)) {
            int32_t *after = next.current.position;
            int64_t toward = (int64_t)(after[0] - before[0]) * current.normal_x +
                             (int64_t)(after[1] - before[1]) * current.normal_y;
            /* Holding forward on the ladder must not pull the capsule under its lip. */
            if (toward < 0 && ladder_reachable(motion, before, &current)) {
                after[0] = before[0];
                after[1] = before[1];
            }
        }
    }
    bool on_ladder = motion->ladders.count && ladder_move(motion, &next, command);
    if (motion->settle_q16 && !on_ladder) {
        int32_t floor[3] = {next.current.position[0], next.current.position[1], next.current.position[2]};
        int64_t end_z = (int64_t)floor[2] - motion->settle_q16;
        if (end_z < INT32_MIN) return false;
        floor[2] = (int32_t)end_z;
        if (!sweep(motion, next.current.position, floor, &hit)) return false;
        if (!hit.blocked) next.current.position[2] = floor[2];
        else if (!hit.initial_overlap) {
            int32_t drop = (int32_t)((uint64_t)motion->settle_q16 * hit.fraction_q16 >> 16);
            if (drop > 16) next.current.position[2] -= drop - 16;
        }
    }
    if (command->pitch || (yaw_changed && pitch)) {
        next.pitch_turn32 = pitch;
        pitch_only.pitch = command->pitch;
        if (viewer_flight_step(&next, &pitch_only, &motion->rates, motion->step_time_q16,
                               &view) != VIEWER_FLIGHT_OK)
            return false;
    }
    *flight = next;
    return true;
}

bool game_motion_blocked(void *context, const int32_t start[3], const int32_t end[3])
{
    const GameMotion *motion = context;
    NavCollisionHit hit;
    return nav_collision_sweep(motion->tree, start, end, 0, 0, &hit) != NAV_COLLISION_OK || hit.blocked;
}

bool game_motion_projectile_contact(void *context, const int32_t start[3], const int32_t end[3], int32_t hit[3])
{
    const GameMotion *motion = context;
    NavCollisionHit contact;
    if (nav_collision_sweep(motion->tree, start, end, 0, 0, &contact) != NAV_COLLISION_OK) return true;
    if (!contact.blocked) return false;
    /* The interval begins at the conservative hull. Stop a fraction short so
       that splash visibility starts outside the blocked interval. */
    uint32_t fraction = contact.fraction_q16 ? contact.fraction_q16 - 1u : 0;
    for (unsigned i = 0; i < 3; ++i)
        hit[i] = start[i] + (int32_t)((int64_t)(end[i] - start[i]) * fraction / 65536);
    return true;
}

bool game_motion_route_clear(void *context, const int32_t start[3], const int32_t end[3])
{
    const GameMotion *motion = context;
    if (!motion || !start || !end || start[2] > INT32_MAX - 32 || end[2] > INT32_MAX - 32)
        return false;
    /* Avoid rejecting floor-tangent endpoints on fixed-point rounding alone. */
    int32_t a[3] = {start[0], start[1], start[2] + 32};
    int32_t b[3] = {end[0], end[1], end[2] + 32};
    return clear(motion, a, b);
}

bool game_motion_teleport_clear(void *context, void *vehicles, const int32_t eye[3])
{
    const GameMotion *motion = context;
    const GameVehicles *garage = vehicles;
    NavCollisionHit hit;
    int32_t center[3];
    if (!capsule_center(motion, eye, center) || !sweep(motion, eye, eye, &hit) || hit.blocked)
        return false;
    if (!garage) return true;
    for (unsigned i = 0; i < garage->count; ++i) {
        const GameVehicle *vehicle = &garage->vehicles[i];
        if (!vehicle->available) continue;
        int32_t radius = garage->rules[vehicle->kind].radius_q16;
        int32_t height = radius + (int32_t)(motion->radius + motion->half_segment);
        int32_t reach = radius + (int32_t)motion->radius;
        int32_t dx = center[0] - vehicle->position[0], dy = center[1] - vehicle->position[1];
        int32_t dz = center[2] - vehicle->position[2];
        if (dz > -height && dz < height && dx > -reach && dx < reach &&
            dy > -reach && dy < reach &&
            (int64_t)dx * dx + (int64_t)dy * dy < (int64_t)reach * reach) return false;
    }
    return true;
}
