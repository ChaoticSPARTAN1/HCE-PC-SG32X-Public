#include "cartridge.h"

static uint32_t read_be32(const uint8_t *p)
{
    return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 |
           (uint32_t)p[2] << 8 | p[3];
}

bool game_cartridge_open(const uint8_t *rom, uint32_t bytes, GameCartridge *out)
{
    GameCartridge cartridge = {0};
    uint32_t count, end = GAME_DATA_OFFSET, version;
    const uint8_t *directory;
    if (!rom || !out || bytes < GAME_DATA_OFFSET || bytes > GAME_BANKED_ROM_LIMIT)
        return false;
    directory = rom + GAME_DIRECTORY_OFFSET;
    version = read_be32(directory + 4);
    if (read_be32(directory) != UINT32_C(0x47435031) || read_be32(directory + 8) != bytes ||
        (version != 1 && version != 2) || (version == 1 && bytes > GAME_ROM_LIMIT) ||
        (version == 2 && (bytes < GAME_ROM_LIMIT || (bytes & (GAME_WINDOW_BYTES - 1)))))
        return false;
    cartridge.map_id = read_be32(directory + 12);
    count = read_be32(directory + 16);
    if (cartridge.map_id >= GAME_MAP_COUNT || !count || count >= GAME_ASSET_COUNT)
        return false;
    for (uint32_t i = 0; i < count; ++i) {
        const uint8_t *entry = directory + 20 + i * 12;
        uint32_t id = read_be32(entry);
        uint32_t kind = id & UINT32_C(0x7fffffff);
        bool far = (id >> 31) != 0;
        uint32_t offset = read_be32(entry + 4);
        uint32_t length = read_be32(entry + 8);
        if (!kind || kind >= GAME_ASSET_COUNT || cartridge.assets[kind].data ||
            (offset & 3) || offset > bytes || !length ||
            length > bytes - offset)
            return false;
        if (kind == GAME_HELD_WEAPONS && offset < GAME_DATA_OFFSET) {
            uint32_t program_bytes = read_be32(rom + 0x3dc);
            if (i || far || offset < GAME_HELD_WEAPONS_OFFSET || offset >= GAME_DIRECTORY_OFFSET ||
                length > GAME_DIRECTORY_OFFSET - offset ||
                (offset != GAME_HELD_WEAPONS_OFFSET && offset != ((GAME_DIRECTORY_OFFSET - length) & ~3u)) ||
                !program_bytes || program_bytes > offset - GAME_PROGRAM_OFFSET) return false;
            cartridge.assets[kind] = (GameSlice){rom + offset, length, 0};
            continue;
        }
        if (kind == GAME_ACTOR_DIMENSIONS && offset < GAME_DATA_OFFSET) {
            const uint8_t *held = cartridge.assets[GAME_HELD_WEAPONS].data;
            if (i != 1 || far || !held || held >= rom + GAME_DIRECTORY_OFFSET ||
                offset < GAME_HELD_WEAPONS_OFFSET) return false;
            uint32_t held_offset = (uint32_t)(held - rom);
            uint32_t program_bytes = read_be32(rom + 0x3dc);
            if (length > held_offset || offset != ((held_offset - length) & ~3u) ||
                !program_bytes || program_bytes > offset - GAME_PROGRAM_OFFSET) return false;
            cartridge.assets[kind] = (GameSlice){rom + offset, length, 0};
            continue;
        }
        if (offset < end) return false;
        if (far && (version != 2 || (kind != GAME_SPRITES && kind != GAME_FIRST_PERSON &&
                                     kind != GAME_MENU_RING && kind != GAME_MUZZLE_FX && kind != GAME_ACTOR_SPRITES) ||
                    offset < GAME_FIXED_BYTES ||
                    length > GAME_WINDOW_BYTES - (offset & (GAME_WINDOW_BYTES - 1))))
            return false;
        if (!far && version == 2 && offset + length > GAME_FIXED_BYTES) return false;
        uint32_t address = far ? GAME_FIXED_BYTES + (offset & (GAME_WINDOW_BYTES - 1)) : offset;
        cartridge.assets[kind] = (GameSlice){rom + address, length,
                                           far ? (uint8_t)(offset / GAME_WINDOW_BYTES) : 0};
        end = offset + length;
    }
    if (!cartridge.assets[GAME_WORLD].data || !cartridge.assets[GAME_HIERARCHY].data ||
        !cartridge.assets[GAME_COLLISION].data || !cartridge.assets[GAME_SPAWNS].data)
        return false;
    *out = cartridge;
    return true;
}
