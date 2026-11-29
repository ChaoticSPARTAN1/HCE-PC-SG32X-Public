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
    const int32_t guard = 10240;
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
    /* Prefer crossing the lip, then adjacent landings on either side.
       Try both current elevation and a small step-up over top-lip curbs. */
    int32_t x = contact->normal_x, y = contact->normal_y;
    const int32_t directions[][2] = {{-x, -y}, {-y, x}, {y, -x}, {x, y}};
    int32_t feet = ladder_feet(motion, eye);
    if (feet < contact->upper_feet_q16 - 49152) return false;
    static const int32_t lifts[3] = {0, 12288, 24576};
    for (unsigned l = 0; l < 3u; ++l) {
        int32_t base[3] = {eye[0], eye[1], eye[2] + lifts[l]};
        if (lifts[l] && !clear(motion, eye, base)) continue;
        for (unsigned i = 0; i < sizeof(directions) / sizeof(*directions); ++i) {
            int32_t target[3] = {base[0], base[1], base[2]};
            int32_t dx = (int32_t)((int64_t)directions[i][0] * step >> 14);
            int32_t dy = (int32_t)((int64_t)directions[i][1] * step >> 14);
            target[0] += dx * 6;
            target[1] += dy * 6;
            if (!clear(motion, base, target)) continue;
            int32_t below[3] = {target[0], target[1], target[2] - 49152};
            NavCollisionHit support;
            if (!sweep(motion, target, below, &support) || !support.blocked || support.initial_overlap)
                continue;
            GameLadderContact landing;
            if (game_ladder_contact(&motion->ladders, target, feet + lifts[l], motion->radius, &landing) &&
                landing.upper_feet_q16 == contact->upper_feet_q16 &&
                landing.distance_q16 <= contact->distance_q16)
                continue;
            eye[0] += dx * 2;
            eye[1] += dy * 2;
            eye[2] = base[2];
            return true;
        }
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
    /* Ladders act as smooth lifts by default: touching a ladder lifts smoothly upward
       unless backing away; classic mode requires facing the ladder. */
    int32_t rise = (int32_t)(3 * motion->step_time_q16);
    if (motion->ladder_mode == GAME_LADDER_CLASSIC) {
        const int32_t *forward = &next->current.basis[6];
        int64_t facing = (int64_t)forward[0] * contact.normal_x + (int64_t)forward[1] * contact.normal_y;
        if (facing > (INT64_C(1) << 43)) return false;
        rise = command->forward * step;
    } else if (command->forward < 0) {
        rise = -rise;
    }
    if (!rise) return true;
    int32_t target[3] = {eye[0], eye[1], eye[2] + rise};
    if (rise < 0 && feet + rise < contact.lower_feet_q16) return false;
    bool vertical_clear = clear(motion, eye, target);
    if (rise > 0 && (feet >= contact.upper_feet_q16 - 16384 || !vertical_clear)) {
        if (ladder_exit(motion, eye, &contact, step)) return true;
        if (feet >= contact.upper_feet_q16 + 4096) return true;
        if (!vertical_clear) {
            /* Search the immediate climb gap for clearance around a lip. */
            int32_t x = contact.normal_x, y = contact.normal_y;
            const int32_t directions[][2] = {{-x, -y}, {x, y}, {-y, x}, {y, -x}};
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

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
__attribute__((optimize("Os")))
#endif
bool game_spawns_open_mode(const uint8_t *data, uint32_t bytes, const GameMotion *motion,
                           ViewCamera *cameras, uint16_t capacity, uint16_t *count, uint8_t *ctf_teams,
                           unsigned mode)
{
    uint32_t records;
    uint16_t used = 0;
    if (!data || !motion || !cameras || !count || bytes < 16 ||
        mode > MATCH_KOTH || (mode == MATCH_CTF && !ctf_teams) ||
        read_be32(data) != UINT32_C(0x53504e31) || read_be32(data + 4) != 1 ||
        read_be32(data + 8) != bytes || (bytes - 16) % 32)
        return false;
    records = read_be32(data + 12);
    if (records != (bytes - 16) / 32 || records > MATCH_MAX_SPAWNS) return false;
    unsigned source_mode = mode == MATCH_SLAYER ? 2u : mode == MATCH_CTF ? 1u :
                           mode == MATCH_ODDBALL ? 3u : 4u;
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
        if (used >= capacity || !spawn_camera(record, &camera) ||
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

static bool sweep_crouch(const GameMotion *motion, const int32_t start[3], const int32_t end[3],
                         bool crouched, NavCollisionHit *hit);

/* The owned cyborg_mp biped stores its cosine maximum slope angle as float32. */
enum { WALKABLE_NORMAL_Z_Q30 = 759250112 };

static bool try_step_incline(const GameMotion *motion, const int32_t start[3],
                             const int32_t goal[3], int32_t lift, bool crouched, int32_t out[3])
{
    /* Test forward clearance at lifted height FIRST so solid vertical walls reject in 1 sweep
       instead of burning an upward sweep before discovering it is a tall wall. */
    enum { SKIN_Q16 = 256 };
    NavCollisionHit up_hit, fwd_hit, dn_hit;
    int32_t lifted[3] = {start[0], start[1], start[2] + lift};
    int32_t moved[3] = {goal[0], goal[1], lifted[2]};
    if (!sweep_crouch(motion, lifted, moved, crouched, &fwd_hit)) return false;
    if (fwd_hit.blocked && fwd_hit.initial_overlap && lift > 19661) {
        /* Low ceiling / doorway ramp: retry once at half lift before rejecting. */
        lift >>= 1;
        lifted[2] = start[2] + lift;
        moved[2] = lifted[2];
        if (!sweep_crouch(motion, lifted, moved, crouched, &fwd_hit)) return false;
    }
    if (fwd_hit.blocked) {
        if (fwd_hit.initial_overlap || fwd_hit.fraction_q16 <= 4096u) return false;
        uint32_t frac = fwd_hit.fraction_q16 - 512u;
        moved[0] = lifted[0] + (int32_t)(((int64_t)(goal[0] - lifted[0]) * frac) >> 16);
        moved[1] = lifted[1] + (int32_t)(((int64_t)(goal[1] - lifted[1]) * frac) >> 16);
    }
    if (!sweep_crouch(motion, start, lifted, crouched, &up_hit)) return false;
    if (up_hit.blocked && !up_hit.initial_overlap) return false;
    /* Lifted position is already proven clear at t=0 by !fwd_hit.initial_overlap above. */
    int32_t settle[3] = {moved[0], moved[1], moved[2] - lift - 2048};
    if (!sweep_crouch(motion, moved, settle, crouched, &dn_hit)) return false;
    if (dn_hit.blocked) {
        if (dn_hit.initial_overlap) return false;
        int32_t dn_norm[3] = {0, 0, INT32_C(1073741824)};
        (void)nav_collision_material(motion->tree, &dn_hit, dn_norm);
        if (dn_norm[2] < WALKABLE_NORMAL_Z_Q30) return false;
        int32_t drop = (int32_t)(((uint64_t)(uint32_t)(lift + 2048) * dn_hit.fraction_q16) >> 16);
        if (drop > SKIN_Q16) moved[2] -= drop - SKIN_Q16;
    } else {
        moved[2] = start[2];
    }
    out[0] = moved[0];
    out[1] = moved[1];
    out[2] = moved[2];
    return true;
}

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
__attribute__((noinline))
#endif
static bool try_wall_slide(const GameMotion *motion, const int32_t base[3],
                           const int32_t slide[3], bool crouched, int32_t out[3])
{
    NavCollisionHit slide_hit;
    if (!sweep_crouch(motion, base, slide, crouched, &slide_hit)) return false;
    if (!slide_hit.blocked) {
        out[0] = slide[0];
        out[1] = slide[1];
        out[2] = slide[2];
        return true;
    }
    if (!slide_hit.initial_overlap && slide_hit.fraction_q16 > 1024u) {
        uint32_t frac = slide_hit.fraction_q16 - 256u;
        out[0] = base[0] + (int32_t)(((int64_t)(slide[0] - base[0]) * frac) >> 16);
        out[1] = base[1] + (int32_t)(((int64_t)(slide[1] - base[1]) * frac) >> 16);
        out[2] = base[2];
        return true;
    }
    return false;
}

/* The fixed-point dot products for one movement tick have small quotients. */
static __attribute__((noinline)) uint32_t movement_quotient(uint64_t magnitude, uint32_t norm)
{
    uint64_t divisor = norm;
    uint32_t bit = 1, quotient = 0;
    while (divisor < magnitude && bit < (UINT32_C(1) << 31)) {
        divisor <<= 1;
        bit <<= 1;
    }
    do {
        if (magnitude >= divisor) {
            magnitude -= divisor;
            quotient |= bit;
        }
        divisor >>= 1;
        bit >>= 1;
    } while (bit);
    return quotient;
}

void game_motion_set_turn_rate(void *context, uint32_t angular_turn32)
{
    GameMotion *motion = context;
    if (motion) motion->active_angular_turn32 = angular_turn32;
}

bool game_motion_move_crouched(void *context, ViewerFlightState *flight,
                               const ViewerFlightCommand *command, bool crouched)
{
    const GameMotion *motion = context;
    ViewerFlightRates rates = motion->rates;
    uint32_t step_time = motion->step_time_q16;
    if (motion->active_angular_turn32 == 1u) {
        if (step_time <= 32768u) step_time <<= 1;
        /* Responsive bot turn speed (~112 deg/s) so staggered bots snap onto enemies cleanly. */
        rates.angular_turn32_per_second +=
            rates.angular_turn32_per_second + (rates.angular_turn32_per_second >> 1);
    } else if (motion->active_angular_turn32) {
        rates.angular_turn32_per_second = motion->active_angular_turn32;
    }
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
        if (viewer_flight_step(&next, &yaw_move, &rates, step_time,
                               &view) != VIEWER_FLIGHT_OK)
            return false;
        if (command->forward || command->strafe) {
            const int32_t *orig = flight->current.position;
            if (!sweep_crouch(motion, orig, view.position, crouched, &hit)) return false;
            if (hit.blocked) {
                int32_t resolved[3] = {orig[0], orig[1], orig[2]};
                int32_t normal_q30[3] = {0, 0, 0};
                uint8_t mat = nav_collision_material(motion->tree, &hit, normal_q30);
                /* Check hit plane normal FIRST (zero extra BSP sweeps!):
                   - Walkable incline (nz >= cos(45 deg)): 1 lifted step-up (24576 = 0.375u).
                   - Steep face (nz < cos(45 deg)): glancing wall hits slide along tangent;
                     head-on stair risers fall through to try_step_incline (which verifies flat tread). */
                bool tried_step = hit.initial_overlap || normal_q30[2] >= WALKABLE_NORMAL_Z_Q30;
                if (!tried_step ||
                    !try_step_incline(motion, orig, view.position, 24576, crouched, resolved)) {
                    /* The stair lift can hit a low ceiling even when the
                       walkable plane has room for an ascending capsule. */
                    if (tried_step && !hit.initial_overlap) {
                        int64_t rise = (int64_t)(orig[0] - view.position[0]) * normal_q30[0]
                                     + (int64_t)(orig[1] - view.position[1]) * normal_q30[1];
                        if (rise > 0) {
                            NavCollisionHit diagonal;
                            resolved[0] = view.position[0];
                            resolved[1] = view.position[1];
                            resolved[2] = orig[2] + 1 + (int32_t)movement_quotient((uint64_t)rise, normal_q30[2]);
                            if (sweep_crouch(motion, orig, resolved, crouched, &diagonal) && !diagonal.blocked)
                                goto validate_contact;
                        }
                    }
                    int32_t base[3] = {orig[0], orig[1], orig[2]};
                    if (!hit.initial_overlap && hit.fraction_q16 > 512u) {
                        uint32_t frac = hit.fraction_q16 - 256u;
                        base[0] = orig[0] + (int32_t)(((int64_t)(view.position[0] - orig[0]) * frac) >> 16);
                        base[1] = orig[1] + (int32_t)(((int64_t)(view.position[1] - orig[1]) * frac) >> 16);
                    }
                    int32_t rem_x = view.position[0] - base[0];
                    int32_t rem_y = view.position[1] - base[1];
                    int32_t rem_mag = (rem_x < 0 ? -rem_x : rem_x) + (rem_y < 0 ? -rem_y : rem_y);
                    int64_t hlen2 = (int64_t)normal_q30[0] * normal_q30[0] +
                                    (int64_t)normal_q30[1] * normal_q30[1];
                    bool have_slide = false, slid = false;
                    int32_t slide[3] = {base[0], base[1], base[2]};
                    int32_t slide_mag = 0;
                    if (mat != UINT8_MAX && hlen2 > (INT64_C(1) << 52)) {
                        int64_t dot = (int64_t)rem_x * normal_q30[0] + (int64_t)rem_y * normal_q30[1];
                        int32_t sdx = rem_x, sdy = rem_y;
                        if (dot < 0) {
                            /* An inclined wall's XY normal has length below one. */
                            int32_t along = -(int32_t)movement_quotient((uint64_t)-dot, (uint32_t)(hlen2 >> 30));
                            sdx -= (int32_t)(((int64_t)along * normal_q30[0]) >> 30);
                            sdy -= (int32_t)(((int64_t)along * normal_q30[1]) >> 30);
                        }
                        /* Tiny 64 Q16 outward skin nudge prevents re-colliding with the same plane. */
                        slide[0] = base[0] + sdx + (normal_q30[0] >> 24);
                        slide[1] = base[1] + sdy + (normal_q30[1] >> 24);
                        slide_mag = (sdx < 0 ? -sdx : sdx) + (sdy < 0 ? -sdy : sdy);
                        have_slide = slide_mag > 256;
                    }
                    if (have_slide && slide_mag >= (rem_mag >> 1)) {
                        slid = try_wall_slide(motion, base, slide, crouched, resolved);
                        if (!slid && !tried_step)
                            slid = try_step_incline(motion, orig, view.position, 12288, crouched, resolved);
                    } else {
                        if (!tried_step)
                            slid = try_step_incline(motion, orig, view.position, 19661, crouched, resolved);
                        if (!slid && have_slide)
                            slid = try_wall_slide(motion, base, slide, crouched, resolved);
                    }
                    if (!slid) {
                        resolved[0] = base[0];
                        resolved[1] = base[1];
                        resolved[2] = base[2];
                    }
                }
validate_contact:
                /* A clipped, interpolated point can round onto the solid side of a
                   BSP plane even after its time of contact was backed off. */
                const int32_t *destination = orig;
                if ((resolved[0] != orig[0] || resolved[1] != orig[1] || resolved[2] != orig[2]) &&
                    sweep_crouch(motion, resolved, resolved, crouched, &hit) && !hit.blocked)
                    destination = resolved;
                for (unsigned axis = 0; axis < 3; ++axis)
                    next.current.position[axis] = destination[axis];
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
    if (motion->settle_q16 && !on_ladder && !motion->vertical_physics) {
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
        if (viewer_flight_step(&next, &pitch_only, &rates, step_time,
                               &view) != VIEWER_FLIGHT_OK)
            return false;
    }
    *flight = next;
    return true;
}

bool game_motion_move(void *context, ViewerFlightState *flight,
                      const ViewerFlightCommand *command)
{
    return game_motion_move_crouched(context, flight, command, false);
}

bool game_motion_can_stand(void *context, const int32_t raised_eye[3])
{
    const GameMotion *motion = context;
    NavCollisionHit hit;
    return motion && raised_eye && sweep(motion, raised_eye, raised_eye, &hit) && !hit.blocked;
}

static bool sweep_crouch(const GameMotion *motion, const int32_t start[3], const int32_t end[3],
                         bool crouched, NavCollisionHit *hit)
{
    int32_t a[3], b[3];
    uint32_t half_seg = motion->half_segment;
    uint32_t eye_drop = motion->eye_to_center;
    if (crouched) {
        uint32_t shrink = half_seg > 8848u ? 8848u : half_seg >> 1;
        half_seg -= shrink;
        if (eye_drop > shrink) eye_drop -= shrink;
    }
    int64_t za = (int64_t)start[2] - eye_drop, zb = (int64_t)end[2] - eye_drop;
    if (za < INT32_MIN || zb < INT32_MIN) return false;
    a[0] = start[0]; a[1] = start[1]; a[2] = (int32_t)za;
    b[0] = end[0]; b[1] = end[1]; b[2] = (int32_t)zb;
    return nav_collision_sweep(motion->tree, a, b, motion->radius, half_seg, hit) == NAV_COLLISION_OK;
}

bool game_motion_vertical(void *context, int32_t position[3], int32_t *vz_q16,
                          bool jump, bool crouched, uint8_t *grounded, int32_t *land_speed_q16)
{
    /* Halo CE cyborg_mp.bipd jump velocity (0.070u/tick) & globals.matg gravity (0.00357u/tick^2). */
    enum { JUMP_VEL_Q16 = 4588, GRAVITY_Q16 = 234, TERMINAL_VEL_Q16 = -22479,
           FLOOR_PROBE_Q16 = 512, FLOOR_SNAP_Q16 = 16384 };
    const GameMotion *motion = context;
    NavCollisionHit hit;
    if (!motion || !position || !vz_q16 || !grounded || !land_speed_q16) return false;
    *land_speed_q16 = 0;
    if (motion->ladders.count) {
        GameLadderContact contact;
        if (game_ladder_contact(&motion->ladders, position, ladder_feet(motion, position), motion->radius, &contact) &&
            ladder_reachable(motion, position, &contact)) {
            *vz_q16 = 0;
            *grounded = 1;
            return true;
        }
    }
    if (jump && *grounded) {
        *vz_q16 = JUMP_VEL_Q16;
        *grounded = 0;
    }
    if (*vz_q16 > 0) {
        int32_t target[3] = {position[0], position[1], position[2] + *vz_q16};
        if (!sweep_crouch(motion, position, target, crouched, &hit)) return false;
        if (!hit.blocked) {
            position[2] = target[2];
        } else {
            if (!hit.initial_overlap) {
                int32_t rise = (int32_t)(((uint64_t)(uint32_t)*vz_q16 * hit.fraction_q16) >> 16);
                if (rise > 16) position[2] += rise - 16;
            }
            *vz_q16 = 0;
        }
        *vz_q16 -= GRAVITY_Q16;
        *grounded = 0;
        return true;
    }
    int32_t dz = *vz_q16 < 0 ? *vz_q16 : (*grounded ? -FLOOR_SNAP_Q16 : -FLOOR_PROBE_Q16);
    int64_t end_z = (int64_t)position[2] + dz;
    if (end_z < INT32_MIN) return false;
    int32_t target[3] = {position[0], position[1], (int32_t)end_z};
    if (!sweep_crouch(motion, position, target, crouched, &hit)) return false;
    if (hit.blocked) {
        if (!hit.initial_overlap) {
            uint32_t span = (uint32_t)(-dz);
            int32_t drop = (int32_t)(((uint64_t)span * hit.fraction_q16) >> 16);
            if (drop > 256) position[2] -= drop - 256;
            if (!*grounded && *vz_q16 < 0) *land_speed_q16 = -(*vz_q16);
        } else {
            int32_t nudge[3] = {position[0], position[1], position[2] + 512};
            NavCollisionHit unstick;
            if (sweep_crouch(motion, nudge, nudge, crouched, &unstick) && !unstick.blocked)
                position[2] = nudge[2];
        }
        *vz_q16 = 0;
        *grounded = 1;
    } else {
        if (*vz_q16 < 0) position[2] = target[2];
        *grounded = 0;
        *vz_q16 -= GRAVITY_Q16;
        if (*vz_q16 < TERMINAL_VEL_Q16) *vz_q16 = TERMINAL_VEL_Q16;
    }
    return true;
}

bool game_motion_blocked(void *context, const int32_t start[3], const int32_t end[3])
{
    const GameMotion *motion = context;
    return !motion || !nav_collision_los_clear(motion->tree, start, end);
}

static bool projectile_contact(const NavCollision *tree, const int32_t start[3], const int32_t end[3],
                               int32_t hit[3], NavCollisionHit *contact)
{
    if (nav_collision_sweep(tree, start, end, 0, 0, contact) != NAV_COLLISION_OK) return true;
    if (!contact->blocked) return false;
    /* The interval begins at the conservative hull. Stop a fraction short so
       that splash visibility starts outside the blocked interval. */
    uint32_t fraction = contact->fraction_q16 ? contact->fraction_q16 - 1u : 0;
    for (unsigned i = 0; i < 3; ++i)
        hit[i] = start[i] + (int32_t)(((int64_t)(end[i] - start[i]) * fraction) >> 16);
    return true;
}

bool game_motion_projectile_contact(void *context, const int32_t start[3], const int32_t end[3], int32_t hit[3])
{
    const GameMotion *motion = context;
    NavCollisionHit contact;
    return projectile_contact(motion->tree, start, end, hit, &contact);
}

bool game_motion_grenade_contact(void *context, const int32_t start[3], const int32_t end[3],
                                 MatchGrenadeContact *hit)
{
    const GameMotion *motion = context;
    NavCollisionHit contact = {0};
    if (!projectile_contact(motion->tree, start, end, hit->position, &contact)) return false;
    hit->material = nav_collision_material(motion->tree, &contact, hit->normal_q30);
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
