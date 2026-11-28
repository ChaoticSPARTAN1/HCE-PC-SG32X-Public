#include "banks.h"

#define BANK_PENDING UINT16_C(0x8000)
#define BANK_ACK_ERROR UINT16_C(0x4000)
#define BTX1 UINT32_C(0x42545831)
#define FACE_BYTES 6u

#ifdef __sh__
static __attribute__((noinline)) void raw_purge_ccr(volatile uint8_t *ccr)
{
    /* A PWM refill with the cache disabled can outlast its interrupt period
       and repeatedly preempt the code that would re-enable the cache. */
    uint32_t saved_sr;
    __asm__ volatile("stc sr,%0\n\tldc %1,sr"
                     : "=&r"(saved_sr) : "r"(UINT32_C(0xf0)) : "memory", "t");
    uint8_t saved = (uint8_t)(*ccr & 0xcfu);
    *ccr = (uint8_t)(saved & ~0x01u);
    *ccr = (uint8_t)((saved & ~0x01u) | 0x10u);
    *ccr = saved;
    __asm__ volatile("nop\n\tnop\n\tnop\n\tnop\n\tldc %0,sr"
                     :: "r"(saved_sr) : "memory", "t");
}
#endif

void game_bank_purge_cache(volatile uint8_t *ccr)
{
#ifdef __sh__
    void (*uncached)(volatile uint8_t *) =
        (void (*)(volatile uint8_t *))((uintptr_t)raw_purge_ccr | UINT32_C(0x20000000));
    uncached(ccr);
#else
    *ccr = (uint8_t)((*ccr & 0xcfu) | 0x10u);
#endif
}

void game_bank_purge_sh2(void)
{
#ifdef __sh__
    game_bank_purge_cache((volatile uint8_t *)0xfffffe92u);
#endif
}

static uint16_t halfword(const uint8_t *p)
{
    return (uint16_t)((unsigned)p[0] << 8 | p[1]);
}

static uint32_t word(const uint8_t *p)
{
    return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3];
}

static int pad_code(unsigned mode)
{
    if (mode == 0 || mode == 3 || mode == 6)
        return (int)(mode / 3);
    return -1;
}

static int wait_released(const GameBankBus *bus)
{
    uint32_t left = bus->poll_budget;
    while (left--) {
        if (!(bus->comm[0] & 1) && !(bus->comm[6] & BANK_PENDING))
            return 1;
    }
    return 0;
}

GameBankStatus game_bank_select(GameBankSwitch *state, const GameBankBus *bus,
                                const GameBankHooks *hooks, unsigned page,
                                const uint8_t **window)
{
    uint16_t saved, request, ack = 0;
    uint32_t left;
    int port0, port1;
    if (!state || !bus || !bus->comm || !bus->dreq || !bus->cache_control || !bus->window ||
        !bus->poll_budget || !window || page < GAME_BANK_FIRST_PAGE || page >= GAME_BANK_PAGE_COUNT ||
        (hooks && (!hooks->park || !hooks->resume)))
        return GAME_BANK_INVALID;
    if (state->faulted)
        return GAME_BANK_MAPPER_FAULT;
    if (state->valid && state->page == page) {
        *window = bus->window;
        return GAME_BANK_OK;
    }
    saved = bus->comm[4];
    if (saved & BANK_PENDING)
        return GAME_BANK_BUSY;
    port0 = pad_code(saved >> 8);
    port1 = pad_code(saved & 255);
    if (port0 < 0 || port1 < 0)
        return GAME_BANK_INVALID;
    if (hooks && !hooks->park(hooks->context))
        return GAME_BANK_BUSY;
    if (!wait_released(bus)) {
        state->faulted = 1;
        return GAME_BANK_TIMEOUT;
    }

    state->sequence = (uint8_t)((state->sequence + 1) & 31);
    request = (uint16_t)(BANK_PENDING | ((unsigned)state->sequence << 9) |
                         ((unsigned)(port0 * 3 + port1) << 5) | page);
    bus->comm[4] = request;
    left = bus->poll_budget;
    while (left--) {
        ack = bus->comm[6];
        if (ack == request || ack == (request | BANK_ACK_ERROR))
            break;
    }
    bus->comm[4] = saved;
    if (!wait_released(bus) || (ack != request && ack != (request | BANK_ACK_ERROR))) {
        state->faulted = 1;
        state->valid = 0;
        return GAME_BANK_TIMEOUT;
    }
    if (ack != request || (*bus->dreq & 1)) {
        state->faulted = 1;
        state->valid = 0;
        return GAME_BANK_MAPPER_FAULT;
    }

    /* Preserve cache policy bits while purging aliases of the old mapping. */
    game_bank_purge_cache(bus->cache_control);
    state->page = (uint8_t)page;
    state->valid = 1;
    *window = bus->window;
    if (hooks)
        hooks->resume(hooks->context);
    return GAME_BANK_OK;
}

static int ordinal_valid(const GameBankTextures *t, uint16_t ordinal)
{
    return ordinal == UINT16_MAX || (uint32_t)(ordinal + 1u) * t->size * t->size <= t->chart_bytes;
}

int game_banked_textures_open(const uint8_t *data, uint32_t bytes, uint32_t rom_bytes,
                              uint32_t faces, GameBankTextures *out)
{
    GameBankTextures textures;
    uint32_t fixed_bytes = GAME_BANK_FIRST_PAGE * GAME_BANK_PAGE_BYTES;
    uint8_t has_masked = 0;
    if (!data || !out || bytes < 64 || rom_bytes < fixed_bytes ||
        rom_bytes > GAME_BANK_PAGE_COUNT * GAME_BANK_PAGE_BYTES ||
        (rom_bytes & (GAME_BANK_PAGE_BYTES - 1)) || word(data) != BTX1 ||
        word(data + 4) != 1 || word(data + 8) != bytes)
        return 0;
    textures.data = data;
    textures.bytes = bytes;
    textures.faces = word(data + 12);
    textures.size = word(data + 16);
    textures.palette = word(data + 20);
    textures.palette_offset = word(data + 28);
    textures.chart_bytes = word(data + 36);
    if (!textures.faces || textures.faces != faces || textures.faces > (bytes - 64) / FACE_BYTES ||
        (textures.size != 16 && textures.size != 32) || !textures.palette || textures.palette > 252 ||
        word(data + 24) != 64 || textures.palette_offset != 64 + faces * FACE_BYTES ||
        textures.palette * 2 > bytes - textures.palette_offset || word(data + 32) != bytes ||
        textures.chart_bytes > rom_bytes - fixed_bytes ||
        (textures.chart_bytes & (textures.size * textures.size - 1)) ||
        word(data + 40) != GAME_BANK_FIRST_PAGE || word(data + 44) != GAME_BANK_PAGE_BYTES)
        return 0;
    for (unsigned i = 48; i < 64; i += 4)
        if (word(data + i))
            return 0;
    for (uint32_t i = 0; i < faces; ++i) {
        const uint8_t *row = data + 64 + i * FACE_BYTES;
        if (row[0] > 1 || row[1] >= textures.palette ||
            !ordinal_valid(&textures, halfword(row + 2)) || !ordinal_valid(&textures, halfword(row + 4)))
            return 0;
        if (row[0] & 1u)
            has_masked = 1;
    }
    textures.has_masked = has_masked;
    *out = textures;
    return 1;
}

int game_banked_texture_palette(const GameBankTextures *textures, unsigned index, uint16_t *out)
{
    const uint8_t *p;
    if (!textures || !out || index >= textures->palette)
        return 0;
    p = textures->data + textures->palette_offset + 2 * index;
    *out = halfword(p);
    return 1;
}

int game_banked_texture_face(const GameBankTextures *textures, unsigned face, unsigned mode,
                             GameBankChart *out)
{
    const uint8_t *row;
    GameBankChart chart = {0, 0, 0, 0, 0};
    if (!textures || !out || face >= textures->faces || mode > 2)
        return 0;
    row = textures->data + 64 + face * FACE_BYTES;
    chart.flat_index = row[1];
    chart.masked = row[0];
    if (mode) {
        uint16_t ordinal = halfword(row + 2 * mode);
        if (ordinal != UINT16_MAX) {
            uint32_t offset = (uint32_t)ordinal * textures->size * textures->size;
            chart.page = (uint8_t)(GAME_BANK_FIRST_PAGE + (offset >> 19));
            chart.offset = offset & (GAME_BANK_PAGE_BYTES - 1);
            chart.present = 1;
        }
    }
    *out = chart;
    return 1;
}
