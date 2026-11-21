#include "map_stream.h"

static uint32_t read_be32(const uint8_t *p)
{
    return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3];
}

static bool map_bytes_valid(uint32_t bytes, uint32_t end)
{
    return bytes >= GAME_ROM_LIMIT - GAME_DIRECTORY_OFFSET &&
           bytes <= end - GAME_DIRECTORY_OFFSET &&
           !((bytes + GAME_DIRECTORY_OFFSET) & (GAME_WINDOW_BYTES - 1));
}

bool game_map_index_open(const uint8_t *header, uint32_t header_bytes, uint32_t file_bytes,
                         GameMapIndex *out)
{
    enum { HEADER_BYTES = 16, ENTRY_BYTES = 16 };
    if (!header || !out || header_bytes != GAME_MAP_INDEX_BYTES || file_bytes < header_bytes ||
        read_be32(header) != 0x48585031u || read_be32(header + 4) != 1 ||
        read_be32(header + 8) != GAME_MAP_COUNT || read_be32(header + 12) != file_bytes)
        return false;

    GameMapIndex index;
    uint32_t next = header_bytes;
    for (unsigned map = 0; map < GAME_MAP_COUNT; ++map) {
        const uint8_t *entry = header + HEADER_BYTES + map * ENTRY_BYTES;
        uint32_t offset = read_be32(entry + 4);
        uint32_t bytes = read_be32(entry + 8);
        if (read_be32(entry) != map || offset != next || !map_bytes_valid(bytes, GAME_BANKED_ROM_LIMIT) ||
            bytes > file_bytes - next)
            return false;
        index.maps[map] = (GameMapExtent){offset, bytes, read_be32(entry + 12)};
        next += bytes;
    }
    if (next != file_bytes) return false;
    for (unsigned i = HEADER_BYTES + GAME_MAP_COUNT * ENTRY_BYTES; i < header_bytes; ++i)
        if (header[i]) return false;
    index.preview_crc32 = 0;
    *out = index;
    return true;
}

bool game_map_pack_open(const uint8_t *header, GameMapIndex *out)
{
    enum { HEADER_BYTES = 20, ENTRY_BYTES = 16 };
    if (!header || !out || read_be32(header) != 0x48585032u ||
        read_be32(header + 4) != 2 || read_be32(header + 8) != GAME_MAP_COUNT)
        return false;
    uint32_t total = read_be32(header + 12);
    GameMapIndex index;
    index.preview_crc32 = read_be32(header + 16);
    uint32_t next = GAME_MAP_PREVIEW_OFFSET + GAME_MAP_PREVIEW_TRANSFER;
    for (unsigned map = 0; map < GAME_MAP_COUNT; ++map) {
        const uint8_t *entry = header + HEADER_BYTES + map * ENTRY_BYTES;
        uint32_t offset = read_be32(entry + 4);
        uint32_t bytes = read_be32(entry + 8);
        if (read_be32(entry) != map || offset != next || next > total ||
            !map_bytes_valid(bytes, GAME_STREAM_DATA_END) || bytes > total - next)
            return false;
        index.maps[map] = (GameMapExtent){offset, bytes, read_be32(entry + 12)};
        next += bytes;
    }
    if (next != total) return false;
    for (unsigned i = HEADER_BYTES + GAME_MAP_COUNT * ENTRY_BYTES; i < GAME_MAP_INDEX_BYTES; ++i)
        if (header[i]) return false;
    *out = index;
    return true;
}

bool game_map_stream_open(const GameMapIndex *index, unsigned map, const uint8_t *rom,
                          uint32_t loaded_bytes, uint32_t crc32, GameCartridge *out)
{
    if (!index || !out || map >= GAME_MAP_COUNT || !rom || !map_bytes_valid(loaded_bytes, GAME_BANKED_ROM_LIMIT) ||
        index->maps[map].bytes != loaded_bytes || index->maps[map].crc32 != crc32 ||
        read_be32(rom + GAME_DIRECTORY_OFFSET + 4) != 2)
        return false;

    GameCartridge candidate;
    if (!game_cartridge_open(rom, GAME_DIRECTORY_OFFSET + loaded_bytes, &candidate) ||
        candidate.map_id != map)
        return false;
    *out = candidate;
    return true;
}
