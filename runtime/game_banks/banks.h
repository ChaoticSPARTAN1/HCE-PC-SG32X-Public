#ifndef GAME_BANKS_H
#define GAME_BANKS_H

#include <stdint.h>

#define GAME_BANK_PAGE_BYTES UINT32_C(524288)
#define GAME_BANK_FIRST_PAGE 7u
#define GAME_BANK_PAGE_COUNT 32u

typedef enum {
    GAME_BANK_OK, GAME_BANK_INVALID, GAME_BANK_BUSY, GAME_BANK_TIMEOUT, GAME_BANK_MAPPER_FAULT
} GameBankStatus;

typedef struct {
    volatile uint16_t *comm;
    volatile const uint16_t *dreq;
    volatile uint8_t *cache_control;
    const uint8_t *window;
    uint32_t poll_budget;
} GameBankBus;

typedef struct {
    int (*park)(void *context);
    void (*resume)(void *context);
    void *context;
} GameBankHooks;

typedef struct {
    uint8_t page;
    uint8_t sequence;
    uint8_t valid;
    uint8_t faulted;
} GameBankSwitch;

typedef struct {
    const uint8_t *data;
    uint32_t bytes, faces, size, palette, palette_offset, chart_bytes;
    uint8_t has_masked;
} GameBankTextures;

typedef struct {
    uint32_t offset;
    uint8_t page, flat_index, masked, present;
} GameBankChart;

/* Zero-initialize switch state. Run from SDRAM and keep independent ROM readers
 * parked during each change. Hooks must be paired. Resume may start readers of
 * fixed slots only. A failed transaction latches a fault and leaves readers parked.
 * The returned cache-through pointer expires on the next page selection. */
GameBankStatus game_bank_select(GameBankSwitch *state, const GameBankBus *bus,
                                const GameBankHooks *hooks, unsigned page,
                                const uint8_t **window);

/* Purge SH-2 L1 cache via a cache-through (0x26xxxxxx) trampoline per Hitachi
 * SH7604 Hardware Manual section 8.5 (CCR writes must not fetch from cached space). */
void game_bank_purge_cache(volatile uint8_t *ccr);
void game_bank_purge_sh2(void);

/* BTX1 metadata in fixed slots. Source chart bytes start on physical page 7. */
int game_banked_textures_open(const uint8_t *data, uint32_t bytes, uint32_t rom_bytes,
                              uint32_t faces, GameBankTextures *out);
int game_banked_texture_palette(const GameBankTextures *textures, unsigned index, uint16_t *out);
int game_banked_texture_face(const GameBankTextures *textures, unsigned face, unsigned mode,
                             GameBankChart *out);

#endif
