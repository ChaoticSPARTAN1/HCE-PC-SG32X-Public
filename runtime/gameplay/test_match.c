#include "match.h"
#include "sprites.h"
#include "vehicles.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct { bool obstructed; unsigned moves; } Fixture;

static bool move(void *context, ViewerFlightState *flight, const ViewerFlightCommand *command)
{
    Fixture *fixture = context;
    const ViewerFlightRates rates = {147456, 536870912, 805306368};
    ViewCamera camera;
    ++fixture->moves;
    return viewer_flight_step(flight, command, &rates, 2185, &camera) == VIEWER_FLIGHT_OK;
}

static bool blocked(void *context, const int32_t from[3], const int32_t to[3])
{
    const Fixture *fixture = context;
    (void)from;
    (void)to;
    return fixture->obstructed;
}

static bool teleport_clear(void *context, void *vehicles, const int32_t eye[3])
{
    (void)vehicles;
    return !blocked(context, eye, eye);
}

typedef struct {
    Fixture motion;
    unsigned route_checks;
} BotRoute;

static bool route_blocked(void *context, const int32_t from[3], const int32_t to[3])
{
    (void)context;
    enum { WALL_END = 65536 };
    /* A wall at x=0 leaves a passage around its north end. */
    if ((from[0] < 0) == (to[0] < 0)) return false;
    int64_t dx = (int64_t)to[0] - from[0];
    int64_t at_wall = from[1] - (int64_t)from[0] * (to[1] - from[1]) / dx;
    return at_wall <= WALL_END;
}

static bool route_clear(void *context, const int32_t from[3], const int32_t to[3])
{
    BotRoute *route = context;
    ++route->route_checks;
    return !route_blocked(context, from, to);
}

static bool route_move(void *context, ViewerFlightState *flight, const ViewerFlightCommand *command)
{
    BotRoute *route = context;
    ViewerFlightState next = *flight;
    if (!move(&route->motion, &next, command)) return false;
    if (route_blocked(context, flight->current.position, next.current.position)) {
        next.current.position[0] = flight->current.position[0];
        next.current.position[1] = flight->current.position[1];
    }
    *flight = next;
    return true;
}

static void check_bot_route(const MatchRules *rules, MatchConfig config, MatchWorld world)
{
    const int32_t unit = INT32_C(1073741824);
    const ViewCamera spawns[] = {
        {{-65536, 0, 65536}, {0, unit, 0, 0, 0, unit, unit, 0, 0}},
        {{ 65536, 0, 65536}, {0, unit, 0, 0, 0, unit, unit, 0, 0}},
        {{-65536, 2 * 65536, 65536}, {0, unit, 0, 0, 0, unit, unit, 0, 0}},
        {{ 65536, 2 * 65536, 65536}, {0, unit, 0, 0, 0, unit, unit, 0, 0}},
    };
    BotRoute route = {0};
    MatchState state;
    MatchCommand idle[MATCH_ACTORS] = {0};
    world.spawns = spawns;
    world.spawn_count = sizeof(spawns) / sizeof(*spawns);
    world.move = route_move;
    world.blocked = route_blocked;
    world.route_clear = route_clear;
    world.context = &route;
    config.roles[0] = MATCH_HUMAN;
    config.roles[1] = MATCH_BOT;
    assert(match_start(&state, rules, &world, &config));
    MatchActor *bot = &state.actors[1];
    assert(viewer_flight_initialize(&spawns[0], &bot->flight) == VIEWER_FLIGHT_OK);
    assert(viewer_flight_initialize(&spawns[1], &state.actors[0].flight) == VIEWER_FLIGHT_OK);
    bot->bot_previous_waypoint = 0;
    bool detoured = false, crossed = false;
    for (unsigned i = 0; i < 600 && !crossed; ++i) {
        match_step(&state, idle);
        detoured |= bot->bot_waypoint < world.spawn_count;
        crossed |= bot->flight.current.position[0] >= 0;
    }
    assert(detoured && crossed && route.route_checks > 0 && route.route_checks < 30);
    for (unsigned i = 0; i < 120 && !bot->inventory[0].fired; ++i) match_step(&state, idle);
    assert(bot->inventory[0].fired && bot->body_action == MATCH_BODY_PISTOL_FIRE);
    assert(bot->body_action_started == bot->inventory[0].shot_started && bot->tracker_motion);
    bot->inventory[0].loaded = 0;
    for (unsigned i = 0; i < 12 && !bot->inventory[0].reload; ++i) match_step(&state, idle);
    assert(bot->inventory[0].reload && bot->body_action == MATCH_BODY_PISTOL_RELOAD);
    assert(bot->body_action_started == state.tick);
}

static void check_teleporters(const MatchRules *rules, MatchConfig config, MatchWorld world)
{
    static const uint8_t packet[] = {
        'T','L','P','1', 0,0,0,1, 0,0,0,88, 0,0,0,2,
        0,0,0,0, 0,0,0,0, 0,1,0,0, 0,2,0,0, 0,0,0,0, 0,1,0,0, 0,0,0,0, 64,0,0,0, 0,0,0,0,
        0,2,0,0, 0,0,0,0, 0,1,0,0, 0,0,0,0, 0,0,0,0, 0,1,0,0, 64,0,0,0, 0,0,0,0, 0,1,0,0
    };
    MatchState state;
    MatchTeleporters portals;
    MatchCommand idle[MATCH_ACTORS] = {0};
    assert(!match_teleporters_open(packet, sizeof(packet) - 1, &portals));
    assert(match_teleporters_open(packet, sizeof(packet), &portals));
    world.teleporters = &portals;
    world.teleport_clear = teleport_clear;
    config.roles[0] = config.roles[1] = MATCH_HUMAN;
    assert(match_start(&state, rules, &world, &config));
    MatchActor *sender = &state.actors[0], *receiver = &state.actors[1];
    assert(viewer_flight_initialize(&world.spawns[0], &sender->flight) == VIEWER_FLIGHT_OK);
    assert(viewer_flight_initialize(&world.spawns[1], &receiver->flight) == VIEWER_FLIGHT_OK);
    match_step(&state, idle);
    assert(sender->teleport_blocked && receiver->teleport_blocked && !sender->flight.current.position[0]);
    assert(viewer_flight_initialize(&world.spawns[2], &receiver->flight) == VIEWER_FLIGHT_OK);
    Fixture *fixture = world.context;
    fixture->obstructed = true;
    match_step(&state, idle);
    assert(sender->teleport_blocked && !sender->flight.current.position[0]);
    fixture->obstructed = false;
    match_step(&state, idle);
    assert(!sender->teleport_blocked && sender->flight.current.position[0] == 2 * 65536);
    assert(sender->flight.current.basis[6] == 0 && sender->flight.current.basis[7] == (1 << 30));
    assert(state.events[(state.event_head + MATCH_EVENTS - 1) % MATCH_EVENTS].kind == MATCH_EVENT_TELEPORT);
    for (unsigned i = 0; i < 2 * MATCH_HZ; ++i) match_step(&state, idle);
    assert(sender->flight.current.position[0] == 2 * 65536);
    assert(viewer_flight_initialize(&world.spawns[2], &sender->flight) == VIEWER_FLIGHT_OK);
    match_step(&state, idle);
    assert(viewer_flight_initialize(&world.spawns[1], &sender->flight) == VIEWER_FLIGHT_OK);
    match_step(&state, idle);
    assert(!sender->flight.current.position[0] && sender->teleport_delay > 1);
}

static void check_authored_teleporters(const MatchRules *rules, MatchConfig config, MatchWorld world)
{
    static const int32_t unit = INT32_C(1) << 30;
    uint8_t packet[] = {
        'T','L','P','2', 0,0,0,2, 0,0,0,88, 0,0,0,2,
        0,0,0,0, 0,0,0,0, 0,0,0,0, 0,2,0,0, 0,0,0,0, 0,0,0,0, 64,0,0,0, 0,0,0,0, 0,1,0,0,
        0,2,0,0, 0,0,0,0, 0,0,0,0, 0,0,0,0, 0,0,0,0, 0,0,0,0, 192,0,0,0, 0,0,0,0, 0,0,0,0
    };
    int32_t eye = rules->eye_to_center_q16 + rules->hit_half_height_q16;
    for (unsigned row = 0; row < 2; ++row) {
        uint8_t *p = packet + 16 + row * 36 + 20;
        p[0] = (uint8_t)((uint32_t)eye >> 24);
        p[1] = (uint8_t)((uint32_t)eye >> 16);
        p[2] = (uint8_t)((uint32_t)eye >> 8);
        p[3] = (uint8_t)eye;
    }
    MatchState state;
    MatchTeleporters portals;
    MatchCommand idle[MATCH_ACTORS] = {0};
    packet[16 + 36 + 33] = 1;
    assert(!match_teleporters_open(packet, sizeof(packet), &portals));
    packet[16 + 36 + 33] = 0;
    assert(match_teleporters_open(packet, sizeof(packet), &portals) && portals.authored);
    world.teleporters = &portals;
    world.teleport_clear = teleport_clear;
    config.roles[0] = config.roles[1] = MATCH_HUMAN;
    assert(match_start(&state, rules, &world, &config));
    MatchActor *sender = &state.actors[0], *receiver = &state.actors[1];
    ViewCamera start = {{0, 0, eye}, {unit, 0, 0, 0, 0, unit, 0, unit, 0}};
    ViewCamera at_exit = {{2 * 65536, 0, eye}, {unit, 0, 0, 0, 0, unit, 0, unit, 0}};
    start.position[1] = 29000;
    start.position[2] = eye + 29000;
    assert(viewer_flight_initialize(&start, &sender->flight) == VIEWER_FLIGHT_OK);
    assert(viewer_flight_initialize(&at_exit, &receiver->flight) == VIEWER_FLIGHT_OK);
    match_step(&state, idle);
    assert(!sender->teleport_blocked && !sender->flight.current.position[0]);

    start.position[1] = 0;
    start.position[2] = eye;
    assert(viewer_flight_initialize(&start, &sender->flight) == VIEWER_FLIGHT_OK);
    assert(viewer_flight_initialize(&at_exit, &receiver->flight) == VIEWER_FLIGHT_OK);
    for (unsigned i = 0; i < 3 * MATCH_HZ - 1; ++i) match_step(&state, idle);
    assert(sender->teleport_blocked && receiver->alive && receiver->telefrag_ticks == 3 * MATCH_HZ - 1);
    assert(receiver->teleport_blocked && sender->alive && sender->telefrag_ticks == 3 * MATCH_HZ - 1);
    sender->flight.current.position[1] = 2 * 65536;
    match_step(&state, idle);
    assert(receiver->telefrag_ticks == 3 * MATCH_HZ - 2 && receiver->alive);

    /* Reset to a one-way block by holding the receiver's reciprocal latch. */
    assert(viewer_flight_initialize(&at_exit, &receiver->flight) == VIEWER_FLIGHT_OK);
    receiver->teleport_delay = 2;
    assert(viewer_flight_initialize(&start, &sender->flight) == VIEWER_FLIGHT_OK);
    match_step(&state, idle);
    assert(receiver->alive && sender->teleport_blocked);
    match_step(&state, idle);
    assert(!receiver->alive && receiver->telefragged && sender->alive && !sender->telefragged &&
           receiver->score == 0 && sender->score == 0);
    match_step(&state, idle);
    assert(!sender->teleport_blocked && sender->flight.current.position[0] == 2 * 65536);
    assert(sender->flight.current.basis[6] == -unit && sender->flight.current.basis[7] == 0);
    assert(sender->teleport_delay == 2);
    for (unsigned i = 0; i < 2 * MATCH_HZ; ++i) match_step(&state, idle);
    assert(sender->flight.current.position[0] == 2 * 65536 && sender->teleport_delay == 2);
    sender->flight.current.position[1] = 2 * 65536;
    match_step(&state, idle);
    assert(sender->teleport_delay == 0);
    sender->flight.current.position[1] = 0;
    match_step(&state, idle);
    assert(!sender->flight.current.position[0] && sender->teleport_delay == 1);
    assert(sender->flight.current.basis[6] == 0 && sender->flight.current.basis[7] == unit);
    assert(receiver->telefragged && receiver->respawn_ticks > 1);
    receiver->respawn_ticks = 1;
    match_step(&state, idle);
    assert(receiver->alive && !receiver->telefragged && !receiver->telefrag_ticks);
}

static uint8_t *read_packet(const char *path, size_t *bytes)
{
    FILE *file = fopen(path, "rb");
    uint8_t *data;
    long size;
    assert(file && !fseek(file, 0, SEEK_END));
    size = ftell(file);
    assert(size > 0 && size < 2 * 1024 * 1024 && !fseek(file, 0, SEEK_SET));
    data = malloc((size_t)size);
    assert(data && fread(data, 1, (size_t)size, file) == (size_t)size);
    assert(!fclose(file));
    *bytes = (size_t)size;
    return data;
}

static void check_sprites(const GameSpriteBank *bank)
{
    GameSprite sprite;
    uint8_t color[16] = {0};
    uint16_t depth[16];
    uint8_t remap[GAME_SPRITE_PALETTE_MAX];
    uint16_t palette[2] = {0, 0x7fff};
    unsigned i, j;
    assert(bank->count >= 222);
    assert(game_sprite_remap(bank, palette, 2, remap));
    for (i = 0; i < 10; ++i) assert(game_sprite_find(bank, GAME_SPRITE_WEAPON, i, 0, &sprite));
    for (i = 0; i < 8; ++i) {
        assert(game_sprite_find(bank, GAME_SPRITE_PLAYER, 0, i, &sprite));
        for (j = 0; j < 24; ++j) assert(game_sprite_find(bank, GAME_SPRITE_VEHICLE, i, j, &sprite));
    }
    for (i = 0; i < 12; ++i) assert(game_sprite_find(bank, GAME_SPRITE_PICKUP, i, 0, &sprite));
    if (bank->count >= 223) assert(game_sprite_find(bank, GAME_SPRITE_PICKUP, MATCH_PICKUP_OVERSHIELD, 0, &sprite));
    for (i = 0; i < 16; ++i) depth[i] = 500;
    {
        uint8_t pixels[4] = {1, 0, 1, 1};
        GameSprite tiny = {pixels, 2, 2, 0};
        game_sprite_blit(&tiny, remap, color, depth, 4, 4, -1, 0, 4, 4, 501);
        for (i = 0; i < 16; ++i) assert(color[i] == 0 && depth[i] == 500);
        game_sprite_blit(&tiny, remap, color, depth, 4, 4, -1, 0, 4, 4, 499);
        assert(color[0] == 1 && color[1] == 0 && color[8] == 1 && depth[8] == 499);
    }
}

static void check_vehicle(MatchRules *rules, MatchConfig config, MatchWorld world,
                          GameVehicles *garage)
{
    MatchState state;
    MatchCommand commands[MATCH_ACTORS] = {0};
    ViewCamera start = {{0, 0, 0}, {0, 1073741824, 0, 0, 0, 1073741824, 1073741824, 0, 0}};
    GameVehicle *vehicle = &garage->vehicles[0];
    const GameVehicleRule *ghost = &garage->rules[1];
    unsigned axis, slot;
    assert(garage->count == 8 && ghost->gun_damage_q8 && ghost->gun_capacity == 50);
    vehicle->kind = 1;
    vehicle->available = 1;
    vehicle->yaw = 0;
    vehicle->gun_loaded = ghost->gun_capacity;
    vehicle->gun_reserve = ghost->gun_reserve;
    garage->count = 1;
    for (axis = 0; axis < 3; ++axis) {
        vehicle->position[axis] = 0;
        start.position[axis] = ghost->seats[0].camera[axis];
    }
    world.spawns = &start;
    world.spawn_count = 1;
    world.vehicle_step = game_vehicle_tick;
    world.vehicle_context = garage;
    for (slot = 0; slot < MATCH_ACTORS; ++slot) config.roles[slot] = slot == 0 ? MATCH_HUMAN : MATCH_INACTIVE;
    assert(match_start(&state, rules, &world, &config));
    commands[0].pressed = MATCH_VEHICLE;
    match_step(&state, commands);
    assert(state.actors[0].vehicle == 0 && vehicle->occupants[0] == 0);
    commands[0].move.forward = 1;
    commands[0].pressed = MATCH_FIRE;
    match_step(&state, commands);
    assert(vehicle->position[0] > 0 && vehicle->gun_loaded == 49);
    assert(state.events[(state.event_head + MATCH_EVENTS - 1) % MATCH_EVENTS].kind == MATCH_EVENT_MOUNT_FIRE);
    commands[0].pressed = MATCH_VEHICLE;
    match_step(&state, commands);
    assert(state.actors[0].vehicle == MATCH_NONE && vehicle->occupants[0] == MATCH_NONE);
}

static void check_mounted_secondaries(const GameVehicles *original, const MatchRules *rules)
{
    const GameVehicleRule *scorpion = &original->rules[GAME_VEHICLE_SCORPION];
    const GameVehicleRule *banshee = &original->rules[GAME_VEHICLE_BANSHEE];
    if (!scorpion->secondary.muzzle_count) return;
    assert(scorpion->gun_interval == 4 * MATCH_HZ && scorpion->secondary.interval == 2);
    assert(scorpion->secondary.muzzle_count == 1 && !scorpion->secondary.rounds);
    assert(banshee->secondary.muzzle_count == 2 && banshee->secondary.interval == 4 * MATCH_HZ);
    assert(banshee->secondary.capacity == 1 && banshee->secondary.gravity_q16 > 0);
    const ViewCamera forward = {{0, 0, 0}, {0, -1073741824, 0, 0, 0, 1073741824, 1073741824, 0, 0}};
    Fixture fixture = {0};
    MatchState state = {.rules = rules, .phase = MATCH_RUNNING, .tick = 1,
                        .world = {.context = &fixture, .blocked = blocked}};
    GameVehicles garage = {.rules = original->rules, .count = 1};
    GameVehicle *vehicle = &garage.vehicles[0];
    MatchActor *actor = &state.actors[0];
    actor->alive = 1;
    actor->vehicle = actor->seat = 0;
    assert(viewer_flight_initialize(&forward, &actor->flight) == VIEWER_FLIGHT_OK);
    vehicle->kind = GAME_VEHICLE_SCORPION;
    vehicle->occupants[0] = 0;
    vehicle->gun_loaded = scorpion->gun_capacity;
    MatchCommand both = {.held = MATCH_FIRE | MATCH_SECONDARY, .pressed = MATCH_FIRE | MATCH_SECONDARY};
    assert(game_vehicle_has_secondary(&garage, actor));
    game_vehicle_tick(&garage, &state, 0, &both);
    assert(vehicle->gun_loaded == scorpion->gun_capacity && state.event_count == 1 &&
           state.events[0].weapon == MATCH_MOUNTED_SCORPION_ID);
    assert(state.mounted_fx[0].layer == MATCH_MOUNTED_SCORPION_SECONDARY + 1);
    assert(state.mounted_fx[0].position[0] == scorpion->muzzle_pivot[0] + scorpion->secondary.muzzles[0][0]);
    assert(!state.projectiles[0].active);
    both.pressed = 0;
    ++state.tick;
    game_vehicle_tick(&garage, &state, 0, &both);
    assert(state.event_count == 1);
    ++state.tick;
    game_vehicle_tick(&garage, &state, 0, &both);
    assert(state.event_count == 2 && state.events[1].weapon == MATCH_MOUNTED_SCORPION_ID);

    vehicle->kind = GAME_VEHICLE_BANSHEE;
    vehicle->secondary_loaded = banshee->secondary.capacity;
    vehicle->secondary_reserve = banshee->secondary.reserve;
    vehicle->secondary_ready_tick = 0;
    const MatchCommand radial = {.pressed = MATCH_GRENADE};
    game_vehicle_tick(&garage, &state, 0, &radial);
    assert(state.event_count == 3 && state.events[2].weapon == MATCH_MOUNTED_BANSHEE_ID);
    assert(state.projectiles[0].active && state.projectiles[0].weapon == MATCH_MOUNTED_PROJECTILE_BASE + MATCH_MOUNTED_BANSHEE_ID &&
           state.projectiles[0].gravity_q16 == banshee->secondary.gravity_q16 && !vehicle->secondary_loaded);
    state.tick += banshee->secondary.interval - 1;
    game_vehicle_tick(&garage, &state, 0, &radial);
    assert(state.event_count == 3);
    ++state.tick;
    game_vehicle_tick(&garage, &state, 0, &radial);
    assert(state.event_count == 4 && state.events[3].weapon == MATCH_MOUNTED_BANSHEE_ID);
}

static void check_overshield(const MatchRules *rules, MatchConfig config, MatchWorld world)
{
    MatchState state;
    MatchCommand commands[MATCH_ACTORS] = {0};
    MatchPickup item = {.weapon = MATCH_PICKUP_OVERSHIELD, .duration_seconds = 1};
    config.roles[0] = MATCH_HUMAN;
    for (unsigned i = 1; i < MATCH_ACTORS; ++i) config.roles[i] = MATCH_INACTIVE;
    world.spawn_count = 1;
    for (unsigned axis = 0; axis < 3; ++axis) item.position[axis] = world.spawns[0].position[axis];
    item.position[2] -= rules->eye_to_center_q16;
    world.pickups = &item;
    world.pickup_count = 1;
    assert(match_start(&state, rules, &world, &config));
    match_step(&state, commands);
    assert(state.actors[0].overshield_q8 == 2u * rules->shield_q8);
    assert(state.pickup_ready_at[0] == UINT32_MAX);
    for (unsigned i = 0; i < MATCH_HZ - 1; ++i) match_step(&state, commands);
    assert(state.actors[0].overshield_q8 && state.actors[0].shield_q8 == rules->shield_q8);
    match_step(&state, commands);
    assert(!state.actors[0].overshield_q8 && state.actors[0].shield_q8 == rules->shield_q8);
}

static void compare_sprite_banks(const char *original, const char *compact)
{
    size_t original_size, compact_size;
    uint8_t *a = read_packet(original, &original_size), *b = read_packet(compact, &compact_size);
    GameSpriteBank first, second;
    unsigned kind, id, angle, i, count = 0;
    uint8_t color_a[96 * 96], color_b[96 * 96], remap[GAME_SPRITE_PALETTE_MAX];
    uint16_t depth_a[96 * 96], depth_b[96 * 96];
    assert(compact_size < original_size);
    assert(game_sprites_open(a, original_size, &first));
    assert(game_sprites_open(b, compact_size, &second));
    assert(first.count == second.count && first.colors == second.colors);
    assert(!memcmp(a + 24, b + 24, first.colors * 2));
    for (i = 0; i < GAME_SPRITE_PALETTE_MAX; ++i) remap[i] = (uint8_t)i;
    for (kind = 0; kind < 4; ++kind) for (id = 0; id < 12; ++id) for (angle = 0; angle < 112; ++angle) {
        GameSprite raw, spans;
        bool found = game_sprite_find(&first, kind, id, angle, &raw);
        assert(found == game_sprite_find(&second, kind, id, angle, &spans));
        if (!found) continue;
        assert(raw.width == spans.width && raw.height == spans.height);
        ++count;
        for (i = 0; i < 96 * 96; ++i) {
            depth_a[i] = depth_b[i] = (uint16_t)(500 + (i % 2) * 100);
            color_a[i] = color_b[i] = 0;
        }
        game_sprite_blit(&raw, remap, color_a, depth_a, 96, 96, 0, 0, raw.width, raw.height, 400);
        game_sprite_blit(&spans, remap, color_b, depth_b, 96, 96, 0, 0, raw.width, raw.height, 400);
        assert(!memcmp(color_a, color_b, sizeof(color_a)) && !memcmp(depth_a, depth_b, sizeof(depth_a)));
        game_sprite_blit(&raw, remap, color_a, depth_a, 96, 96, -7, 37, 75, 82, 550);
        game_sprite_blit(&spans, remap, color_b, depth_b, 96, 96, -7, 37, 75, 82, 550);
        assert(!memcmp(color_a, color_b, sizeof(color_a)) && !memcmp(depth_a, depth_b, sizeof(depth_a)));
    }
    assert(count == first.count);
    free(a);
    free(b);
}

static void check_ctf(const MatchRules *rules, MatchConfig config, MatchWorld world)
{
    static const uint8_t teams[4] = {0, 1, 0, 1};
    MatchCtfMap map = {{{0, 0, 0}, {8 * 65536, 0, 0}}};
    MatchState state;
    MatchCommand commands[MATCH_ACTORS] = {0};
    Fixture *fixture = world.context;
    int32_t eye = rules->eye_to_center_q16 + rules->hit_half_height_q16;
    world.ctf = &map;
    world.spawn_teams = teams;
    config.roles[0] = config.roles[1] = MATCH_HUMAN;
    config.roles[2] = config.roles[3] = MATCH_INACTIVE;
    config.teams[0] = 0;
    config.teams[1] = 1;
    config.mode = MATCH_CTF;
    config.score_limit = 1;
    assert(match_start(&state, rules, &world, &config));
    assert(state.actors[0].flight.current.position[0] == 0);
    assert(state.actors[1].flight.current.position[0] == 2 * 65536);
    for (unsigned i = 0; i < 2; ++i) {
        ViewCamera camera = world.spawns[0];
        camera.position[0] = i ? 4 * 65536 : map.home[1][0];
        camera.position[2] = eye;
        assert(viewer_flight_initialize(&camera, &state.actors[i].flight) == VIEWER_FLIGHT_OK);
    }
    fixture->obstructed = true;
    match_step(&state, commands);
    assert(state.flags[1].carrier == MATCH_NONE);
    fixture->obstructed = false;
    match_step(&state, commands);
    assert(state.flags[1].carrier == 0);
    state.actors[1].flight.current.position[0] = 0;
    match_step(&state, commands);
    assert(state.flags[0].carrier == 1);
    state.actors[0].flight.current.position[0] = 0;
    state.actors[1].flight.current.position[0] = 2 * 65536;
    match_step(&state, commands);
    assert(!state.captures[0] && state.flags[1].carrier == 0);
    ViewCamera shot = state.actors[0].flight.current;
    shot.position[2] -= rules->eye_to_center_q16;
    assert(match_mounted_fire(&state, 0, 0, &shot, UINT16_MAX, 4 * 65536, 0, 0));
    assert(!state.actors[1].alive);
    match_step(&state, commands);
    assert(state.flags[0].dropped && state.flags[0].carrier == MATCH_NONE);
    state.actors[0].flight.current.position[0] = 2 * 65536;
    match_step(&state, commands);
    assert(!state.flags[0].dropped && !state.captures[0]);
    state.actors[0].flight.current.position[0] = 0;
    match_step(&state, commands);
    assert(state.captures[0] == 1 && state.captures[1] == 0);
    assert(state.flags[1].carrier == MATCH_NONE && state.flags[1].position[0] == map.home[1][0]);
    assert(state.phase == MATCH_RESULTS && state.winner == 0);
    unsigned taken = 0, returned = 0, captured = 0;
    for (unsigned i = 0; i < state.event_count; ++i) {
        taken += state.events[i].kind == MATCH_EVENT_FLAG_TAKEN;
        returned += state.events[i].kind == MATCH_EVENT_FLAG_RETURNED;
        captured += state.events[i].kind == MATCH_EVENT_FLAG_CAPTURED;
    }
    assert(taken == 2 && returned == 1 && captured == 1);
}

static void check_pickup_modes(const MatchRules *rules, MatchConfig config, MatchWorld world)
{
    uint8_t packet[] = {'G','P','K','2', 0,0,0,2, 0,0,0,50, 0,0,0,2,
                        0,0,0,0, 0,0,0,0, 0,1,0,0, 0,30,MATCH_PICKUP_FRAG,0,
                        0,0,0,0, 0,0,0,0, 0,1,0,0, 0,30,MATCH_PICKUP_PLASMA,0,
                        1,2};
    MatchPickup pickups[2];
    MatchState state;
    MatchCommand command[MATCH_ACTORS] = {{.pressed = MATCH_PICKUP}};
    uint16_t count;
    assert(!match_pickups_open(packet, sizeof(packet) - 1, pickups, 2, &count));
    packet[49] = 32;
    assert(!match_pickups_open(packet, sizeof(packet), pickups, 2, &count));
    packet[49] = 2;
    assert(match_pickups_open(packet, sizeof(packet), pickups, 2, &count) && count == 2);
    world.pickups = pickups;
    world.pickup_count = count;
    world.pickup_modes = match_pickup_modes(packet);
    pickups[0].position[2] -= rules->eye_to_center_q16;
    pickups[1].position[2] -= rules->eye_to_center_q16;
    config.roles[0] = MATCH_HUMAN;
    config.grenades[0] = config.grenades[1] = 0;
    assert(match_start(&state, rules, &world, &config));
    assert(viewer_flight_initialize(&world.spawns[0], &state.actors[0].flight) == VIEWER_FLIGHT_OK);
    assert(match_pickup_available(&state, 0) && !match_pickup_available(&state, 1));
    match_step(&state, command);
    assert(state.actors[0].grenades[0] == 1 && state.actors[0].grenades[1] == 0);
    assert(!match_pickup_available(&state, 0));

    const uint8_t teams[] = {0, 1, 0, 1};
    const MatchCtfMap ctf = {{{-10 * 65536, 0, 0}, {10 * 65536, 0, 0}}};
    world.spawn_teams = teams;
    world.ctf = &ctf;
    config.mode = MATCH_CTF;
    config.roles[1] = MATCH_HUMAN;
    config.teams[1] = 1;
    assert(match_start(&state, rules, &world, &config));
    assert(viewer_flight_initialize(&world.spawns[0], &state.actors[0].flight) == VIEWER_FLIGHT_OK);
    assert(!match_pickup_available(&state, 0) && match_pickup_available(&state, 1));
    match_step(&state, command);
    assert(state.actors[0].grenades[0] == 0 && state.actors[0].grenades[1] == 1);
    assert(!match_pickup_available(&state, 1));
}

static bool vertical_move(void *context, ViewerFlightState *flight, const ViewerFlightCommand *command)
{
    (void)context;
    flight->current.position[2] += command->forward == 1 ? 29 : command->forward == -1 ? -31 : 0;
    return true;
}

static void check_tracker_and_actions(const MatchRules *rules, MatchConfig config, MatchWorld world)
{
    MatchState state;
    MatchCommand commands[MATCH_ACTORS] = {0};
    config.roles[0] = MATCH_HUMAN;
    config.roles[1] = MATCH_HUMAN;
    world.move = vertical_move;
    assert(match_start(&state, rules, &world, &config));
    MatchActor *p = &state.actors[0];
    commands[0].move.forward = 1;
    match_step(&state, commands);
    assert(!p->tracker_motion);
    commands[0].move.forward = -1;
    match_step(&state, commands);
    assert(p->tracker_motion == 6);
    commands[0].move.forward = 0;
    for (unsigned i = 0; i < 6; ++i) match_step(&state, commands);
    assert(!p->tracker_motion);
    commands[0].pressed = MATCH_FIRE;
    match_step(&state, commands);
    assert(p->tracker_motion == 6 && p->body_action == MATCH_BODY_PISTOL_FIRE);
    assert(p->body_action_started == state.tick);
    commands[0].pressed = MATCH_RELOAD;
    match_step(&state, commands);
    assert(p->body_action == MATCH_BODY_PISTOL_RELOAD && p->body_action_started == state.tick);
    commands[0].pressed = MATCH_MELEE;
    match_step(&state, commands);
    assert(p->body_action == MATCH_BODY_PISTOL_MELEE && p->body_action_started == state.tick);
    commands[0].pressed = MATCH_GRENADE;
    p->grenades[0] = 1;
    match_step(&state, commands);
    assert(p->tracker_motion == 6 && p->body_action == MATCH_BODY_THROW && p->body_action_started == state.tick);

    assert(viewer_flight_initialize(&world.spawns[0], &p->flight) == VIEWER_FLIGHT_OK);
    assert(viewer_flight_initialize(&world.spawns[1], &state.actors[1].flight) == VIEWER_FLIGHT_OK);
    p->shield_q8 = 0;
    p->health_q8 = 1;
    commands[0].pressed = 0;
    commands[1].pressed = MATCH_FIRE;
    match_step(&state, commands);
    assert(!p->alive && p->body_action == MATCH_BODY_DEATH && p->body_action_started == state.tick);
    commands[1].pressed = 0;
    for (unsigned i = 0; i < config.respawn_ticks; ++i) match_step(&state, commands);
    assert(p->alive && p->body_action == MATCH_NONE && !p->tracker_motion);
}

static void check_team_slayer(const MatchRules *rules, MatchConfig config, MatchWorld world)
{
    MatchState state;
    MatchCommand idle[MATCH_ACTORS] = {0};
    config.team_play = 1;
    config.score_limit = 5;
    config.roles[0] = config.roles[1] = MATCH_HUMAN;
    assert(!match_start(&state, rules, &world, &config));
    config.roles[2] = MATCH_HUMAN;
    config.roles[1] = MATCH_BOT;
    assert(!match_start(&state, rules, &world, &config));
    config.roles[2] = MATCH_BOT;
    config.teams[2] = 1;
    assert(match_start(&state, rules, &world, &config));
    assert(match_is_team(&state.config));
    assert(!state.world.ctf && !state.world.spawn_teams);
    assert(viewer_flight_initialize(&world.spawns[0], &state.actors[1].flight) == VIEWER_FLIGHT_OK);
    assert(viewer_flight_initialize(&world.spawns[1], &state.actors[0].flight) == VIEWER_FLIGHT_OK);
    assert(viewer_flight_initialize(&world.spawns[2], &state.actors[2].flight) == VIEWER_FLIGHT_OK);
    state.actors[0].flight.current.position[0] = 65536;
    match_step(&state, idle);
    assert(state.actors[1].flight.yaw_turn32 && !state.actors[1].inventory[0].fired);

    state.actors[0].score = 3;
    state.actors[1].score = 2;
    state.actors[2].score = 4;
    state.actors[3].score = 50;
    assert(match_team_score(&state, 0) == 5 && match_team_score(&state, 1) == 4);
    match_step(&state, idle);
    assert(state.phase == MATCH_RESULTS && state.winner == 0);
}

typedef struct { const MatchState *state; uint32_t tick; unsigned calls; } ServiceProbe;

static void count_service(void *context)
{
    ServiceProbe *probe = context;
    assert(probe->state->tick == probe->tick);
    ++probe->calls;
}

static bool wall_contact(void *context, const int32_t from[3], const int32_t to[3], int32_t hit[3])
{
    (void)context;
    for (unsigned i = 0; i < 3; ++i) hit[i] = from[i] + (to[i] - from[i]) / 2;
    return true;
}

static void check_serviced_steps_and_grenade_contact(const MatchRules *rules, MatchConfig config, MatchWorld world)
{
    Fixture fixture = {0};
    MatchState plain, serviced;
    MatchCommand idle[MATCH_ACTORS] = {0};
    world.context = &fixture;
    config.roles[0] = MATCH_HUMAN;
    config.roles[1] = config.roles[2] = config.roles[3] = MATCH_BOT;
    assert(match_start(&plain, rules, &world, &config));
    serviced = plain;
    ServiceProbe probe = {.state = &serviced};
    for (unsigned i = 0; i < 20; ++i) {
        probe.tick = serviced.tick + 1;
        match_step(&plain, idle);
        match_step_serviced(&serviced, idle, count_service, &probe);
        assert(!memcmp(&plain, &serviced, sizeof(plain)));
    }
    assert(probe.calls);
    world.projectile_contact = wall_contact;
    for (unsigned grenade = 1; grenade <= 2; ++grenade) {
        assert(match_start(&plain, rules, &world, &config));
        MatchProjectile *p = &plain.projectiles[0];
        *p = (MatchProjectile){.position = {8 * 65536, 0, 65536}, .velocity = {2 * 65536, 0, 0},
            .grenade = (uint8_t)grenade, .owner = 0, .active = 1, .attached = MATCH_NONE,
            .attached_vehicle = MATCH_NONE, .remaining_ticks = 5,
            .blast_q16 = rules->grenades[grenade - 1].blast_q16};
        match_step(&plain, idle);
        assert(p->settled && p->position[0] == 9 * 65536);
        match_step(&plain, idle);
        assert(p->position[0] == 9 * 65536);
    }
}

typedef struct {
    bool cross, fail_once;
    unsigned probes;
} GroundLedge;

static bool ledge_move(void *context, ViewerFlightState *flight, const ViewerFlightCommand *command)
{
    GroundLedge *ledge = context;
    (void)command;
    if (ledge->cross && flight->current.position[0] == -1) {
        flight->current.position[0] = 1;
        ledge->cross = false;
    }
    return true;
}

static bool ledge_vertical(void *context, int32_t position[3], int32_t *vz, bool jump,
                           bool crouched, uint8_t *grounded, int32_t *land_speed)
{
    GroundLedge *ledge = context;
    (void)jump;
    (void)crouched;
    *land_speed = 0;
    if (position[0] != -1 && position[0] != 1) return true;
    ++ledge->probes;
    if (ledge->fail_once) {
        ledge->fail_once = false;
        return false;
    }
    int32_t floor = position[0] < 0 ? 65536 : 0;
    if (position[2] > floor) {
        *vz = -4096;
        position[2] += *vz;
    }
    *grounded = position[2] == floor;
    if (*grounded) *vz = 0;
    return true;
}

static void check_ground_after_stopping(const MatchRules *rules, MatchConfig config, MatchWorld world)
{
    MatchCommand idle[MATCH_ACTORS] = {0};
    world.move = ledge_move;
    world.blocked = route_blocked;
    world.vertical_step = ledge_vertical;
    for (unsigned role = MATCH_HUMAN; role <= MATCH_BOT; ++role) {
        for (unsigned slot = 0; slot < MATCH_ACTORS; ++slot) {
            GroundLedge ledge = {0};
            MatchState state;
            world.context = &ledge;
            memset(config.roles, 0, sizeof(config.roles));
            config.roles[slot] = (uint8_t)role;
            if (role == MATCH_BOT) config.roles[(slot + 1) % MATCH_ACTORS] = MATCH_HUMAN;
            assert(match_start(&state, rules, &world, &config));
            MatchActor *actor = &state.actors[slot];
            actor->flight.current.position[0] = -1;
            actor->flight.current.position[1] = 8 * 65536;
            actor->flight.current.position[2] = 65536;
            match_step(&state, idle);
            assert(ledge.probes == 1 && actor->grounded);
            unsigned mask = role == MATCH_BOT ? 3u : 1u;
            unsigned phase = role == MATCH_BOT ? 2u : 1u;
            while (((state.tick + 1 + slot) & mask) != phase) match_step(&state, idle);
            ledge.cross = true;
            match_step(&state, idle);
            assert(actor->flight.current.position[0] == 1 && ledge.probes == 1);
            ledge.fail_once = true;
            for (unsigned i = 0; i < 32; ++i) match_step(&state, idle);
            assert(!ledge.fail_once && actor->flight.current.position[2] == 0 && actor->grounded);
            unsigned settled = ledge.probes;
            for (unsigned i = 0; i < 16; ++i) match_step(&state, idle);
            assert(ledge.probes == settled);
        }
    }
}


static bool fall_vertical_step(void *context, int32_t position[3], int32_t *vz_q16,
                               bool jump, bool crouched, uint8_t *grounded, int32_t *land_speed_q16)
{
    int32_t *forced_land = context;
    (void)position; (void)jump; (void)crouched;
    *vz_q16 = 0;
    *grounded = 1;
    *land_speed_q16 = *forced_land;
    *forced_land = 0;
    return true;
}

static void check_koth(const MatchRules *rules, MatchConfig config, MatchWorld world)
{
    /* OBJ3 packet: 44-byte header + 1 ball (16B) + 2 hills (32B) = 92 bytes */
    uint8_t obj3[92] = {
        'O','B','J','3', 0,0,0,3, 0,0,0,92, 0,0,0,1,
        0,0,0,0, 0,0,0,0, 0,0,0,0,
        0,4,0,0, 0,0,0,0, 0,0,0,0,
        0,200, 0,2,
        /* ball 0 */
        0,1,0,0, 0,0,0,0, 0,0,0,0, 0,0, 0,0,
        /* hill 0 at (0,0,65536), radius_q8=512 (2.0 units) */
        0,0,0,0, 0,0,0,0, 0,1,0,0, 2,0, 0,0,
        /* hill 1 at (8*65536,0,65536), radius_q8=512 */
        0,8,0,0, 0,0,0,0, 0,1,0,0, 2,0, 0,1
    };
    MatchCtfMap ctf;
    MatchOddballMap ball;
    MatchKothMap koth;
    assert(match_objectives_open(obj3, sizeof(obj3), &ctf, &ball));
    assert(match_objectives_open_koth(obj3, sizeof(obj3), &ctf, &ball, &koth));
    assert(koth.count == 2);

    MatchState state;
    MatchCommand idle[MATCH_ACTORS] = {0};
    world.koth = &koth;
    config.mode = MATCH_KOTH;
    config.roles[0] = config.roles[1] = MATCH_HUMAN;
    config.roles[2] = config.roles[3] = MATCH_INACTIVE;
    config.score_limit = 2;
    assert(match_start(&state, rules, &world, &config));
    assert(state.hill.active_hill == 0 && state.hill.radius_q16 == 2 * 65536);
    /* Place player 0 inside hill 0, player 1 outside */
    state.actors[0].flight.current.position[0] = 0;
    state.actors[0].flight.current.position[1] = 0;
    state.actors[1].flight.current.position[0] = 6 * 65536;
    state.actors[1].flight.current.position[1] = 0;
    for (unsigned i = 0; i < MATCH_HZ; ++i) match_step(&state, idle);
    assert(state.hill.status == MATCH_HILL_CONTROLLED && state.hill.controller == 0);
    assert(state.actors[0].score == 1 && state.actors[1].score == 0);
    /* Move player 1 inside hill -> contested, no score */
    state.actors[1].flight.current.position[0] = 0;
    for (unsigned i = 0; i < MATCH_HZ; ++i) match_step(&state, idle);
    assert(state.hill.status == MATCH_HILL_CONTESTED && state.actors[0].score == 1);
    /* Force hill rotation */
    state.hill.move_ticks = 1;
    match_step(&state, idle);
    assert(state.hill.active_hill == 1 && state.hill.position[0] == 8 * 65536);
}

static void check_ctf_melee_and_drop(const MatchRules *rules, MatchConfig config, MatchWorld world)
{
    static const uint8_t teams[4] = {0, 1, 0, 1};
    MatchCtfMap map = {{{0, 0, 0}, {8 * 65536, 0, 0}}};
    MatchState state;
    MatchCommand cmds[MATCH_ACTORS] = {0};
    int32_t eye = rules->eye_to_center_q16 + rules->hit_half_height_q16;
    world.ctf = &map;
    world.spawn_teams = teams;
    config.roles[0] = config.roles[1] = MATCH_HUMAN;
    config.roles[2] = config.roles[3] = MATCH_INACTIVE;
    config.teams[0] = 0; config.teams[1] = 1;
    config.mode = MATCH_CTF;
    assert(match_start(&state, rules, &world, &config));
    /* Give player 0 enemy flag (team 1), place player 1 right in front */
    ViewCamera c0 = world.spawns[0], c1 = world.spawns[0];
    c0.position[0] = 8 * 65536; c0.position[2] = eye;
    c1.position[0] = 8 * 65536 + rules->hit_radius_q16 * 2; c1.position[2] = eye;
    assert(viewer_flight_initialize(&c0, &state.actors[0].flight) == VIEWER_FLIGHT_OK);
    assert(viewer_flight_initialize(&c1, &state.actors[1].flight) == VIEWER_FLIGHT_OK);
    match_step(&state, cmds);
    assert(state.flags[1].carrier == 0);
    /* 1-hit flag melee kills player 1! */
    cmds[0].pressed = MATCH_MELEE;
    match_step(&state, cmds);
    assert(!state.actors[1].alive && state.actors[0].melee_lunge_ticks > 0);
    /* Drop flag cleanly with MATCH_SWAP */
    cmds[0].pressed = MATCH_SWAP;
    match_step(&state, cmds);
    assert(state.flags[1].carrier == MATCH_NONE && state.flags[1].dropped);
}

static void check_sandbox_mechanics(const MatchRules *rules, MatchConfig config, MatchWorld world)
{
    MatchState state;
    MatchCommand cmds[MATCH_ACTORS] = {0};
    MatchPickup powerups[2] = {
        {.position = {0, 0, 65536 - rules->eye_to_center_q16}, .respawn_ticks = 90,
         .weapon = MATCH_PICKUP_HEALTH, .duration_seconds = 0},
        {.position = {0, 0, 65536 - rules->eye_to_center_q16}, .respawn_ticks = 90,
         .weapon = MATCH_PICKUP_CAMO, .duration_seconds = 10}
    };
    world.pickups = powerups;
    world.pickup_count = 2;
    config.roles[0] = config.roles[1] = MATCH_HUMAN;
    config.roles[2] = config.roles[3] = MATCH_INACTIVE;
    config.weapons[0] = MATCH_WEAPON_SNIPER_RIFLE;
    config.weapons[1] = MATCH_WEAPON_SHOTGUN;
    config.loaded[0] = rules->weapons[MATCH_WEAPON_SNIPER_RIFLE].capacity;
    config.reserve[0] = rules->weapons[MATCH_WEAPON_SNIPER_RIFLE].initial_reserve;
    config.loaded[1] = rules->weapons[MATCH_WEAPON_SHOTGUN].capacity;
    config.reserve[1] = rules->weapons[MATCH_WEAPON_SHOTGUN].initial_reserve;
    assert(match_start(&state, rules, &world, &config));
    MatchActor *p0 = &state.actors[0], *p1 = &state.actors[1];
    assert(viewer_flight_initialize(&world.spawns[0], &p0->flight) == VIEWER_FLIGHT_OK);
    assert(viewer_flight_initialize(&world.spawns[1], &p1->flight) == VIEWER_FLIGHT_OK);

    /* Active Camo pickup + Health Pack pickup */
    p0->health_q8 = rules->health_q8 / 2;
    match_step(&state, cmds);
    assert(p0->camo_ticks > 0);
    match_step(&state, cmds);
    assert(p0->health_q8 == rules->health_q8);

    /* Zoom cycle on Sniper: 0 -> 1 (2x) -> 2 (8x) -> 0 (1x) */
    cmds[0].pressed = MATCH_ZOOM;
    match_step(&state, cmds);
    assert(p0->zoom_level == 1 && match_actor_zoom_factor(p0) == 2);
    match_step(&state, cmds);
    assert(p0->zoom_level == 2 && match_actor_zoom_factor(p0) == 8);
    match_step(&state, cmds);
    assert(p0->zoom_level == 0 && match_actor_zoom_factor(p0) == 1);

    /* Jump arc & Crouch eye height + tracker suppression */
    int32_t base_z = p0->flight.current.position[2];
    cmds[0].pressed = MATCH_JUMP;
    match_step(&state, cmds);
    assert(!p0->grounded && p0->flight.current.position[2] > base_z);
    cmds[0].pressed = 0;
    for (unsigned i = 0; i < 40 && !p0->grounded; ++i) match_step(&state, cmds);
    assert(p0->grounded && p0->flight.current.position[2] == base_z);

    cmds[0].pressed = MATCH_CROUCH;
    match_step(&state, cmds);
    assert(p0->crouched && p0->flight.current.position[2] < base_z);
    cmds[0].pressed = 0;
    cmds[0].move.forward = 1;
    p0->tracker_motion = 0;
    match_step(&state, cmds);
    assert(!p0->tracker_motion); /* Crouched movement suppresses motion tracker! */
    cmds[0].move.forward = 0;
    cmds[0].pressed = MATCH_CROUCH;
    match_step(&state, cmds);
    assert(!p0->crouched && p0->flight.current.position[2] == base_z);

    /* Sniper headshot 1-hit kill + bolt_ticks + reticle_state */
    assert(viewer_flight_initialize(&world.spawns[0], &p0->flight) == VIEWER_FLIGHT_OK);
    assert(viewer_flight_initialize(&world.spawns[1], &p1->flight) == VIEWER_FLIGHT_OK);
    cmds[0].pressed = 0;
    match_step(&state, cmds);
    assert(p0->reticle_state == MATCH_RETICLE_ENEMY);
    cmds[0].pressed = MATCH_FIRE;
    match_step(&state, cmds);
    assert(!p1->alive && p0->bolt_ticks > 0 && p0->recoil_kick > 0);
    /* Verify blood event & death variant emitted */
    bool saw_blood = false, saw_death = false;
    for (unsigned i = 0; i < state.event_count; ++i) {
        if (state.events[i].kind == MATCH_EVENT_BLOOD) saw_blood = true;
        if (state.events[i].kind == MATCH_EVENT_DEATH) {
            saw_death = true;
            assert(state.events[i].variant < 5);
        }
    }
    assert(saw_blood && saw_death);

    /* Shotgun pump rack & fire-interruptible shell-by-shell reload */
    cmds[0].pressed = MATCH_SWAP;
    match_step(&state, cmds);
    assert(p0->inventory[p0->equipped].weapon == MATCH_WEAPON_SHOTGUN);
    cmds[0].pressed = MATCH_FIRE;
    match_step(&state, cmds);
    assert(p0->inventory[p0->equipped].chamber_wait > 0);
    cmds[0].pressed = 0;
    bool saw_pump = false;
    for (unsigned i = 0; i < 12; ++i) {
        match_step(&state, cmds);
        for (unsigned e = 0; e < state.event_count; ++e)
            if (state.events[e].kind == MATCH_EVENT_PUMP_RACK) saw_pump = true;
    }
    assert(saw_pump);
    cmds[0].pressed = MATCH_RELOAD;
    match_step(&state, cmds);
    assert(p0->inventory[p0->equipped].reload > 0);
    /* Interrupt reload immediately by firing! */
    p0->inventory[p0->equipped].cooldown = 0;
    uint16_t before_shells = p0->inventory[p0->equipped].loaded;
    cmds[0].pressed = MATCH_FIRE;
    match_step(&state, cmds);
    assert(!p0->inventory[p0->equipped].reload && p0->inventory[p0->equipped].loaded == before_shells - 1);

    /* Needler 7-needle supercombine! */
    p1->alive = 1;
    p1->health_q8 = rules->health_q8;
    p1->shield_q8 = rules->shield_q8;
    p1->embedded_needles = 6;
    p1->needle_timer = 30;
    p0->inventory[0] = (MatchInventory){.weapon = MATCH_WEAPON_NEEDLER, .loaded = 20, .reserve = 60};
    p0->equipped = 0;
    cmds[0].pressed = MATCH_FIRE;
    match_step(&state, cmds);
    cmds[0].pressed = 0;
    bool saw_super = false;
    for (unsigned i = 0; i < 15; ++i) {
        match_step(&state, cmds);
        for (unsigned e = 0; e < state.event_count; ++e)
            if (state.events[e].kind == MATCH_EVENT_SUPERCOMBINE) saw_super = true;
    }
    assert(saw_super && !p1->alive);

    /* Plasma Pistol EMP shield strip + Fuel Rod gravity arc */
    p1->alive = 1; p1->health_q8 = rules->health_q8; p1->shield_q8 = rules->shield_q8;
    MatchProjectile *emp = &state.projectiles[0];
    *emp = (MatchProjectile){
        .position = {p1->flight.current.position[0] - 32768, p1->flight.current.position[1], p1->flight.current.position[2]},
        .velocity = {65536, 0, 0}, .damage_q8 = 10, .remaining_ticks = 5,
        .owner = 0, .active = 1, .attached = MATCH_NONE, .attached_vehicle = MATCH_NONE,
        .weapon = MATCH_CHARGED_PROJECTILE
    };
    match_step(&state, cmds);
    assert(p1->shield_q8 == 0 && p1->shield_pop_ticks > 0 && p1->damage_dir_mask != 0);

    p0->inventory[0] = (MatchInventory){.weapon = MATCH_WEAPON_FUEL_ROD, .loaded = 5, .reserve = 15};
    p0->equipped = 0;
    cmds[0].pressed = MATCH_FIRE;
    match_step(&state, cmds);
    bool saw_frg_arc = false;
    for (unsigned i = 0; i < MATCH_PROJECTILES; ++i)
        if (state.projectiles[i].active && state.projectiles[i].weapon == MATCH_WEAPON_FUEL_ROD &&
            state.projectiles[i].gravity_q16 > 0) saw_frg_arc = true;
    assert(saw_frg_arc);

    /* Back-smack lethal melee! */
    p1->alive = 1; p1->health_q8 = rules->health_q8; p1->shield_q8 = rules->shield_q8;
    ViewCamera back_a = world.spawns[0], back_v = world.spawns[0];
    back_v.position[0] = back_a.position[0] + rules->hit_radius_q16 * 2;
    assert(viewer_flight_initialize(&back_a, &p0->flight) == VIEWER_FLIGHT_OK);
    assert(viewer_flight_initialize(&back_v, &p1->flight) == VIEWER_FLIGHT_OK);
    p0->melee_delay = 0;
    cmds[0].pressed = MATCH_MELEE;
    match_step(&state, cmds);
    assert(!p1->alive);

    /* Fall damage via vertical_step callback */
    int32_t forced_land = 26000;
    world.vertical_step = fall_vertical_step;
    world.context = &forced_land;
    world.pickups = NULL; world.pickup_count = 0;
    assert(match_start(&state, rules, &world, &config));
    cmds[0].pressed = 0;
    match_step(&state, cmds);
    assert(!state.actors[0].alive);
}

static void check_sprite_fx_blitter(void)
{
    uint8_t noise[256];
    for (unsigned i = 0; i < 256; ++i) noise[i] = (uint8_t)((i * 37u) & 255u);
    /* 4x4 opaque sprite: weapon pixels = 1, arm mask pixels = 2 (remapped to 250) */
    uint8_t raw[16] = {
        1, 1, 2, 2,
        1, 1, 2, 2,
        1, 1, 2, 2,
        1, 1, 2, 2
    };
    uint8_t remap[GAME_SPRITE_PALETTE_MAX] = {0};
    remap[1] = 10;
    remap[2] = 250; /* inside arm mask 249..251 */
    GameSprite sprite = {raw, 4, 4, 0};

    /* 1P arm-only shield hit: weapon pixels (col 0..1) MUST stay 10, arm pixels (col 2..3) get cyan FX! */
    uint8_t fb[16] = {0};
    GameSpriteFx fx = {
        .flags = GAME_SPRITE_FX_SHIELD_HIT | GAME_SPRITE_FX_ARM_MASK,
        .phase = 3, .shield_ink = {200, 201, 202}, .noise_16x16 = noise
    };
    game_sprite_blit_overlay_fx(&sprite, remap, fb, 4, 4, 4, &fx, NULL);
    for (unsigned y = 0; y < 4; ++y) {
        assert(fb[y * 4 + 0] == 10 && fb[y * 4 + 1] == 10);
        assert(fb[y * 4 + 3] >= 200 && fb[y * 4 + 3] <= 202);
    }

    /* 3P Overshield shimmer & Active Camo 2x2 Bayer translucent skip */
    uint8_t col[16];
    uint16_t dep[16];
    for (unsigned i = 0; i < 16; ++i) { col[i] = 99; dep[i] = 500; }
    GameSpriteFx camo = {
        .flags = GAME_SPRITE_FX_CAMO, .phase = 0, .camo_edge_ink = 210, .noise_16x16 = noise
    };
    game_sprite_blit_fx(&sprite, remap, col, dep, 4, 4, 0, 0, 4, 4, 400, &camo, NULL);
    unsigned skipped = 0, shimmer = 0;
    for (unsigned i = 0; i < 16; ++i) {
        if (col[i] == 99) ++skipped;
        if (col[i] == 210) ++shimmer;
    }
    assert(skipped > 0 && shimmer > 0);
}

static void check_scorpion_and_banshee(const GameVehicles *original, const MatchRules *rules)
{
    const ViewCamera forward = {{0, 0, 65536}, {0, -1073741824, 0, 0, 0, 1073741824, 1073741824, 0, 0}};
    Fixture fixture = {0};
    MatchState state = {.rules = rules, .phase = MATCH_RUNNING, .tick = 1,
                        .world = {.context = &fixture, .blocked = blocked}};
    GameVehicles garage = {.rules = original->rules, .count = 1};
    GameVehicle *v = &garage.vehicles[0];
    MatchActor *actor = &state.actors[0];
    actor->alive = 1; actor->vehicle = actor->seat = 0;
    assert(viewer_flight_initialize(&forward, &actor->flight) == VIEWER_FLIGHT_OK);
    /* Independent Scorpion turret yaw without turning hull */
    v->kind = GAME_VEHICLE_SCORPION;
    v->occupants[0] = 0;
    v->yaw = 0; v->turret_yaw = 0;
    v->gun_loaded = original->rules[GAME_VEHICLE_SCORPION].gun_capacity;
    assert(game_vehicle_weapon_id(&garage, actor, false) == GAME_VEHICLE_SCORPION);
    if (original->rules[GAME_VEHICLE_SCORPION].secondary.muzzle_count)
        assert(game_vehicle_weapon_id(&garage, actor, true) == MATCH_MOUNTED_SCORPION_ID);
    MatchCommand turn = {.move = {.yaw = 1}};
    for (unsigned i = 0; i < 12; ++i) { ++state.tick; game_vehicle_tick(&garage, &state, 0, &turn); }
    assert(v->turret_yaw != v->yaw && v->yaw == 0);
    /* Cannon recoil */
    MatchCommand shoot = {.pressed = MATCH_FIRE};
    ++state.tick;
    game_vehicle_tick(&garage, &state, 0, &shoot);
    assert(v->recoil_ticks > 0 && actor->recoil_kick > 0);

    /* Banshee vertical pitch & altitude climb */
    v->kind = GAME_VEHICLE_BANSHEE;
    v->yaw = 0; v->pitch = 0; v->speed_q16 = 0; v->position[2] = 65536;
    MatchCommand climb = {.move = {.forward = 1, .pitch = 1}};
    for (unsigned i = 0; i < 6; ++i) { ++state.tick; game_vehicle_tick(&garage, &state, 0, &climb); }
    assert((int32_t)v->pitch > 0 && v->position[2] > 65536);
}

typedef struct {
    Fixture base;
    uint32_t last_turn_rate;
    unsigned set_turn_calls;
} TurnRateFixture;

static void record_turn_rate(void *context, uint32_t angular_turn32)
{
    TurnRateFixture *f = context;
    if (angular_turn32) f->last_turn_rate = angular_turn32;
    ++f->set_turn_calls;
}

static int test_vehicle_hit(void *context, const int32_t a[3], const int32_t b[3], int32_t hit_pos[3])
{
    return game_vehicles_segment_hit((const GameVehicles *)context, a, b, 16384, hit_pos);
}

static bool test_vehicle_pos(void *context, unsigned index, int32_t pos[3])
{
    return game_vehicles_position((const GameVehicles *)context, index, pos);
}

static void check_build090_sandbox(const MatchRules *rules, MatchConfig config, MatchWorld world,
                                   const GameVehicles *template_garage)
{
    const int32_t unit = INT32_C(1073741824);
    TurnRateFixture trf = {0};
    MatchState state;
    MatchCommand cmds[MATCH_ACTORS] = {0};
    world.context = &trf;
    world.set_turn_rate = record_turn_rate;
    config.roles[0] = config.roles[1] = MATCH_HUMAN;
    config.roles[2] = config.roles[3] = MATCH_INACTIVE;
    config.weapons[0] = MATCH_WEAPON_PISTOL;
    config.weapons[1] = MATCH_WEAPON_ASSAULT_RIFLE;
    config.loaded[0] = rules->weapons[MATCH_WEAPON_PISTOL].capacity;
    config.reserve[0] = rules->weapons[MATCH_WEAPON_PISTOL].initial_reserve;
    config.loaded[1] = rules->weapons[MATCH_WEAPON_ASSAULT_RIFLE].capacity;
    config.reserve[1] = rules->weapons[MATCH_WEAPON_ASSAULT_RIFLE].initial_reserve;
    config.grenades[0] = 1;
    config.grenades[1] = 2;

    /* 1. Turn-rate hook + 5-tick fire/melee/jump buffering + C+A Pistol strafe fire + pistol bloom */
    assert(match_start(&state, rules, &world, &config));
    MatchActor *p0 = &state.actors[0], *p1 = &state.actors[1];
    assert(viewer_flight_initialize(&world.spawns[0], &p0->flight) == VIEWER_FLIGHT_OK);
    assert(viewer_flight_initialize(&world.spawns[1], &p1->flight) == VIEWER_FLIGHT_OK);
    cmds[0].turn_rate_q32 = 0x12345678u;
    cmds[0].pressed = MATCH_FIRE | MATCH_SECONDARY; /* C+A strafe-fire */
    cmds[0].move.strafe = 1;
    match_step(&state, cmds);
    assert(trf.set_turn_calls > 0 && trf.last_turn_rate == 0x12345678u);
    assert(p0->inventory[0].loaded == rules->weapons[MATCH_WEAPON_PISTOL].capacity - 1);
    assert(p0->pistol_bloom_ticks == 14 && p0->hit_confirm_kind == 1 && p0->hit_confirm_ticks > 0);
    /* Buffer fire 2 ticks before cooldown expires */
    p0->inventory[0].cooldown = 2;
    uint16_t before_mag = p0->inventory[0].loaded;
    cmds[0] = (MatchCommand){.pressed = MATCH_FIRE};
    match_step(&state, cmds);
    assert(p0->inventory[0].loaded == before_mag && p0->fire_buf > 0);
    cmds[0] = (MatchCommand){0};
    match_step(&state, cmds);
    assert(p0->inventory[0].loaded == before_mag - 1 && p0->fire_buf == 0);
    /* Buffer melee 2 ticks before melee_delay expires + reload cancel on melee */
    p0->melee_delay = 2;
    p0->inventory[0].reload = 10;
    cmds[0] = (MatchCommand){.pressed = MATCH_MELEE};
    match_step(&state, cmds);
    assert(p0->melee_buf > 0);
    cmds[0] = (MatchCommand){0};
    match_step(&state, cmds);
    assert(p0->melee_buf == 0 && p0->inventory[0].reload == 0 && p0->melee_lunge_ticks > 0);
    /* Buffer jump 2 ticks before landing */
    p0->grounded = 0;
    p0->vz_q16 = -2000;
    p0->jump_floor_z = p0->flight.current.position[2] - 3500;
    cmds[0] = (MatchCommand){.pressed = MATCH_JUMP};
    match_step(&state, cmds);
    assert(!p0->grounded && p0->jump_buf > 0);
    cmds[0] = (MatchCommand){0};
    match_step(&state, cmds); /* lands */
    match_step(&state, cmds); /* buffered jump launches immediately on ground */
    assert(!p0->grounded && p0->vz_q16 > 0 && p0->jump_buf == 0);

    /* 2. Auto-switch grenade on empty */
    p0->grenade = 0;
    p0->grenades[0] = 1;
    p0->grenades[1] = 2;
    cmds[0] = (MatchCommand){.pressed = MATCH_GRENADE};
    match_step(&state, cmds);
    assert(p0->grenades[0] == 0 && p0->grenade == 1 && p0->grenades[1] == 2);

    /* 3. Auto-pickup grenades & matching ammo without cancelling B jump + manual B different weapon */
    MatchPickup pk[3] = {
        {.position = {0, 0, 65536 - rules->eye_to_center_q16}, .respawn_ticks = 90, .weapon = MATCH_PICKUP_FRAG},
        {.position = {0, 0, 65536 - rules->eye_to_center_q16}, .respawn_ticks = 90, .weapon = MATCH_WEAPON_ASSAULT_RIFLE},
        {.position = {4 * 65536, 0, 65536 - rules->eye_to_center_q16}, .respawn_ticks = 90, .weapon = MATCH_WEAPON_ROCKET}
    };
    world.pickups = pk;
    world.pickup_count = 3;
    config.grenades[0] = 0;
    config.reserve[1] = 0;
    assert(match_start(&state, rules, &world, &config));
    p0 = &state.actors[0];
    assert(viewer_flight_initialize(&world.spawns[0], &p0->flight) == VIEWER_FLIGHT_OK);
    cmds[0] = (MatchCommand){.pressed = MATCH_PICKUP | MATCH_JUMP}; /* B over matching AR ammo + Frag */
    match_step(&state, cmds);
    /* Auto-picked AR ammo (reverse loop) AND jumped cleanly! */
    assert(!p0->grounded && p0->inventory[1].reserve > 0);
    cmds[0] = (MatchCommand){0};
    match_step(&state, cmds); /* auto-picks Frag too without B! */
    assert(p0->grenades[0] == 1);
    /* Move over Rocket (different weapon) and press B: swaps weapon, does NOT jump! */
    p0->flight.current.position[0] = 4 * 65536;
    p0->grounded = 1; p0->vz_q16 = 0; p0->jump_buf = 0;
    cmds[0] = (MatchCommand){.pressed = MATCH_PICKUP | MATCH_JUMP};
    match_step(&state, cmds);
    assert(p0->grounded && p0->inventory[p0->equipped].weapon == MATCH_WEAPON_ROCKET);

    /* 4. Dynamic death grenade drops on a map with 0 Frag pickups */
    world.pickups = NULL;
    world.pickup_count = 0;
    config.grenades[0] = 0;
    config.grenades[1] = 0;
    assert(match_start(&state, rules, &world, &config));
    p0 = &state.actors[0]; p1 = &state.actors[1];
    assert(!state.map_has_frag && !state.map_has_plasma);
    assert(viewer_flight_initialize(&world.spawns[0], &p0->flight) == VIEWER_FLIGHT_OK);
    assert(viewer_flight_initialize(&world.spawns[1], &p1->flight) == VIEWER_FLIGHT_OK);
    p1->shield_q8 = 0; p1->health_q8 = 1;
    cmds[0] = (MatchCommand){.pressed = MATCH_FIRE};
    match_step(&state, cmds);
    assert(!p1->alive && p0->hit_confirm_kind == 2);
    unsigned active_drops = 0;
    for (unsigned i = 0; i < MATCH_DROPS; ++i) active_drops += state.drops[i].active;
    assert(active_drops >= 2);
    /* Walk p0 over p1's death spot to auto-collect dropped Frag & Plasma */
    p0->flight.current.position[0] = world.spawns[1].position[0];
    cmds[0] = (MatchCommand){0};
    match_step(&state, cmds);
    assert(p0->grenades[0] >= 1 && p0->grenades[1] >= 1);

    /* 5. Crispy melee: cone magnetism + physical lunge + knockback */
    assert(match_start(&state, rules, &world, &config));
    p0 = &state.actors[0]; p1 = &state.actors[1];
    ViewCamera m0 = {{0, 0, 65536}, {0, unit, 0, 0, 0, unit, unit, 0, 0}};
    /* Place p1 at 1.50u forward, 0.25u lateral (~9.5 deg off-axis), facing p0 (non-backsmack) */
    ViewCamera m1 = {{98304, 16384, 65536}, {0, -unit, 0, 0, 0, unit, -unit, 0, 0}};
    assert(viewer_flight_initialize(&m0, &p0->flight) == VIEWER_FLIGHT_OK);
    assert(viewer_flight_initialize(&m1, &p1->flight) == VIEWER_FLIGHT_OK);
    int32_t p0_x_before = p0->flight.current.position[0];
    int32_t p1_x_before = p1->flight.current.position[0];
    cmds[0] = (MatchCommand){.pressed = MATCH_MELEE};
    match_step(&state, cmds);
    assert(p0->flight.current.position[0] > p0_x_before); /* Lunge moved attacker forward */
    assert(p1->shield_q8 < rules->shield_q8);             /* Cone melee connected */
    assert(p1->flight.current.position[0] > p1_x_before); /* Knockback pushed victim back */

    /* 6. 30 Hz reticle + bullet magnetism + vertical assist */
    ViewCamera a0 = {{0, 0, 65536}, {0, unit, 0, 0, 0, unit, unit, 0, 0}};
    /* 10u away, shifted +0.35u lateral (~2.0 deg) and +0.45u vertical (~2.6 deg) */
    ViewCamera a1 = {{10 * 65536, 22938, 65536 + 29491}, {0, -unit, 0, 0, 0, unit, -unit, 0, 0}};
    assert(viewer_flight_initialize(&a0, &p0->flight) == VIEWER_FLIGHT_OK);
    assert(viewer_flight_initialize(&a1, &p1->flight) == VIEWER_FLIGHT_OK);
    p1->shield_q8 = rules->shield_q8;
    cmds[0] = (MatchCommand){0};
    match_step(&state, cmds);
    assert(p0->reticle_state == MATCH_RETICLE_ENEMY);
    cmds[0] = (MatchCommand){.pressed = MATCH_FIRE};
    match_step(&state, cmds);
    assert(p1->shield_q8 < rules->shield_q8);

    /* 7. Generous 1.6x Plasma stick + stick event + wall-clip lethality fix */
    p1->alive = 1; p1->shield_q8 = rules->shield_q8; p1->health_q8 = rules->health_q8;
    p0->hit_confirm_ticks = p0->hit_confirm_kind = 0;
    MatchProjectile *sp = &state.projectiles[0];
    int32_t graze_y = p1->flight.current.position[1] + (rules->hit_radius_q16 * 7) / 5; /* 1.4x radius! */
    *sp = (MatchProjectile){
        .position = {p1->flight.current.position[0] - 65536, graze_y, p1->flight.current.position[2] - rules->eye_to_center_q16},
        .velocity = {2 * 65536, 0, 0}, .grenade = 2, .owner = 0, .active = 1,
        .attached = MATCH_NONE, .attached_vehicle = MATCH_NONE,
        .damage_q8 = rules->grenades[1].damage_q8, .blast_q16 = rules->grenades[1].blast_q16,
        .remaining_ticks = 4
    };
    cmds[0] = (MatchCommand){0};
    match_step(&state, cmds);
    assert(sp->attached == 1 && sp->settled && p0->hit_confirm_kind == 3);
    assert(p1->screen_flash_kind == MATCH_FLASH_STUCK && p1->screen_flash_ticks > 0);
    bool saw_stick = false;
    for (unsigned i = 0; i < state.event_count; ++i)
        if (state.events[i].kind == MATCH_EVENT_GRENADE_STICK && state.events[i].target == 1) saw_stick = true;
    assert(saw_stick);
    /* Force world.blocked = true (wall-clip scenario) -> stuck Spartan MUST STILL DIE! */
    trf.base.obstructed = true;
    sp->remaining_ticks = 1;
    match_step(&state, cmds);
    assert(!p1->alive);
    trf.base.obstructed = false;

    /* 8. Vehicle Plasma sticking + moving vehicle tracking + lethal occupant blast */
    if (template_garage) {
        GameVehicles garage = *template_garage;
        garage.count = 1;
        GameVehicle *v = &garage.vehicles[0];
        v->kind = GAME_VEHICLE_WARTHOG;
        v->available = 1;
        v->position[0] = 6 * 65536; v->position[1] = 0; v->position[2] = 0;
        for (unsigned s = 0; s < GAME_VEHICLE_SEATS; ++s) v->occupants[s] = MATCH_NONE;
        MatchWorld vworld = world;
        vworld.vehicle_context = &garage;
        vworld.vehicle_hit = test_vehicle_hit;
        vworld.vehicle_pos = test_vehicle_pos;
        assert(match_start(&state, rules, &vworld, &config));
        p0 = &state.actors[0]; p1 = &state.actors[1];
        p1->vehicle = 0; p1->seat = 0; v->occupants[0] = 1;
        p1->flight.current.position[0] = v->position[0];
        p1->flight.current.position[1] = v->position[1];
        p1->flight.current.position[2] = v->position[2] + 65536;
        MatchProjectile *vp = &state.projectiles[0];
        *vp = (MatchProjectile){
            .position = {v->position[0] - 2 * 65536, 40000, 32768},
            .velocity = {3 * 65536, 0, 0}, .grenade = 2, .owner = 0, .active = 1,
            .attached = MATCH_NONE, .attached_vehicle = MATCH_NONE,
            .damage_q8 = rules->grenades[1].damage_q8, .blast_q16 = rules->grenades[1].blast_q16,
            .remaining_ticks = 4
        };
        match_step(&state, cmds);
        assert(vp->settled && vp->attached_vehicle == 0 && p0->hit_confirm_kind == 3);
        assert(p1->screen_flash_kind == MATCH_FLASH_STUCK);
        int32_t stuck_x = vp->position[0];
        v->position[0] += 32768;
        p1->flight.current.position[0] += 32768;
        match_step(&state, cmds);
        assert(vp->position[0] == stuck_x + 32768);
        /* Wall-blocked detonation still kills stuck vehicle occupant! */
        trf.base.obstructed = true;
        vp->remaining_ticks = 1;
        match_step(&state, cmds);
        assert(!p1->alive);
        trf.base.obstructed = false;
    }

    /* 9. 3-bot simulation throttling & strict zero wall-shooting */
    BotRoute three_bot_route = {0};
    MatchWorld bworld = world;
    bworld.move = route_move;
    bworld.blocked = route_blocked;
    bworld.route_clear = route_clear;
    bworld.set_turn_rate = NULL;
    bworld.context = &three_bot_route;
    config.roles[0] = MATCH_HUMAN;
    config.roles[1] = config.roles[2] = config.roles[3] = MATCH_BOT;
    assert(match_start(&state, rules, &bworld, &config));
    /* Place human on +X side of wall, all 3 bots on -X side behind wall */
    ViewCamera hcam = {{2 * 65536, 0, 65536}, {0, -unit, 0, 0, 0, unit, -unit, 0, 0}};
    assert(viewer_flight_initialize(&hcam, &state.actors[0].flight) == VIEWER_FLIGHT_OK);
    for (unsigned b = 1; b < MATCH_ACTORS; ++b) {
        ViewCamera bcam = {{-2 * 65536, (int32_t)(b - 2) * 32768, 65536},
                           {0, unit, 0, 0, 0, unit, unit, 0, 0}};
        assert(viewer_flight_initialize(&bcam, &state.actors[b].flight) == VIEWER_FLIGHT_OK);
        state.actors[b].bot_previous_waypoint = MATCH_MAX_SPAWNS;
    }
    MatchCommand idle3[MATCH_ACTORS] = {0};
    for (unsigned t = 0; t < 40; ++t) {
        match_step(&state, idle3);
        /* While all bots remain on -X side behind wall, human must NEVER be hit through wall! */
        bool any_crossed = false;
        for (unsigned b = 1; b < MATCH_ACTORS; ++b)
            if (state.actors[b].flight.current.position[0] >= 0) any_crossed = true;
        if (!any_crossed) assert(state.actors[0].shield_q8 == rules->shield_q8);
    }
    /* Route checks across 3 bots for 40 ticks stay tightly bounded by cooldown & 1-bot/tick budget! */
    assert(three_bot_route.route_checks < 20);
}

static void check_spawn_choices(const MatchRules *rules, MatchConfig config, MatchWorld world)
{
    MatchState state;
    MatchCommand idle[MATCH_ACTORS] = {0};
    ViewCamera sites[4];
    const int distances[] = {0, 1, 10, 30};
    unsigned observed = 0;
    for (unsigned i = 0; i < 4; ++i) {
        sites[i] = world.spawns[0];
        sites[i].position[0] = distances[i] * 65536;
    }
    world.spawns = sites;
    world.spawn_count = 4;
    config.roles[0] = config.roles[1] = MATCH_HUMAN;
    config.roles[2] = config.roles[3] = MATCH_INACTIVE;
    assert(match_start(&state, rules, &world, &config));
    assert(viewer_flight_initialize(&sites[0], &state.actors[1].flight) == VIEWER_FLIGHT_OK);
    for (unsigned i = 0; i < 64; ++i) {
        state.actors[0].alive = 0;
        state.actors[0].respawn_ticks = 1;
        match_step(&state, idle);
        assert(state.actors[0].alive);
        unsigned site = state.actors[0].bot_previous_waypoint;
        assert(site == 2 || site == 3);
        observed |= 1u << site;
    }
    assert(observed == ((1u << 2) | (1u << 3)));

    /* With only one occupied legal site, retry once its occupant has left. */
    state.world.spawn_count = 1;
    state.actors[0].alive = 0;
    state.actors[0].respawn_ticks = 1;
    match_step(&state, idle);
    assert(!state.actors[0].alive);
    assert(viewer_flight_initialize(&sites[3], &state.actors[1].flight) == VIEWER_FLIGHT_OK);
    match_step(&state, idle);
    assert(state.actors[0].alive && state.actors[0].bot_previous_waypoint == 0);
}


int main(int argc, char **argv)
{
    static const ViewCamera spawns[] = {
        {{0, 0, 65536}, {0, 1073741824, 0, 0, 0, 1073741824, 1073741824, 0, 0}},
        {{2 * 65536, 0, 65536}, {0, -1073741824, 0, 0, 0, 1073741824, -1073741824, 0, 0}},
        {{0, 2 * 65536, 65536}, {1073741824, 0, 0, 0, 0, 1073741824, 0, -1073741824, 0}},
        {{2 * 65536, 2 * 65536, 65536}, {1073741824, 0, 0, 0, 0, 1073741824, 0, -1073741824, 0}}
    };
    MatchState state;
    MatchRules rules;
    MatchConfig config = {.score_limit = 5, .time_limit_ticks = 4000, .seed = 2};
    Fixture fixture = {0};
    MatchWorld world = {.spawns = spawns, .spawn_count = 4, .move = move, .blocked = blocked, .context = &fixture};
    MatchCommand commands[MATCH_ACTORS] = {0};
    GameSpriteBank bank;
    MatchPickup pickups[MATCH_MAX_PICKUPS];
    int32_t speed;
    uint16_t count;
    uint8_t *data;
    size_t bytes;
    unsigned i, humans, bots;
    assert(argc == 5 || argc == 10 || argc == 12 || argc == 16);
    data = read_packet(argv[1], &bytes);
    assert(match_rules_open(data, bytes, &rules));
    assert(rules.weapons[0].capacity == 12 && rules.weapons[1].capacity == 60);
    data[0] ^= 1;
    assert(!match_rules_open(data, bytes, &rules));
    free(data);
    data = read_packet(argv[2], &bytes);
    assert(match_profile_open(data, bytes, &config, &speed));
    assert(config.respawn_ticks == 150 && speed == 147456);
    free(data);
    check_spawn_choices(&rules, config, world);
    check_serviced_steps_and_grenade_contact(&rules, config, world);
    data = read_packet(argv[3], &bytes);
    assert(match_pickups_open(data, bytes, pickups, MATCH_MAX_PICKUPS, &count));
    assert(count >= 26);
    bool shield_pickups = false;
    for (i = 0; i < count; ++i) {
        if (pickups[i].weapon == MATCH_PICKUP_OVERSHIELD) {
            assert(pickups[i].duration_seconds == 60);
            shield_pickups = true;
        } else assert(!shield_pickups);
    }
    free(data);
    data = read_packet(argv[4], &bytes);
    assert(game_sprites_open(data, bytes, &bank));
    check_sprites(&bank);
    if (argc >= 10) {
        size_t dims_size;
        uint8_t *dims = read_packet(argv[5], &dims_size);
        GameSpriteDimensions dimensions;
        GameSpriteSize size;
        assert(game_sprite_dimensions_open(dims, dims_size, &bank, &dimensions));
        assert(game_sprite_size(&dimensions, GAME_SPRITE_PICKUP, 0, 0, &size));
        assert(size.width_q16 > 0 && size.height_q16 > 0);
        free(dims);
    }
    free(data);
    check_overshield(&rules, config, world);
    check_ctf(&rules, config, world);
    check_ctf_melee_and_drop(&rules, config, world);
    check_koth(&rules, config, world);
    check_sandbox_mechanics(&rules, config, world);
    check_sprite_fx_blitter();
    check_pickup_modes(&rules, config, world);
    check_team_slayer(&rules, config, world);
    check_tracker_and_actions(&rules, config, world);
    check_teleporters(&rules, config, world);
    check_authored_teleporters(&rules, config, world);
    check_bot_route(&rules, config, world);
    check_ground_after_stopping(&rules, config, world);

    MatchConfig practice = config;
    practice.roles[0] = practice.roles[1] = MATCH_HUMAN;
    practice.time_limit_ticks = 1;
    practice.weapon_test = 1;
    assert(match_start(&state, &rules, &world, &practice));
    MatchCommand cycle[MATCH_ACTORS] = {{.pressed = MATCH_NEXT_WEAPON}};
    MatchInventory other = state.actors[1].inventory[0];
    unsigned starting_weapon = practice.weapons[0];
    for (i = 1; i <= MATCH_WEAPONS; ++i) {
        match_step(&state, cycle);
        unsigned expected = (starting_weapon + i) % MATCH_WEAPONS;
        const MatchActor *actor = &state.actors[0];
        const MatchInventory *selected = &actor->inventory[actor->equipped];
        assert(selected->weapon == expected && selected->loaded == rules.weapons[expected].capacity &&
               selected->reserve == rules.weapons[expected].initial_reserve && !selected->age);
        assert(state.actors[1].inventory[0].weapon == other.weapon &&
               state.actors[1].inventory[0].loaded == other.loaded &&
               state.actors[1].inventory[0].reserve == other.reserve);
        assert(state.phase == MATCH_RUNNING);
    }
    practice.weapon_test = 0;
    assert(match_start(&state, &rules, &world, &practice));
    match_step(&state, cycle);
    assert(state.actors[0].inventory[0].weapon == starting_weapon && state.phase == MATCH_RESULTS);

    if (argc >= 10) {
        size_t schedule_size;
        uint8_t *schedule_bytes = read_packet(argv[7], &schedule_size);
        GamePoseSchedule schedule;
        GameVehicleRule vehicles[GAME_VEHICLE_TYPES];
        GameVehicles garage;
        data = read_packet(argv[6], &bytes);
        assert(game_sprites_open(data, bytes, &bank));
        assert(game_pose_schedule_open(schedule_bytes, schedule_size, &bank, &schedule));
        assert(game_pose_frame(&schedule, 0, MATCH_POSE_FIRE, 0) == 16);
        assert(game_pose_frame(&schedule, 0, MATCH_POSE_FIRE, 7) == 17);
        assert(game_pose_frame(&schedule, 0, MATCH_POSE_FIRE, 15) == 0);
        free(schedule_bytes);
        free(data);
        data = read_packet(argv[8], &bytes);
        assert(game_vehicle_rules_open(data, bytes, vehicles));
        free(data);
        data = read_packet(argv[9], &bytes);
        assert(game_vehicles_open(data, bytes, vehicles, true, &garage));
        check_mounted_secondaries(&garage, &rules);
        check_scorpion_and_banshee(&garage, &rules);
        check_build090_sandbox(&rules, config, world, &garage);
        free(data);
        check_vehicle(&rules, config, world, &garage);
    } else {
        check_build090_sandbox(&rules, config, world, NULL);
    }
    if (argc >= 12) {
        compare_sprite_banks(argv[4], argv[10]);
        compare_sprite_banks(argv[6], argv[11]);
    }
    if (argc == 16) {
        size_t dims_size, schedule_size;
        GameSpriteDimensions dimensions;
        GamePoseSchedule schedule;
        GameSprite sprite;
        uint8_t *dims = read_packet(argv[13], &dims_size);
        uint8_t *ticks = read_packet(argv[14], &schedule_size);
        data = read_packet(argv[12], &bytes);
        assert(game_sprites_open(data, bytes, &bank) && bank.count == 144);
        assert(game_sprite_dimensions_open(dims, dims_size, &bank, &dimensions));
        assert(game_actor_schedule_open(ticks, schedule_size, &bank, &schedule));
        assert(game_actor_frame(&schedule, MATCH_BODY_MOVE_FORWARD, 3, 13) == 19);
        assert(game_actor_frame(&schedule, MATCH_BODY_MOVE_FORWARD, 3, 20) == 3);
        assert(game_sprite_find(&bank, GAME_SPRITE_PLAYER, MATCH_BODY_MOVE_FORWARD, 19, &sprite));
        compare_sprite_banks(argv[15], argv[12]);
        free(ticks);
        free(dims);
        free(data);
    }

    for (humans = 1; humans <= 2; ++humans) {
        for (bots = 0; bots <= 4 - humans; ++bots) {
            for (i = 0; i < MATCH_ACTORS; ++i) {
                config.roles[i] = i < humans ? MATCH_HUMAN : i < humans + bots ? MATCH_BOT : MATCH_INACTIVE;
            }
            assert(match_start(&state, &rules, &world, &config));
            for (i = 0; i < MATCH_ACTORS; ++i) assert(state.actors[i].alive == (i < humans + bots));
            match_step(&state, commands);
            assert(state.tick == 1);
        }
    }
    config.roles[0] = MATCH_INACTIVE;
    config.roles[1] = MATCH_HUMAN;
    config.roles[2] = config.roles[3] = MATCH_INACTIVE;
    assert(match_start(&state, &rules, &world, &config));
    assert(!state.actors[0].alive && state.actors[1].alive);
    match_set_paused(&state, true);
    match_step(&state, commands);
    assert(state.tick == 0 && state.phase == MATCH_PAUSED);
    match_set_paused(&state, false);
    commands[1].move.forward = 1;
    match_step(&state, commands);
    unsigned weapon = state.actors[1].inventory[state.actors[1].equipped].weapon;
    bool pistol = weapon == 0 || weapon == MATCH_WEAPON_NEEDLER || weapon == 7;
    assert(state.actors[1].body_pose == (pistol ? MATCH_BODY_PISTOL_FORWARD : MATCH_BODY_MOVE_FORWARD) &&
           state.actors[1].body_pose_started == 1);
    assert(state.actors[1].tracker_motion == 6);
    commands[1].move.forward = 0;
    for (i = 0; i < 6; ++i) match_step(&state, commands);
    assert(!state.actors[1].tracker_motion);

    config.roles[0] = MATCH_HUMAN;
    world.spawn_count = 2;
    assert(match_start(&state, &rules, &world, &config));
    commands[0].pressed = MATCH_FIRE;
    fixture.obstructed = true;
    match_step(&state, commands);
    assert(state.actors[0].inventory[0].loaded == 11);
    assert(state.actors[1].shield_q8 == rules.shield_q8);
    fixture.obstructed = false;
    for (i = 0; i < 58; ++i) match_step(&state, commands);
    assert(state.actors[0].score == 1 && state.actors[1].deaths == 1 && !state.actors[1].alive);
    commands[0].pressed = MATCH_RELOAD;
    match_step(&state, commands);
    assert(state.events[(state.event_head + MATCH_EVENTS - 1) % MATCH_EVENTS].kind == MATCH_EVENT_RELOAD);
    commands[0].pressed = 0;
    for (i = 0; i < 155; ++i) match_step(&state, commands);
    assert(state.actors[0].inventory[0].loaded == 12 && state.actors[1].alive);
    assert(state.actors[1].health_q8 == rules.health_q8);
    MatchProjectile *sticky = &state.projectiles[0];
    const int32_t *target = state.actors[1].flight.current.position;
    *sticky = (MatchProjectile){.position = {target[0] - 65536, target[1], target[2] - rules.eye_to_center_q16},
                                .velocity = {2 * 65536, 0, 0}, .grenade = 2, .owner = 0, .active = 1,
                                .attached = MATCH_NONE, .attached_vehicle = MATCH_NONE,
                                .remaining_ticks = 5, .blast_q16 = rules.grenades[1].blast_q16};
    match_step(&state, commands);
    assert(sticky->attached == 1 && sticky->settled && sticky->attachment[0] != 0);
    int32_t hit_x = sticky->position[0];
    state.actors[1].flight.current.position[0] += 4096;
    match_step(&state, commands);
    assert(sticky->position[0] == hit_x + 4096);
    sticky->remaining_ticks = 1;
    match_step(&state, commands);
    assert(!sticky->active && state.grenade_blasts[0].grenade == 2);
    assert(state.grenade_blasts[0].position[0] == hit_x + 4096 && state.grenade_blasts[0].tick == state.tick);
    state.config.time_limit_ticks = state.tick + 1;
    match_step(&state, commands);
    assert(state.phase == MATCH_RESULTS && state.winner == 0);
    puts("Gameplay source packets, all seven rosters, LOS, combat, reload, respawn and results passed");
    return 0;
}
