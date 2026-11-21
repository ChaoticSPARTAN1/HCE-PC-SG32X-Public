#include "menu_ring.h"

enum { HEADER = 52, COLORS = 16, PALETTE_BASE = 224, ROW_BYTES = 40, ROWS = 56,
       PACKED_BYTES = ROW_BYTES * ROWS, TARGET_WORDS = 320 / 4 };
static uint8_t packed[PACKED_BYTES];

static uint32_t word(const uint8_t *p)
{
    return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3];
}

static bool unpack(const uint8_t *data, uint32_t size, uint8_t *output)
{
    unsigned cursor = 0, written = 0;
    while (cursor < size) {
        unsigned token = data[cursor++];
        unsigned count = (token & 127u) + 1;
        unsigned encoded = token & 128u ? 1u : count;
        if (encoded > size - cursor || count > PACKED_BYTES - written) return false;
        if (output) {
            if (token & 128u) {
                for (unsigned i = 0; i < count; ++i) output[written + i] = data[cursor];
            } else {
                for (unsigned i = 0; i < count; ++i) output[written + i] = data[cursor + i];
            }
        }
        written += count;
        cursor += encoded;
    }
    return written == PACKED_BYTES;
}

bool game_menu_ring_open(const uint8_t *data, uint32_t bytes, GameMenuRing *out, const RasterHooks *hooks)
{
    if (!data || !out || bytes < HEADER || bytes > 0x80000u || word(data) != UINT32_C(0x4d524731) ||
        word(data + 4) != bytes) return false;
    GameMenuRing ring = {.frames = word(data + 8), .step = word(data + 12), .ticks = word(data + 16)};
    if (!ring.frames || ring.frames > 512 || !ring.step || ring.step > 30 || !ring.ticks || ring.ticks > 4096 ||
        ring.frames != (ring.ticks + ring.step - 1) / ring.step) return false;
    for (unsigned i = 0; i < COLORS; ++i) {
        unsigned value = data[20 + i * 2] * 256u + data[21 + i * 2];
        if (value & 0x8000u) return false;
        ring.palette[i] = (uint16_t)value;
    }
    unsigned first = HEADER + (ring.frames + 1) * 4;
    if (first > bytes || word(data + HEADER) != first) return false;
    for (unsigned i = 0; i < ring.frames; ++i) {
        unsigned end = word(data + HEADER + (i + 1) * 4);
        if (end <= first || end > bytes || !unpack(data + first, end - first, 0)) return false;
        first = end;
        if (hooks && hooks->progress) hooks->progress(hooks->context);
    }
    if (first != bytes) return false;
    *out = ring;
    return true;
}

void game_menu_ring_palette(const GameMenuRing *ring, volatile uint16_t *palette)
{
    if (!ring->frames) return;
    for (unsigned i = 0; i < COLORS; ++i) palette[PALETTE_BASE + i] = ring->palette[i];
}

bool game_menu_ring_draw(const GameMenuRing *ring, const uint8_t *data, uint32_t tick,
                         volatile uint32_t *pixels, const RasterHooks *hooks)
{
    if (!ring->frames || !data || !pixels) return false;
    unsigned index = tick / ring->step;
    if (index >= ring->frames) return false;
    unsigned start = word(data + HEADER + 4 * index), end = word(data + HEADER + 4 * (index + 1));
    if (!unpack(data + start, end - start, packed)) return false;
    for (unsigned y = 0; y < ROWS; ++y) {
        for (unsigned x = 0; x < ROW_BYTES; ++x) {
            unsigned pair = packed[y * ROW_BYTES + x];
            uint32_t a = (PALETTE_BASE + (pair >> 4)) * UINT32_C(0x01010101);
            uint32_t b = (PALETTE_BASE + (pair & 15)) * UINT32_C(0x01010101);
            for (unsigned line = 0; line < 4; ++line) {
                unsigned offset = line * TARGET_WORDS + x * 2;
                pixels[offset] = a;
                pixels[offset + 1] = b;
            }
        }
        pixels += 4 * TARGET_WORDS;
        if (hooks && hooks->progress) hooks->progress(hooks->context);
    }
    return true;
}
