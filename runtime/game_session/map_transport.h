#ifndef GAME_MAP_TRANSPORT_H
#define GAME_MAP_TRANSPORT_H

#include "map_stream.h"
#include "timer.h"

/* Success requires a completed transfer and confirmed bus release. On failure,
   the requested bytes are invalid. An unconfirmed release of our own request
   makes subsequent cartridge window and asset access fail until reset. */
bool game_map_transport_index(GameMapIndex *out, BenchTimer *timer, uint32_t ticks_per_second);
bool game_map_transport_previews(uint32_t expected_crc, BenchTimer *timer, uint32_t ticks_per_second);
enum { GAME_MAP_IO_ERROR = 23, GAME_MAP_INVALID = 24 };
/* Returns zero after the full overlay and its executable parser have been verified. */
unsigned game_map_transport_open(const GameMapIndex *index, unsigned map, const uint8_t *rom,
                                 BenchTimer *timer, uint32_t ticks_per_second, GameCartridge *out);

#endif
