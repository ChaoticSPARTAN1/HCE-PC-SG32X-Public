#include "match.h"
#include <assert.h>
#include <stdio.h>

static bool unblocked(void *context, const int32_t from[3], const int32_t to[3])
{
    (void)context; (void)from; (void)to;
    return false;
}

static bool stationary(void *context, ViewerFlightState *flight, const ViewerFlightCommand *command)
{
    (void)context; (void)flight; (void)command;
    return true;
}

static size_t packet(const char *path, uint8_t bytes[8192])
{
    FILE *file = fopen(path, "rb");
    assert(file);
    size_t count = fread(bytes, 1, 8192, file);
    assert(count && count < 8192 && feof(file) && !fclose(file));
    return count;
}

int main(int argc, char **argv)
{
    static const ViewCamera spawns[] = {
        {{0, 0, 65536}, {0,1073741824,0, 0,0,1073741824, 1073741824,0,0}},
        {{4 * 65536, 0, 65536}, {0,1073741824,0, 0,0,1073741824, 1073741824,0,0}}
    };
    assert(argc == 3);
    uint8_t bytes[8192];
    MatchRules rules;
    MatchConfig config = {.roles = {MATCH_HUMAN, MATCH_HUMAN}, .score_limit = 5,
                          .time_limit_ticks = 4000, .seed = 1};
    int32_t speed;
    size_t count = packet(argv[1], bytes);
    assert(match_rules_open(bytes, count, &rules));
    count = packet(argv[2], bytes);
    assert(match_profile_open(bytes, count, &config, &speed));
    MatchWorld world = {.spawns = spawns, .spawn_count = 2, .blocked = unblocked, .move = stationary};
    MatchState state;
    for (unsigned test = 0; test < 2; ++test) {
        config.weapon_test = (uint8_t)test;
        assert(match_start(&state, &rules, &world, &config));
        for (unsigned player = 0; player < 2; ++player)
            for (unsigned kind = 0; kind < 2; ++kind)
                assert(state.actors[player].grenades[kind] ==
                       (test ? rules.grenades[kind].maximum : config.grenades[kind]));
    }
    assert(rules.grenades[0].maximum && rules.grenades[1].maximum);
    MatchCommand commands[MATCH_ACTORS] = {{.pressed = MATCH_GRENADE}};
    match_step(&state, commands);
    assert(state.projectiles[0].active && state.projectiles[0].grenade == 1);
    assert(state.actors[0].grenades[0] + 1 == rules.grenades[0].maximum);
    commands[0].pressed = MATCH_GRENADE_SWAP | MATCH_GRENADE;
    match_step(&state, commands);
    assert(state.projectiles[1].active && state.projectiles[1].grenade == 2);
    assert(state.actors[0].grenades[1] + 1 == rules.grenades[1].maximum);
    for (unsigned kind = 0; kind < 2; ++kind)
        assert(state.actors[1].grenades[kind] == rules.grenades[kind].maximum);
    puts("Source-capacity sandbox grenades, normal loadouts, both throws and independent players passed");
    return 0;
}
