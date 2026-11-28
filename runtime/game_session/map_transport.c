#include "scene-config.h"

#if GAME_STREAM
#include "bank_window.h"
#include "map_previews.h"
#include "map_transport.h"

enum { MAP_REQUEST = 0xc000, MAP_ACK = 0xa000,
       MAP_INDEX = 1, MAP_PREVIEWS = 2, MAP_OVERLAY = 3,
       MAP_PREVIEW_SCRATCH = 0x20000 };

static volatile uint16_t *const map_comm = (volatile uint16_t *)0x20004020u;
static volatile const uint16_t *const dreq = (volatile const uint16_t *)0x20004006u;
static const uint8_t *const map_rom = (const uint8_t *)0x22000000u;

static bool wait_host(BenchTimer *timer, uint32_t budget)
{
    uint32_t start = timer->ticks;
    do {
        if (!(map_comm[0] & 1) && !(map_comm[6] & 0x8000u) && !(*dreq & 1))
            return true;
        bench_timer_poll(timer);
    } while (timer->ticks - start < budget);
    return false;
}

static bool release_host(uint16_t pad_modes, bool dispatched, BenchTimer *timer, uint32_t rate)
{
    map_comm[4] = pad_modes;
    if (!wait_host(timer, rate)) {
        game_bank_map_transfer_fault();
        return false;
    }
    /* Even an error can leave a partially overwritten cartridge range. */
    if (dispatched) game_bank_after_map_transfer();
    return true;
}

static bool transfer(unsigned op, uint32_t offset, uint32_t bytes, BenchTimer *timer, uint32_t rate)
{
    uint16_t pad_modes = map_comm[4];
    bench_timer_poll(timer);
    if (!rate || rate > UINT32_MAX / 15u || game_bank_faulted() ||
        (pad_modes & 0x8000u) || !wait_host(timer, 15u * rate))
        return false;
    /* Acquire the host service before borrowing its published pad registers. */
    uint32_t start = timer->ticks;
    map_comm[4] = (uint16_t)(MAP_REQUEST | op);
    while (map_comm[6] != (MAP_ACK | 0x0800u)) {
        bench_timer_poll(timer);
        if (timer->ticks - start >= rate) {
            release_host(pad_modes, false, timer, rate);
            return false;
        }
    }
    map_comm[1] = (uint16_t)(offset >> 16);
    map_comm[2] = (uint16_t)offset;
    map_comm[3] = (uint16_t)(bytes >> 16);
    map_comm[5] = (uint16_t)bytes;
    start = timer->ticks;
    map_comm[4] = (uint16_t)(MAP_REQUEST | 0x0100u | op);
    uint16_t status;
    do {
        status = map_comm[6];
        if ((status & 0xf800u) == MAP_ACK) break;
        bench_timer_poll(timer);
    } while (timer->ticks - start < 15u * rate);
    return release_host(pad_modes, true, timer, rate) && status == MAP_ACK;
}

static uint32_t crc_byte(uint32_t crc, uint32_t value, const uint32_t *table)
{
    return (crc >> 8) ^ table[(uint8_t)(crc ^ value)];
}

static uint32_t crc_word(uint32_t crc, const uint8_t *data, const uint32_t *table)
{
    uint32_t word;
    __builtin_memcpy(&word, __builtin_assume_aligned(data, 4), sizeof word);
#if __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__
    word = __builtin_bswap32(word);
#endif
    crc = crc_byte(crc, word >> 24, table);
    crc = crc_byte(crc, word >> 16, table);
    crc = crc_byte(crc, word >> 8, table);
    return crc_byte(crc, word, table);
}

/* Cartridge extents are word-aligned and their lengths are multiples of four. */
static uint32_t crc_bytes(uint32_t crc, const uint8_t *data, uint32_t bytes, BenchTimer *timer)
{
    uint32_t table[256];
    for (uint32_t i = 0; i < 256; ++i) {
        uint32_t value = i;
        for (unsigned bit = 0; bit < 8; ++bit)
            value = (value >> 1) ^ (0xedb88320u & (0u - (value & 1u)));
        table[i] = value;
    }

    bench_timer_poll(timer);
    while (bytes) {
        uint32_t count = bytes < 1024 ? bytes : 1024;
        const uint8_t *end = data + count;
        for (; data != end; data += 4)
            crc = crc_word(crc, data, table);
        bytes -= count;
        bench_timer_poll(timer);
    }
    return crc;
}

/* The packager seals this SDRAM-loaded word with the CRC of the padded parser slot. */
const volatile uint32_t game_map_expected_parser_crc = 0;

bool game_map_transport_index(GameMapIndex *out, BenchTimer *timer, uint32_t ticks_per_second)
{
    if (!out || !timer || !ticks_per_second ||
        !transfer(MAP_INDEX, 0, GAME_MAP_INDEX_BYTES, timer, ticks_per_second))
        return false;
    const uint8_t *window = game_bank_window(GAME_STREAM_PREVIEW_PAGE);
    return window && game_map_pack_open(window + MAP_PREVIEW_SCRATCH, out);
}

bool game_map_transport_previews(uint32_t expected_crc, BenchTimer *timer, uint32_t ticks_per_second)
{
    if (!timer || !transfer(MAP_PREVIEWS, GAME_MAP_PREVIEW_OFFSET, GAME_MAP_PREVIEW_TRANSFER, timer, ticks_per_second))
        return false;
    const uint8_t *window = game_bank_window(GAME_STREAM_PREVIEW_PAGE);
    GameUiPreviewCatalog catalog;
    return window && (crc_bytes(UINT32_MAX, window, GAME_MAP_PREVIEW_TRANSFER, timer) ^ UINT32_MAX) == expected_crc &&
           game_ui_preview_catalog_open(&catalog, window, GAME_UI_PREVIEW_CATALOG_BYTES);
}

unsigned game_map_transport_open(const GameMapIndex *index, unsigned map, const uint8_t *rom,
                                 BenchTimer *timer, uint32_t ticks_per_second, GameCartridge *out)
{
    if (!index || map >= GAME_MAP_COUNT || !timer || !rom || !out) return GAME_MAP_INVALID;
    GameMapExtent extent = index->maps[map];
    if (extent.offset < GAME_MAP_PREVIEW_OFFSET + GAME_MAP_PREVIEW_TRANSFER || (extent.offset & 511) ||
        extent.bytes < GAME_ROM_LIMIT - GAME_DIRECTORY_OFFSET ||
        extent.bytes > GAME_STREAM_DATA_END - GAME_DIRECTORY_OFFSET ||
        ((extent.bytes + GAME_DIRECTORY_OFFSET) & (GAME_WINDOW_BYTES - 1))) return GAME_MAP_INVALID;
    if (!transfer(MAP_OVERLAY, extent.offset, extent.bytes, timer, ticks_per_second))
        return GAME_MAP_IO_ERROR;
    /* A valid old pack can have zeroes here, and another launcher can have
       different parser addresses even when its packet CRC is correct. */
    uint32_t parser = crc_bytes(UINT32_MAX, map_rom + GAME_COLD_CODE_OFFSET,
                                GAME_DATA_OFFSET - GAME_COLD_CODE_OFFSET, timer);
    if ((parser ^ UINT32_MAX) != game_map_expected_parser_crc) return GAME_MAP_INVALID;
    uint32_t end = GAME_DIRECTORY_OFFSET + extent.bytes;
    uint32_t crc = crc_bytes(UINT32_MAX, map_rom + GAME_DIRECTORY_OFFSET,
                             GAME_FIXED_BYTES - GAME_DIRECTORY_OFFSET, timer);
    for (uint32_t address = GAME_FIXED_BYTES; address < end; address += GAME_WINDOW_BYTES) {
        const uint8_t *window = game_bank_window(address / GAME_WINDOW_BYTES);
        if (!window) return GAME_MAP_IO_ERROR;
        crc = crc_bytes(crc, window, GAME_WINDOW_BYTES, timer);
    }
    game_bank_after_map_transfer();
    return game_map_stream_open(index, map, rom, extent.bytes, crc ^ UINT32_MAX, out) ? 0 : GAME_MAP_INVALID;
}
#endif
