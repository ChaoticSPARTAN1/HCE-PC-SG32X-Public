#ifndef GAME_MAP_STREAM_H
#define GAME_MAP_STREAM_H

#include "cartridge.h"

enum { GAME_MAP_INDEX_BYTES = 512, GAME_MAP_PREVIEW_OFFSET = 512,
       GAME_MAP_PREVIEW_TRANSFER = 0x1f200 };

typedef struct {
    uint32_t offset;
    uint32_t bytes;
    uint32_t crc32;
} GameMapExtent;

typedef struct {
    GameMapExtent maps[GAME_MAP_COUNT];
    uint32_t preview_crc32;
} GameMapIndex;

/* The index occupies the first sector of the pack. All map payloads follow it
   contiguously in registry order and begin at GAME_DIRECTORY_OFFSET in PSRAM. */
bool game_map_index_open(const uint8_t *header, uint32_t header_bytes, uint32_t file_bytes,
                         GameMapIndex *out);
/* Open the physical sidecar layout with its resident bank 30 preview catalog. */
bool game_map_pack_open(const uint8_t *header, GameMapIndex *out);

/* Call after the transport reports its readback length and checksum. The
   cartridge reader validates the directory before the runtime binds assets. */
bool game_map_stream_open(const GameMapIndex *index, unsigned map, const uint8_t *rom,
                          uint32_t loaded_bytes, uint32_t crc32, GameCartridge *out);

#endif
