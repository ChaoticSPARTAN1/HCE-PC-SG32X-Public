#ifndef GAME_BANK_WINDOW_H
#define GAME_BANK_WINDOW_H

#include "cartridge.h"

/* A far pointer is borrowed until the next bank request or cartridge transfer. */
const uint8_t *game_bank_window(unsigned page);
const uint8_t *game_asset_access(GameSlice slice);
bool game_bank_faulted(void);
#if GAME_STREAM
void game_bank_after_map_transfer(void);
void game_bank_map_transfer_fault(void);
#endif

#endif
