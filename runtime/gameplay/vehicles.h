#ifndef GAMEPLAY_VEHICLES_H
#define GAMEPLAY_VEHICLES_H

#include "match.h"

enum { GAME_VEHICLE_TYPES = 8, GAME_VEHICLE_WARTHOG = 0, GAME_VEHICLE_GHOST = 1,
       GAME_VEHICLE_SCORPION = 2, GAME_VEHICLE_BANSHEE = 3, GAME_VEHICLE_ROCKET_HOG = 4,
       GAME_VEHICLE_STATIONARY_TURRET = 5, GAME_VEHICLE_PC_WARTHOG = 6,
       GAME_VEHICLE_SEATS = 6, GAME_VEHICLE_MAX = 64 };
enum { GAME_VEHICLE_SEAT_GUNNER = 8, GAME_VEHICLE_SEAT_PERSONAL_WEAPONS = 32 };

typedef struct {
    int32_t camera[3];
    uint32_t yaw_per_tick;
    uint16_t flags;
} GameVehicleSeat;

typedef struct {
    int32_t reach_q16, step_q16, blast_q16, gravity_q16;
    int32_t muzzles[2][3];
    uint16_t damage_q8, interval, capacity, reserve, rounds, reload_ticks, refill;
    uint8_t automatic, muzzle_count;
} GameVehicleSecondary;

typedef struct {
    uint32_t source_type;
    int32_t radius_q16, forward_q16, reverse_q16, accel_q16, decel_q16;
    uint16_t seat_count, gun_damage_q8, gun_interval;
    uint16_t gun_capacity, gun_reserve, gun_rounds, gun_reload_ticks, gun_refill;
    uint8_t gun_auto;
    int32_t gun_reach_q16, gun_step_q16, gun_blast_q16;
    GameVehicleSeat seats[GAME_VEHICLE_SEATS];
    int32_t muzzle_pivot[3], muzzles[4][3];
    uint8_t muzzle_count, muzzle_articulated;
    GameVehicleSecondary secondary;
} GameVehicleRule;

typedef struct {
    int32_t position[3], speed_q16, strafe_q16;
    uint32_t yaw, pitch, roll, turret_yaw, ready_tick, reload_at;
    uint32_t secondary_ready_tick, secondary_reload_at;
    uint16_t source_index, gun_loaded, gun_reserve;
    uint16_t secondary_loaded, secondary_reserve;
    uint8_t kind, available, occupants[GAME_VEHICLE_SEATS], turret_heading, next_muzzle;
    uint8_t next_secondary_muzzle, recoil_ticks;
} GameVehicle;

typedef struct {
    const GameVehicleRule *rules;
    GameVehicle vehicles[GAME_VEHICLE_MAX];
    uint16_t count;
} GameVehicles;

bool game_vehicle_rules_open(const uint8_t *packet, size_t bytes, GameVehicleRule out[GAME_VEHICLE_TYPES]);
bool game_vehicles_open(const uint8_t *packet, size_t bytes,
                        const GameVehicleRule rules[GAME_VEHICLE_TYPES],
                        bool include_allowed, GameVehicles *out);
bool game_vehicles_open_mode(const uint8_t *packet, size_t bytes,
                             const GameVehicleRule rules[GAME_VEHICLE_TYPES],
                             MatchMode mode, bool include_allowed, GameVehicles *out);
uint8_t game_vehicle_tick(void *context, MatchState *match, unsigned actor, const MatchCommand *command);
bool game_vehicle_has_secondary(const GameVehicles *garage, const MatchActor *actor);
/* Return dedicated mounted weapon ID (0..7 primary, 8..9 secondary) or MATCH_NONE if unarmed. */
uint8_t game_vehicle_weapon_id(const GameVehicles *garage, const MatchActor *actor, bool secondary);
/* Return true when actor's seat uses an exterior 3P chase camera clear of the vehicle hull. */
bool game_vehicle_camera_is_third_person(const GameVehicles *garage, const MatchActor *actor);
/* Compute exterior 3P render chase camera while keeping actor->flight.current inside the seat.
   Returns true if actor is in a 3P seat; sets *show_own_vehicle when clear of the hull. */
bool game_vehicle_view_camera(const GameVehicles *garage, const MatchState *match,
                              unsigned actor_id, ViewCamera *out, bool *show_own_vehicle);
/* Return index of first active vehicle intersected by segment a->b (expanded by expand_q16), or -1. */
int game_vehicles_segment_hit(const GameVehicles *garage, const int32_t a[3], const int32_t b[3],
                              int32_t expand_q16, int32_t hit_pos[3]);
/* Copy active vehicle world position into out_pos; return false if invalid or unavailable. */
bool game_vehicles_position(const GameVehicles *garage, unsigned index, int32_t out_pos[3]);

#endif
