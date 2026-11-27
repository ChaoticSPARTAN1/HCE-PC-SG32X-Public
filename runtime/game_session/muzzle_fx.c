#include "muzzle_fx.h"
#include "grenade_fx.h"
#include "match.h"

enum { HEADER = 44, ROW_BYTES = 12, WIDTH = 30, HEIGHT = 21, BLEND_BYTES = 12 + 16 * 256 };

static uint32_t word(const uint8_t *p)
{
    return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3];
}

bool muzzle_fx_open(const uint8_t *data, uint32_t bytes, const uint16_t *palette, unsigned colors, MuzzleFx *out)
{
    if (!data || !out || bytes < HEADER || bytes > 65536 ||
        (word(data) < UINT32_C(0x4d465831) || word(data) > UINT32_C(0x4d465833)) ||
        word(data + 4) != bytes) return false;
    unsigned end = bytes;
    bool packed = word(data) == UINT32_C(0x4d465833);
    unsigned base_width = WIDTH, base_height = HEIGHT;
    const uint8_t *blend = NULL;
    if (word(data) != UINT32_C(0x4d465831)) {
        if (bytes < HEADER + BLEND_BYTES || !palette || colors < 2 || colors > 253) return false;
        end -= BLEND_BYTES;
        const uint8_t *binding = data + end;
        uint32_t hash = UINT32_C(2166136261);
        for (unsigned i = 0; i < colors; ++i) {
            if (palette[i] & 0x8000u) return false;
            hash = (hash ^ (palette[i] >> 8)) * UINT32_C(16777619);
            hash = (hash ^ (palette[i] & 255u)) * UINT32_C(16777619);
        }
        unsigned bound_colors = packed ? binding[4] * 256u + binding[5] : word(binding + 4);
        if (word(binding) != (packed ? UINT32_C(0x41444432) : UINT32_C(0x41444431)) ||
            bound_colors != colors || word(binding + 8) != hash)
            return false;
        if (packed) {
            base_width = binding[6];
            base_height = binding[7];
            if (!base_width || base_width > 80 || !base_height || base_height > 56 || data[12] || data[13])
                return false;
        }
        blend = binding + 12;
#ifndef __sh__
        for (unsigned i = 0; i < 16 * 256; ++i)
            if (((i & 255u) < colors && blend[i] >= colors) ||
                ((i & 255u) >= colors && blend[i] != (i & 255u)) ||
                (!(data[12 + 2 * (i >> 8)] | data[13 + 2 * (i >> 8)]) && blend[i] != (i & 255u)))
                return false;
#endif
    }
    unsigned count = word(data + 8);
    if (!count || count > 256 || count * ROW_BYTES > end - HEADER) return false;
    MuzzleFx fx = {.data = data, .blend = blend, .count = count,
                  .width = (uint8_t)base_width, .height = (uint8_t)base_height, .packed = (uint8_t)packed};
    if (!game_fx_remap(data + 12, palette, colors, fx.remap)) return false;
#ifndef __sh__
    unsigned expected = HEADER + count * ROW_BYTES;
    uint32_t last = 0;
    for (unsigned i = 0; i < count; ++i) {
        const uint8_t *row = data + HEADER + i * ROW_BYTES;
        uint32_t key = word(row);
        unsigned row_bytes = packed ? (row[6] + 1u) / 2u : row[6];
        unsigned area = row_bytes * row[7], offset = word(row + 8);
        if ((i && key <= last) || (key >> 16) >= MATCH_WEAPONS || (key & 0xe0u) ||
            (key & 15u) >= MUZZLE_FX_TICKS || !row[6] || !row[7] ||
            row[4] + row[6] > base_width || row[5] + row[7] > base_height ||
            offset < HEADER + count * ROW_BYTES || offset > end || area > end - offset) return false;
        if (offset == expected) expected += area;
        else {
            bool shared = false;
            if (!packed) return false;
            for (unsigned j = 0; j < i; ++j) {
                const uint8_t *previous = data + HEADER + j * ROW_BYTES;
                if (word(previous + 8) == offset && previous[6] == row[6] && previous[7] == row[7])
                    shared = true;
            }
            if (!shared) return false;
        }
        if (packed && (row[6] & 1u))
            for (unsigned y = 0; y < row[7]; ++y)
                if (data[offset + (y + 1) * row_bytes - 1] & 15u) return false;
        last = key;
    }
    if (expected != end) return false;
#endif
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

static const uint8_t *find_muzzle_row(const MuzzleFx *fx, uint32_t key)
{
    unsigned low = 0, high = fx->count;
    while (low < high) {
        unsigned mid = (low + high) >> 1;
        if (word(fx->data + HEADER + mid * ROW_BYTES) < key) low = mid + 1;
        else high = mid;
    }
    if (low == fx->count) return NULL;
    const uint8_t *row = fx->data + HEADER + low * ROW_BYTES;
    return word(row) == key ? row : NULL;
}

static const uint8_t *lookup_muzzle_pose(const MuzzleFx *fx, unsigned weapon, unsigned pose,
                                         unsigned variant, unsigned age, unsigned *found_age)
{
    const uint8_t *row = find_muzzle_row(fx, weapon << 16 | pose << 8 | variant << 4 | age);
    if (row) {
        *found_age = age;
        return row;
    }
    /* For 1-tick weapons (flags&8, e.g. Plasma Rifle / Pistol / AR / Rocket / Shotgun /
       Plasma Pistol / Fuel Rod), fall back to age=0 when age==1 so flashes never drop at 10-20 FPS. */
    if (age == 1u) {
        row = find_muzzle_row(fx, weapon << 16 | pose << 8 | variant << 4 | 0u);
        if (row) {
            *found_age = 0u;
            return row;
        }
    }
    return NULL;
}

static void fill_muzzle_span(volatile uint8_t *dst, unsigned x0, unsigned x1, uint8_t value)
{
    unsigned x = x0;
    if (x < x1 && (((uintptr_t)(dst + x)) & 1u)) {
        write_muzzle_overlay(dst + x, value);
        ++x;
    }
    uint16_t v16 = (uint16_t)(((unsigned)value << 8) | value);
    if (x + 2u <= x1 && (((uintptr_t)(dst + x)) & 2u)) {
        *(volatile uint16_t *)(dst + x) = v16;
        x += 2u;
    }
    uint32_t v32 = ((uint32_t)v16 << 16) | v16;
    volatile uint32_t *dw = (volatile uint32_t *)(dst + x);
    while (x + 4u <= x1) {
        *dw++ = v32;
        x += 4u;
    }
    if (x + 2u <= x1) {
        *(volatile uint16_t *)(dst + x) = v16;
        x += 2u;
    }
    if (x < x1) write_muzzle_overlay(dst + x, value);
}

bool muzzle_fx_draw(const MuzzleFx *fx, unsigned weapon, unsigned pose, unsigned variant, unsigned age,
                    volatile uint8_t *color, unsigned width, unsigned height, unsigned stride, const RasterHooks *hooks)
{
    if (!fx || !fx->data || !color || weapon >= MATCH_WEAPONS || variant > 1 || age >= MUZZLE_FX_TICKS ||
        !width || !height || width > stride || stride > 320 || height > 224) return false;
    unsigned found_age = age;
    const uint8_t *row = lookup_muzzle_pose(fx, weapon, pose, variant, age, &found_age);
    if (!row && pose) row = lookup_muzzle_pose(fx, weapon, 0, variant, age, &found_age);
    if (!row && variant) {
        row = lookup_muzzle_pose(fx, weapon, pose, 0, age, &found_age);
        if (!row && pose) row = lookup_muzzle_pose(fx, weapon, 0, 0, age, &found_age);
    }
    if (!row) return false;
    unsigned fade = age - found_age;
    unsigned packed_alpha = fade == 0 ? 15u : (fade == 1 ? 12u : 8u);
    const uint8_t *pixels = fx->data + word(row + 8);
    unsigned base_width = fx->width, base_height = fx->height;
    unsigned row_bytes = fx->packed ? (row[6] + 1u) / 2u : row[6];
    unsigned num_x = row[4] * width + base_width - 1u;
    unsigned x_init = num_x / base_width, rx_init = num_x - x_init * base_width;
    unsigned w_q = width / base_width, w_r = width - w_q * base_width;
    unsigned num_y = row[5] * height + base_height - 1u;
    unsigned dy0 = num_y / base_height, ry = num_y - dy0 * base_height;
    unsigned h_q = height / base_height, h_r = height - h_q * base_height;
    bool written = false;
    for (unsigned sy = 0; sy < row[7]; ++sy) {
        unsigned dy1 = dy0 + h_q;
        ry += h_r;
        if (ry >= base_height) { ry -= base_height; ++dy1; }
        if (dy0 < dy1) {
            unsigned dx0 = x_init, rx = rx_init;
            const uint8_t *source = pixels + sy * row_bytes;
            for (unsigned sx = 0; sx < row[6]; ++sx) {
                unsigned dx1 = dx0 + w_q;
                rx += w_r;
                if (rx >= base_width) { rx -= base_width; ++dx1; }
                if (dx0 < dx1) {
                    unsigned idx, alpha;
                    if (fx->packed) {
                        idx = (source[sx >> 1] >> ((sx & 1u) ? 0 : 4)) & 15u;
                        alpha = idx ? packed_alpha : 0u;
                    } else {
                        uint8_t pixel = source[sx];
                        idx = pixel >> 4;
                        alpha = pixel & 15u;
                        if (fade) alpha = fade == 1 ? (alpha * 3u) >> 2 : alpha >> 1;
                    }
                    if (alpha) {
                        volatile uint8_t *dst_row = color + dy0 * stride;
                        uint8_t bg = dst_row[dx0];
                        uint8_t value = fx->blend ? fx->blend[(idx << 8) | bg] : fx->remap[idx];
                        if (alpha == 15u) {
                            written |= bg != value;
                            for (unsigned y = dy0; y < dy1; ++y, dst_row += stride)
                                fill_muzzle_span(dst_row, dx0, dx1, value);
                        } else {
                            for (unsigned y = dy0; y < dy1; ++y, dst_row += stride) {
                                const uint8_t *cov = game_fx_coverage + (y & 3u) * 4u;
                                for (unsigned x = dx0; x < dx1; ++x)
                                    if (alpha > cov[x & 3u]) {
                                        written |= bg != value;
                                        write_muzzle_overlay(dst_row + x, value);
                                    }
                            }
                        }
                    }
                }
                dx0 = dx1;
            }
            if (hooks && hooks->progress && !(sy & 3u)) hooks->progress(hooks->context);
        }
        dy0 = dy1;
    }
    return written;
}
