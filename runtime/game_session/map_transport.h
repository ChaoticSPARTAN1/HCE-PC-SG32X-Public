#ifndef GAME_MAP_TRANSPORT_H
#define GAME_MAP_TRANSPORT_H

#include "map_stream.h"
#include "timer.h"

/* Success requires a completed transfer and confirmed bus release. On failure,
   the requested bytes are invalid. An unconfirmed release of our own request
   makes subsequent cartridge window and asset access fail until reset. */
bool game_map_transport_index(GameMapIndex *out, BenchTimer *timer, uint32_t ticks_per_second);
bool game_map_transport_load(unsigned map, GameMapExtent extent, BenchTimer *timer,
                             uint32_t ticks_per_second, uint32_t *bytes, uint32_t *crc32);

#endif
