#include <stdint.h>
#ifdef BANK_RUNTIME_SERVICE
#include "banks.h"
#endif

#define COMM ((volatile uint16_t *)UINT32_C(0x20004020))
#define CACHE_CONTROL (*(volatile uint8_t *)UINT32_C(0xfffffe92))
#define UNCACHED_WINDOW ((volatile const uint8_t *)UINT32_C(0x22380000))
#define CACHED_WINDOW ((volatile const uint8_t *)UINT32_C(0x02380000))
#define SH2_DREQ (*(volatile const uint16_t *)UINT32_C(0x20004006))
#define SLAVE_PARKED (*(volatile const uint16_t *)UINT32_C(0x2603a800))
#define VDP_MODE (*(volatile uint16_t *)UINT32_C(0x20004100))

static const uint8_t pages[] = {7, 8, 9, 17, 27, 8, 7};
static const uint32_t offsets[] = {0, 1, 2, 0x1ffe, 0x1fff, 0x20001, 0x7fffc, 0x7ffff};

#ifndef BANK_RUNTIME_SERVICE
static int wait_for(unsigned index, uint16_t value)
{
    unsigned limit = 3000000;
    while (limit--)
        if (COMM[index] == value)
            return 1;
    return 0;
}
#else
typedef struct {
    unsigned parked, parks, resumes;
} ParkProbe;

static int park(void *context)
{
    ParkProbe *state = context;
    if (state->parked || SLAVE_PARKED != 0x5350)
        return 0;
    state->parked = 1;
    ++state->parks;
    return 1;
}

static void resume(void *context)
{
    ParkProbe *state = context;
    if (state->parked) {
        state->parked = 0;
        ++state->resumes;
    }
}
#endif

static uint8_t expected(unsigned page, uint32_t offset)
{
    return (uint8_t)(page * 37u + offset * 13u + (offset >> 8) * 7u + (offset >> 16) * 23u);
}

static void publish(uint16_t status, uint32_t result)
{
#ifndef BANK_RUNTIME_SERVICE
    COMM[4] = (uint16_t)(result >> 16);
    COMM[5] = (uint16_t)result;
#else
    (void)result;
#endif
    COMM[7] = status;
}

void banking_main(void)
{
    uint32_t signature = UINT32_C(0x6b71a3c5);
#ifdef BANK_RUNTIME_SERVICE
    const GameBankBus bus = {COMM, &SH2_DREQ, &CACHE_CONTROL, (const uint8_t *)UNCACHED_WINDOW, 3000000};
    ParkProbe park_probe = {0, 0, 0};
    const GameBankHooks hooks = {park, resume, &park_probe};
    GameBankSwitch selector = {0, 0, 0, 0};
    unsigned budget = 3000000;
    VDP_MODE = 1;
    COMM[4] = 0x0306;
    COMM[7] = 0x1357;
    while (budget-- && SLAVE_PARKED != 0x5350) { }
    if (SLAVE_PARKED != 0x5350) {
        publish(UINT16_C(0xe002), 0);
        return;
    }
#else
    if (!wait_for(6, UINT16_C(0x5350))) {
        publish(UINT16_C(0xe001), 0);
        return;
    }
#endif
    CACHE_CONTROL = 0x11;
    for (unsigned step = 0; step < sizeof(pages); ++step) {
        unsigned page = pages[step];
        uint16_t request = (uint16_t)(step + 1);
#ifdef BANK_RUNTIME_SERVICE
        const uint8_t *selected = 0;
        if (game_bank_select(&selector, &bus, &hooks, page, &selected) != GAME_BANK_OK ||
            selected != bus.window || COMM[4] != 0x0306 || (SH2_DREQ & 1) ||
            park_probe.parked || park_probe.parks != request || park_probe.resumes != request) {
            publish((uint16_t)(0xe400u | request), 0);
            return;
        }
#else
        /* The slave is parked in SDRAM and no SH2 reads the window before ACK. */
        COMM[1] = (uint16_t)page;
        COMM[0] = request;
        if (!wait_for(2, request)) {
            publish((uint16_t)(0xe100u | request), 0);
            return;
        }
        if (COMM[3] != 2 || (SH2_DREQ & 1)) {
            publish((uint16_t)(0xe200u | request), COMM[3]);
            return;
        }
        /* Purge cached ROM aliases before using a newly mapped window. */
        CACHE_CONTROL = 0x11;
#endif
        for (unsigned probe = 0; probe < sizeof(offsets) / sizeof(offsets[0]); ++probe) {
            uint32_t offset = offsets[probe];
            uint8_t reference = expected(page, offset);
            uint8_t through = UNCACHED_WINDOW[offset];
            uint8_t cached = CACHED_WINDOW[offset];
            if (through != reference || cached != reference) {
                publish((uint16_t)(0xe300u | request),
                        ((uint32_t)probe << 24) | ((uint32_t)reference << 16) |
                        ((uint32_t)through << 8) | cached);
                return;
            }
            signature = (signature << 5) | (signature >> 27);
            signature ^= (uint32_t)through | (page << 8);
        }
#ifndef BANK_RUNTIME_SERVICE
        publish((uint16_t)(0x9000u | request), signature);
#endif
    }
#ifdef BANK_RUNTIME_SERVICE
    publish(signature == UINT32_C(3659159999) ? UINT16_C(0x9007) : UINT16_C(0xe500), signature);
#endif
}
