#include "needler_ammo.h"
#include "match.h"

enum { HEADER = 12, ENTRY = 12, MAX_BYTES = 131072u };

static unsigned half(const uint8_t *data)
{
    return data[0] * 256u + data[1];
}

static uint32_t word(const uint8_t *data)
{
    return (uint32_t)half(data) << 16 | half(data + 2);
}

static bool open_ammo(const uint8_t *data, uint32_t bytes, const GameSpriteBank *bank, NeedlerAmmo *out)
{
    if (bytes < HEADER || bytes > MAX_BYTES || word(data + 4) != bytes) return false;
    uint32_t magic = word(data);
    bool emissive = magic == UINT32_C(0x4e4c5232);
    if (!emissive && magic != UINT32_C(0x4e4c5231)) return false;
    if (emissive && half(bank->data + bank->directory - 2) != NEEDLER_PINK_RGB555) return false;
    unsigned count = word(data + 8);
    if (!count || count > 19 || count * ENTRY > bytes - HEADER) return false;
    uint32_t offset = HEADER + count * ENTRY;
    for (unsigned i = 0; i < count; ++i) {
        const uint8_t *row = data + HEADER + i * ENTRY;
        unsigned area = (unsigned)row[3] * row[4];
        GameSprite base;
        if ((i && row[0] <= row[-ENTRY]) || !area || area > NEEDLER_PATCH_MAX ||
            (unsigned)row[1] + row[3] > NEEDLER_WIDTH ||
            (unsigned)row[2] + row[4] > NEEDLER_HEIGHT ||
            row[5] || row[6] || row[7] || word(row + 8) != offset ||
            !game_sprite_find(bank, GAME_SPRITE_WEAPON, MATCH_WEAPON_NEEDLER, row[0], &base) ||
            base.width != NEEDLER_WIDTH || base.height != NEEDLER_HEIGHT) return false;
        for (unsigned frame = 0; frame <= NEEDLER_ROUNDS; ++frame) {
            if (bytes - offset < 2u) return false;
            unsigned length = half(data + offset);
            offset += 2u;
            if (length > bytes - offset) return false;
            uint32_t end = offset + length;
            unsigned cursor = 0;
            while (offset < end) {
                if (end - offset < 2u) return false;
                unsigned skip = data[offset++], size = data[offset++];
                if ((!size && skip != 255u) || size > end - offset || skip + size > area - cursor) return false;
                for (unsigned k = 0; k < size; ++k)
                    if (data[offset + k] >= bank->colors) return false;
                cursor += skip + size;
                offset += size;
            }
        }
    }
    if (offset != bytes) return false;
    *out = (NeedlerAmmo){data, count, emissive ? (uint8_t)(bank->colors - 1) : 0};
    return true;
}

bool first_person_open(const uint8_t *data, uint32_t bytes, GameSpriteBank *bank, NeedlerAmmo *ammo)
{
    if (!data || !bank || !ammo || bytes < HEADER) return false;
    uint32_t base = word(data + 8);
    if (base > bytes || !game_sprites_open(data, base, bank)) return false;
    *ammo = (NeedlerAmmo){0};
    return base == bytes || open_ammo(data + base, bytes - base, bank, ammo);
}

bool needler_ammo_patch(const NeedlerAmmo *ammo, NeedlerView *view, unsigned pose, unsigned rounds,
                        GameSprite *patch, unsigned *out_x, unsigned *out_y)
{
    if (!ammo->data) return false;
    const uint8_t *row = ammo->data + HEADER;
    unsigned i = 0;
    while (i < ammo->count && row[0] < pose) { ++i; row += ENTRY; }
    if (i == ammo->count || row[0] != pose) return false;
    if (rounds > NEEDLER_ROUNDS) rounds = NEEDLER_ROUNDS;
    if (!view->valid || view->pose != pose || view->rounds != rounds) {
        unsigned width = row[3], height = row[4];
        unsigned area = width * height;
        for (unsigned k = 0; k < area; ++k) view->pixels[k] = 0;
        const uint8_t *data = ammo->data + word(row + 8);
        for (unsigned frame = 0; frame <= rounds; ++frame) {
            unsigned length = half(data), cursor = 0;
            data += 2;
            const uint8_t *end = data + length;
            while (data < end) {
                cursor += *data++;
                unsigned size = *data++;
                while (size--) view->pixels[cursor++] = *data++;
            }
        }
        view->x = row[1];
        view->y = row[2];
        view->width = (uint8_t)width;
        view->height = (uint8_t)height;
        view->pose = (uint8_t)pose;
        view->rounds = (uint8_t)rounds;
        view->valid = 1;
    }
    *patch = (GameSprite){view->pixels, view->width, view->height, 0};
    *out_x = view->x;
    *out_y = view->y;
    return true;
}
