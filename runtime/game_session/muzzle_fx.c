#include "muzzle_fx.h"
#include "grenade_fx.h"
#include "match.h"

enum { HEADER = 44, ROW_BYTES = 12, WIDTH = 30, HEIGHT = 21 };

static uint32_t word(const uint8_t *p)
{
    return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3];
}

bool muzzle_fx_open(const uint8_t *data, uint32_t bytes, const uint16_t *palette, unsigned colors, MuzzleFx *out)
{
    if (!data || !out || bytes < HEADER || bytes > 65536 || word(data) != UINT32_C(0x4d465831) ||
        word(data + 4) != bytes) return false;
    unsigned count = word(data + 8);
    if (!count || count > 256 || count * ROW_BYTES > bytes - HEADER) return false;
    MuzzleFx fx = {.data = data, .count = count};
    if (!game_fx_remap(data + 12, palette, colors, fx.remap)) return false;
    unsigned expected = HEADER + count * ROW_BYTES;
    uint32_t last = 0;
    for (unsigned i = 0; i < count; ++i) {
        const uint8_t *row = data + HEADER + i * ROW_BYTES;
        uint32_t key = word(row);
        unsigned area = (unsigned)row[6] * row[7];
        if ((i && key <= last) || (key >> 16) >= MATCH_WEAPONS || (key & 0xe0u) ||
            (key & 15u) >= MUZZLE_FX_TICKS || !area || row[4] + row[6] > WIDTH || row[5] + row[7] > HEIGHT ||
            word(row + 8) != expected || area > bytes - expected) return false;
        expected += area;
        last = key;
    }
    if (expected != bytes) return false;
    *out = fx;
    return true;
}

static void write_muzzle_overlay(volatile uint8_t *dest, uint8_t value)
{
#ifdef __sh__
    /* 32X overwrite addresses ignore zero byte writes. Use the ordinary
       aligned framebuffer alias to write both byte lanes when needed. */
    uintptr_t address = (uintptr_t)dest;
    if (!value && address >= 0x24000200u && address < 0x24011a00u) {
        volatile uint16_t *pair = (volatile uint16_t *)(address & ~(uintptr_t)1);
        uint16_t previous = *pair;
        *pair = previous & (address & 1 ? UINT16_C(0xff00) : UINT16_C(0x00ff));
        return;
    }
#endif
    *dest = value;
}

bool muzzle_fx_draw(const MuzzleFx *fx, unsigned weapon, unsigned pose, unsigned variant, unsigned age,
                    volatile uint8_t *color, unsigned width, unsigned height, unsigned stride, const RasterHooks *hooks)
{
    if (!fx->data || weapon >= MATCH_WEAPONS || variant > 1 || age >= MUZZLE_FX_TICKS ||
        width < WIDTH || height < HEIGHT || width > stride) return false;
    uint32_t key = weapon << 16 | pose << 8 | variant << 4 | age;
    unsigned low = 0, high = fx->count;
    while (low < high) {
        unsigned mid = (low + high) / 2;
        if (word(fx->data + HEADER + mid * ROW_BYTES) < key) low = mid + 1;
        else high = mid;
    }
    if (low == fx->count) return false;
    const uint8_t *row = fx->data + HEADER + low * ROW_BYTES;
    if (word(row) != key) return false;
    const uint8_t *pixels = fx->data + word(row + 8);
    unsigned x0 = (row[4] * width + WIDTH - 1) / WIDTH;
    unsigned y0 = (row[5] * height + HEIGHT - 1) / HEIGHT;
    unsigned x1 = ((row[4] + row[6]) * width + WIDTH - 1) / WIDTH;
    unsigned y1 = ((row[5] + row[7]) * height + HEIGHT - 1) / HEIGHT;
    unsigned v = y0 * HEIGHT - row[5] * height;
    bool written = false;
    for (unsigned y = y0; y < y1; ++y) {
        unsigned u = x0 * WIDTH - row[4] * width;
        const uint8_t *source = pixels;
        unsigned dest = y * stride + x0;
        for (unsigned x = x0; x < x1; ++x, ++dest) {
            uint8_t pixel = *source;
            unsigned alpha = pixel & 15u;
            if (alpha == 15 || alpha > game_fx_coverage[(y & 3) * 4 + (x & 3)]) {
                written |= color[dest] != fx->remap[pixel >> 4];
                write_muzzle_overlay(color + dest, fx->remap[pixel >> 4]);
            }
            u += WIDTH;
            if (u >= width) { u -= width; ++source; }
        }
        v += HEIGHT;
        if (v >= height) { v -= height; pixels += row[6]; }
        if (hooks && hooks->progress) hooks->progress(hooks->context);
    }
    return written;
}
