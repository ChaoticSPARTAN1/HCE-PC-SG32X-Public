#include "bank_window.h"
#include "scene-config.h"

#if GAME_BANKED
#include "banks.h"
#include "game_audio.h"

static GameBankSwitch mapper;
static bool mapper_failed;

const uint8_t *game_bank_window(unsigned page)
{
    const GameBankBus bus = {
        (volatile uint16_t *)0x20004020u, (volatile const uint16_t *)0x20004006u,
        (volatile uint8_t *)0xfffffe92u, (const uint8_t *)0x22380000u, 262144
    };
    const GameBankHooks hooks = {game_audio_service_park, game_audio_service_resume, 0};
    const uint8_t *window;
    if (game_bank_select(&mapper, &bus, &hooks, page, &window) != GAME_BANK_OK) {
        mapper_failed = true;
        return 0;
    }
    return window;
}

bool game_bank_faulted(void) { return mapper_failed; }
#if GAME_STREAM
void game_bank_after_map_transfer(void)
{
    /* All old cache lines and any remembered bank mapping refer to replaced data. */
    volatile uint8_t *cache = (volatile uint8_t *)0xfffffe92u;
    *cache = (uint8_t)((*cache & 0xcfu) | 0x10u);
    mapper.valid = 0;
}

void game_bank_map_transfer_fault(void)
{
    mapper.valid = 0;
    mapper.faulted = true;
    mapper_failed = true;
}
#endif
#else
const uint8_t *game_bank_window(unsigned page) { (void)page; return 0; }
bool game_bank_faulted(void) { return false; }
#endif

const uint8_t *game_asset_access(GameSlice slice)
{
#if GAME_BANKED && GAME_STREAM
    if (mapper.faulted) return 0;
#endif
    if (!slice.page) return slice.data;
    const uint8_t *window = game_bank_window(slice.page);
    return window ? window + ((uintptr_t)slice.data & (GAME_WINDOW_BYTES - 1)) : 0;
}
