#include "held_weapons.h"
#include "match.h"

enum { HEADER = 20, SAMPLES = 3, SOCKET_BYTES_PER_POSE = 12 * SAMPLES };
_Static_assert((int)MATCH_BODY_POSE_COUNT == GAME_ACTOR_MAX_POSES, "Body pose and sprite counts must agree");

static uint32_t word(const uint8_t *p)
{
    return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3];
}

static int32_t signed_word(const uint8_t *p)
{
    uint32_t v = word(p);
    return v <= INT32_MAX ? (int32_t)v : -1 - (int32_t)~v;
}

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
__attribute__((optimize("Os")))
#endif
bool game_held_weapons_open(const uint8_t *packet, uint32_t bytes, const uint16_t *palette,
                            uint16_t colors, GameHeldWeapons *out)
{
    if (!packet || !out || bytes <= HEADER || word(packet) != UINT32_C(0x47484c31) ||
        word(packet + 4) != bytes) return false;
    uint32_t sockets = word(packet + 8), sprite_bytes = word(packet + 12), dimensions_bytes = word(packet + 16);
    if ((sockets != GAME_ACTOR_BASE_POSES * SOCKET_BYTES_PER_POSE &&
         sockets != GAME_ACTOR_MOVE_POSES * SOCKET_BYTES_PER_POSE &&
         sockets != GAME_ACTOR_MAX_POSES * SOCKET_BYTES_PER_POSE) || sockets > bytes - HEADER ||
        sprite_bytes > bytes - HEADER - sockets || dimensions_bytes != bytes - HEADER - sockets - sprite_bytes)
        return false;
    GameHeldWeapons held = {.sockets = packet + HEADER, .poses = (uint8_t)(sockets / SOCKET_BYTES_PER_POSE)};
    const uint8_t *sprites = held.sockets + sockets;
    if (!game_sprites_open(sprites, sprite_bytes, &held.sprites) || held.sprites.count != MATCH_WEAPONS * 8 ||
        !game_sprite_dimensions_open(sprites + sprite_bytes, dimensions_bytes, &held.sprites, &held.dimensions) ||
        !game_sprite_remap(&held.sprites, palette, colors, held.remap)) return false;
    for (unsigned i = 0; i < sockets; i += 4) {
        int32_t value = signed_word(held.sockets + i);
        if (value < -2 * 65536 || value > 2 * 65536) return false;
    }
    for (unsigned weapon = 0; weapon < MATCH_WEAPONS; ++weapon) {
        for (unsigned angle = 0; angle < 8; ++angle) {
            GameSprite sprite;
            if (!game_sprite_find(&held.sprites, GAME_SPRITE_WEAPON, weapon, angle, &sprite) ||
                sprite.width != 24 || sprite.height != 18) return false;
        }
    }
    *out = held;
    return true;
}

bool game_held_weapon_anchor(const GameHeldWeapons *held, const ViewCamera *actor,
                             const int32_t feet[3], unsigned stance, unsigned sample, int32_t out[3])
{
    if (!held->sockets || stance >= held->poses || sample >= SAMPLES) return false;
    const uint8_t *socket = held->sockets + (stance * SAMPLES + sample) * 12;
    int32_t forward = signed_word(socket), left = signed_word(socket + 4);
    int64_t right_x = actor->basis[0], right_y = actor->basis[1];
    out[0] = feet[0] + (int32_t)((-right_y * forward - right_x * left) / (INT64_C(1) << 30));
    out[1] = feet[1] + (int32_t)((right_x * forward - right_y * left) / (INT64_C(1) << 30));
    out[2] = feet[2] + signed_word(socket + 8);
    return true;
}
