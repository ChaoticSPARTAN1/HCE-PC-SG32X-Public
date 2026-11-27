#include "sprites.h"
#include "raster.h"
#include "match.h"

enum { HEADER = 24, ENTRY = 12, MAX_DIMENSION = 160, ACTOR_HEADER = 16, ACTOR_ROW = 12, ARMOR_SHADES = 3 };

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
#define SPRITE_HOT __attribute__((optimize("O2")))
#else
#define SPRITE_HOT
#endif

static uint16_t be16(const uint8_t *p)
{
    return (uint16_t)((uint16_t)p[0] << 8 | p[1]);
}

static uint32_t be32(const uint8_t *p)
{
    return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3];
}

SPRITE_HOT static unsigned span_bits(unsigned encoding)
{
    return encoding >= 2 ? encoding + 4 : 8;
}

SPRITE_HOT static unsigned span_bytes(unsigned length, unsigned bits)
{
    return (length * bits + 7u) >> 3;
}

SPRITE_HOT static inline uint8_t span_pixel(const uint8_t *data, unsigned index, unsigned bits)
{
    if (bits == 8) return data[index];
    unsigned bit = index * bits, shift = bit & 7u;
    unsigned byte = bit >> 3;
    unsigned word = data[byte];
    if (shift + bits > 8) word |= (unsigned)data[byte + 1] << 8;
    return (uint8_t)((word >> shift) & ((1u << bits) - 1u));
}

static bool valid_spans(const uint8_t *data, size_t size, unsigned width,
                        unsigned height, unsigned colors, unsigned bits)
{
    unsigned y;
    uint32_t offset = 2u * (height + 1u);
    if (size < offset || size > UINT16_MAX || be16(data) != offset ||
        be16(data + 2u * height) != size) return false;
    for (y = 0; y < height; ++y) {
        unsigned end = be16(data + 2u * (y + 1u)), last_x = 0;
        if (end < offset || end > size) return false;
        while (offset < end) {
            unsigned x, length, i;
            if (end - offset < 2) return false;
            x = data[offset++];
            length = data[offset++];
            unsigned encoded = span_bytes(length, bits);
            if (!length || x < last_x || x + length > width || encoded > end - offset) return false;
            for (i = 0; i < length; ++i) {
                unsigned value = span_pixel(data + offset, i, bits);
                if (!value || value >= colors) return false;
            }
            unsigned padding = encoded * 8u - length * bits;
            if (padding && (data[offset + encoded - 1] >> (8u - padding))) return false;
            offset += encoded;
            last_x = x + length;
        }
    }
    return true;
}

bool game_sprites_open(const uint8_t *packet, size_t bytes, GameSpriteBank *out)
{
    GameSpriteBank bank;
    uint32_t end, last_key = 0;
    unsigned max_encoding;
    unsigned i;
    if (!packet || !out || bytes < HEADER || bytes > 2u * 1024u * 1024u || be32(packet + 8) != bytes) return false;
    unsigned version = be32(packet + 4);
    if (version < 1 || version > 3 || be32(packet) != 0x47535030u + version) return false;
    max_encoding = version == 3 ? 3 : version - 1;
    bank.data = packet;
    bank.count = be16(packet + 12);
    bank.colors = be16(packet + 14);
    bank.directory = be32(packet + 16);
    end = be32(packet + 20);
    if (!bank.count || bank.count > GAME_SPRITE_COUNT_MAX || bank.colors < 2 ||
        bank.colors > GAME_SPRITE_PALETTE_MAX || bank.directory != HEADER + 2u * bank.colors ||
        end != bank.directory + ENTRY * bank.count || end > bytes || be16(packet + HEADER)) return false;
    for (i = 0; i < bank.colors; ++i) if (be16(packet + HEADER + 2u * i) > 0x7fffu) return false;
    for (i = 0; i < bank.count; ++i) {
        const uint8_t *row = packet + bank.directory + ENTRY * i;
        uint32_t key = be32(row) & ~255u;
        uint32_t width = be16(row + 4), height = be16(row + 6), size;
        uint32_t next = i + 1 < bank.count ? be32(row + ENTRY + 8) : (uint32_t)bytes;
        unsigned j;
        if ((i && key <= last_key) || row[0] > GAME_SPRITE_VEHICLE || row[3] > max_encoding ||
            !width || !height || width > MAX_DIMENSION || height > MAX_DIMENSION ||
            be32(row + 8) != end || next <= end || next > bytes) return false;
        size = next - end;
        if (row[3]) {
            unsigned bits = span_bits(row[3]);
            if (bank.colors > (1u << bits) ||
                !valid_spans(packet + end, size, width, height, bank.colors, bits)) return false;
        } else {
            if (size != width * height) return false;
            for (j = 0; j < size; ++j) if (packet[end + j] >= bank.colors) return false;
        }
        end = next;
        last_key = key;
    }
    if (end != bytes) return false;
    *out = bank;
    return true;
}

bool game_sprite_find(const GameSpriteBank *bank, uint8_t kind, uint8_t id,
                      uint8_t angle, GameSprite *out)
{
    uint32_t key = (uint32_t)kind << 24 | (uint32_t)id << 16 | (uint32_t)angle << 8;
    unsigned low = 0, high;
    if (!bank || !bank->data || !out) return false;
    high = bank->count;
    while (low < high) {
        unsigned index = (low + high) / 2;
        const uint8_t *row = bank->data + bank->directory + ENTRY * index;
        uint32_t current = be32(row) & ~255u;
        if (current == key) {
            *out = (GameSprite){bank->data + be32(row + 8), be16(row + 4), be16(row + 6), row[3]};
            return true;
        }
        if (current < key) low = index + 1;
        else high = index;
    }
    return false;
}

void game_sprite_unpack(const GameSprite *sprite, uint8_t *out)
{
    unsigned size = (unsigned)sprite->width * sprite->height;
    if (!sprite->row_spans) {
        for (unsigned i = 0; i < size; ++i) out[i] = sprite->pixels[i];
        return;
    }
    unsigned bits = span_bits(sprite->row_spans);
    for (unsigned i = 0; i < size; ++i) out[i] = 0;
    for (unsigned y = 0; y < sprite->height; ++y) {
        const uint8_t *cursor = sprite->pixels + be16(sprite->pixels + 2u * y);
        const uint8_t *end = sprite->pixels + be16(sprite->pixels + 2u * (y + 1u));
        while (cursor < end) {
            unsigned x = *cursor++, length = *cursor++;
            for (unsigned i = 0; i < length; ++i)
                out[y * sprite->width + x + i] = span_pixel(cursor, i, bits);
            cursor += span_bytes(length, bits);
        }
    }
}

bool game_sprite_dimensions_open(const uint8_t *packet, size_t bytes, const GameSpriteBank *bank,
                                 GameSpriteDimensions *out)
{
    unsigned i, field;
    if (!packet || !bank || !bank->data || !out || bytes != 16u + 20u * bank->count ||
        be32(packet) != 0x47534431u || be32(packet + 4) != 1 ||
        be32(packet + 8) != bytes || be32(packet + 12) != bank->count) return false;
    for (i = 0; i < bank->count; ++i) {
        const uint8_t *row = packet + 16u + 20u * i;
        const uint8_t *directory = bank->data + bank->directory + ENTRY * i;
        if (be32(row) != (be32(directory) & ~255u)) return false;
        for (field = 0; field < 4; ++field) {
            int32_t value = (int32_t)be32(row + 4u + field * 4u);
            if (value > 1 << 26 || value < -(1 << 26) || (field < 2 && value <= 0)) return false;
        }
    }
    *out = (GameSpriteDimensions){packet, bank->count};
    return true;
}

bool game_sprite_size(const GameSpriteDimensions *dimensions, uint8_t kind, uint8_t id,
                      uint8_t angle, GameSpriteSize *out)
{
    uint32_t key = (uint32_t)kind << 24 | (uint32_t)id << 16 | (uint32_t)angle << 8;
    unsigned low = 0, high;
    if (!dimensions || !dimensions->data || !out) return false;
    high = dimensions->count;
    while (low < high) {
        unsigned index = (low + high) / 2;
        const uint8_t *row = dimensions->data + 16u + 20u * index;
        uint32_t current = be32(row);
        if (current == key) {
            *out = (GameSpriteSize){(int32_t)be32(row + 4), (int32_t)be32(row + 8),
                                   (int32_t)be32(row + 12), (int32_t)be32(row + 16)};
            return true;
        }
        if (current < key) low = index + 1;
        else high = index;
    }
    return false;
}

bool game_pose_schedule_open(const uint8_t *packet, size_t bytes, const GameSpriteBank *bank,
                             GamePoseSchedule *out)
{
    unsigned i, count, last = 0, frames_seen = 0;
    if (!packet || !bank || !out || bytes < 16 || be32(packet) != 0x47464131u ||
        be32(packet + 4) != 1 || be32(packet + 8) != bytes || be32(packet + 12) > 70) return false;
    count = be32(packet + 12);
    if (!count || bytes != 16u + 12u * count) return false;
    for (i = 0; i < count; ++i) {
        const uint8_t *row = packet + 16u + 12u * i;
        unsigned key = (unsigned)row[0] * 16u + row[1], sample, frames = be16(row + 4);
        if ((row[0] >= MATCH_WEAPONS && row[0] != MATCH_BALL_SPRITE) || row[1] >= 8 || row[2] < 1 || row[2] > 3 || row[3] ||
            (i && key <= last) || !frames || be16(row + 6)) return false;
        for (sample = 0; sample < 3; ++sample) {
            unsigned index = be16(row + 6u + 2u * sample);
            GameSprite sprite;
            if (sample >= row[2]) {
                if (index) return false;
                continue;
            }
            if (index >= frames || (sample && index <= be16(row + 4u + 2u * sample)) ||
                !game_sprite_find(bank, GAME_SPRITE_WEAPON, row[0],
                                  (uint8_t)(row[1] * 16u + sample), &sprite)) return false;
            ++frames_seen;
        }
        last = key;
    }
    if (frames_seen != bank->count) return false;
    *out = (GamePoseSchedule){packet, (uint16_t)count};
    return true;
}

static const uint8_t *weapon_clip(const GamePoseSchedule *schedule, uint8_t weapon, uint8_t action)
{
    unsigned low = 0, high, key = (unsigned)weapon * 16u + action;
    if (!schedule || !schedule->data || !action || action >= 8 || (weapon >= MATCH_WEAPONS && weapon != MATCH_BALL_SPRITE)) return 0;
    high = schedule->count;
    while (low < high) {
        unsigned index = (low + high) / 2;
        const uint8_t *row = schedule->data + 16u + 12u * index;
        unsigned current = (unsigned)row[0] * 16u + row[1];
        if (current == key) return row;
        if (current < key) low = index + 1;
        else high = index;
    }
    return 0;
}

static uint8_t clip_frame(const uint8_t *row, uint32_t elapsed_ticks)
{
    unsigned sample = 0;
    while (sample + 1u < row[2] && elapsed_ticks >= be16(row + 8u + sample * 2u)) ++sample;
    return (uint8_t)(row[1] * 16u + sample);
}

uint8_t game_pose_frame(const GamePoseSchedule *schedule, uint8_t weapon, uint8_t action,
                        uint32_t elapsed_ticks)
{
    const uint8_t *row = weapon_clip(schedule, weapon, action);
    return row && (action == 7 || elapsed_ticks < be16(row + 4)) ? clip_frame(row, elapsed_ticks) : 0;
}

uint8_t game_pose_hot_frame(const GamePoseSchedule *schedule, uint8_t weapon, uint8_t action,
                            uint32_t elapsed_ticks)
{
    enum { OVERHEATED_ACTION = 5 };
    const uint8_t *row = weapon_clip(schedule, weapon, action);
    if (row && action == OVERHEATED_ACTION) return clip_frame(row, elapsed_ticks);
    if (row) {
        unsigned duration = be16(row + 4);
        if (elapsed_ticks < duration) return clip_frame(row, elapsed_ticks);
        elapsed_ticks -= duration;
    }
    row = weapon_clip(schedule, weapon, OVERHEATED_ACTION);
    return row ? clip_frame(row, elapsed_ticks) : 0;
}

bool game_actor_schedule_open(const uint8_t *packet, size_t bytes, const GameSpriteBank *bank,
                              GamePoseSchedule *out)
{
    unsigned i, frames_seen = 0;
    if (!packet || !bank || !out || bytes < ACTOR_HEADER || be32(packet + 8) != bytes) return false;
    unsigned poses = be32(packet + 12);
    if (poses != GAME_ACTOR_BASE_POSES && poses != GAME_ACTOR_MOVE_POSES && poses != GAME_ACTOR_MAX_POSES) return false;
    unsigned schedule_bytes = ACTOR_HEADER + ACTOR_ROW * poses;
    unsigned version = be32(packet + 4);
    if (version == 1) {
        if (bytes != schedule_bytes || be32(packet) != 0x47414131u) return false;
    } else {
        if (version != 2 || bytes != schedule_bytes + 2 * GAME_ARMOR_COLORS * ARMOR_SHADES ||
            be32(packet) != 0x47414132u || bank->colors <= ARMOR_SHADES + 1) return false;
        for (i = 0; i < GAME_ARMOR_COLORS * ARMOR_SHADES; ++i)
            if (be16(packet + schedule_bytes + 2 * i) > 0x7fff) return false;
    }
    for (i = 0; i < poses; ++i) {
        const uint8_t *row = packet + ACTOR_HEADER + i * ACTOR_ROW;
        unsigned sample, frames = be16(row + 2);
        if (row[0] != i || row[1] < 1 || row[1] > 3 || !frames || be16(row + 4) || be16(row + 10)) return false;
        for (sample = 0; sample < 3; ++sample) {
            unsigned index = be16(row + 4 + sample * 2), direction;
            if (sample >= row[1]) {
                if (index) return false;
                continue;
            }
            if (index >= frames || (sample && index <= be16(row + 2 + sample * 2))) return false;
            for (direction = 0; direction < 8; ++direction) {
                GameSprite sprite;
                if (!game_sprite_find(bank, GAME_SPRITE_PLAYER, i, (uint8_t)(8 * sample + direction), &sprite)) return false;
                ++frames_seen;
            }
        }
    }
    if (frames_seen != bank->count) return false;
    *out = (GamePoseSchedule){packet, (uint16_t)poses};
    return true;
}

uint16_t game_actor_duration(const GamePoseSchedule *schedule, uint8_t stance)
{
    if (!schedule || !schedule->data || stance >= schedule->count) return 0;
    return be16(schedule->data + ACTOR_HEADER + stance * ACTOR_ROW + 2);
}

uint8_t game_actor_frame(const GamePoseSchedule *schedule, uint8_t stance, uint8_t direction,
                         uint32_t elapsed_ticks)
{
    const uint8_t *row;
    unsigned sample = 0, within;
    if (!schedule || !schedule->data || stance >= schedule->count || direction >= 8) return direction & 7u;
    row = schedule->data + ACTOR_HEADER + stance * ACTOR_ROW;
    unsigned duration = be16(row + 2);
    if (stance < GAME_ACTOR_MOVE_POSES) within = elapsed_ticks % duration;
    else within = elapsed_ticks < duration ? elapsed_ticks : duration - 1;
    while (sample + 1u < row[1] && within >= be16(row + 6 + sample * 2u)) ++sample;
    return (uint8_t)(8u * sample + direction);
}

static unsigned color_distance(uint16_t source, uint16_t target)
{
    int dr = (source & 31) - (target & 31);
    int dg = ((source >> 5) & 31) - ((target >> 5) & 31);
    int db = ((source >> 10) & 31) - ((target >> 10) & 31);
    return (unsigned)(dr * dr + dg * dg + db * db);
}

uint8_t game_sprite_palette_index(uint16_t source, const uint16_t *palette, unsigned count)
{
    unsigned best = 0xffffu, selected = 1;
    for (unsigned i = 1; i < count; ++i) {
        unsigned distance = color_distance(source, palette[i]);
        if (distance < best) {
            best = distance;
            selected = i;
            if (!distance) break;
        }
    }
    return (uint8_t)selected;
}

bool game_sprite_remap(const GameSpriteBank *bank, const uint16_t *palette,
                       uint16_t count, uint8_t remap[GAME_SPRITE_PALETTE_MAX])
{
    if (!bank || !bank->data || !palette || count < 2 || count > 256 || !remap) return false;
    remap[0] = 0;
    for (unsigned i = 1; i < bank->colors; ++i)
        remap[i] = game_sprite_palette_index(be16(bank->data + HEADER + 2u * i), palette, count);
    return true;
}

bool game_actor_remaps(const GameSpriteBank *bank, const GamePoseSchedule *schedule,
                       const uint16_t *palette, uint16_t count,
                       uint8_t remaps[GAME_ARMOR_COLORS][GAME_SPRITE_PALETTE_MAX])
{
    if (!schedule || !schedule->data || !remaps || !game_sprite_remap(bank, palette, count, remaps[0]))
        return false;
    for (unsigned i = 1; i < GAME_ARMOR_COLORS; ++i)
        for (unsigned j = 0; j < bank->colors; ++j)
            remaps[i][j] = remaps[0][j];
    if (be32(schedule->data + 4) != 2) return true;

    unsigned start = bank->colors - ARMOR_SHADES;
    const uint8_t *ramp = schedule->data + ACTOR_HEADER + schedule->count * ACTOR_ROW;
    for (unsigned i = 0; i < GAME_ARMOR_COLORS; ++i, ramp += 2 * ARMOR_SHADES) {
        uint8_t *shades = remaps[i] + start;
        shades[0] = game_sprite_palette_index(be16(ramp), palette, count);
        shades[1] = game_sprite_palette_index(be16(ramp + 2), palette, count);
        uint16_t highlight = be16(ramp + 4);
        unsigned best = 0xffffu;
        shades[2] = game_sprite_palette_index(highlight, palette, count);
        /* If two profiles share the same low shades, give each the closest
           available distinct highlight without altering the scene palette. */
        for (unsigned j = 1; j < count; ++j) {
            unsigned distance = color_distance(highlight, palette[j]);
            if (distance >= best) continue;
            bool duplicate = false;
            for (unsigned k = 0; k < i; ++k) {
                const uint8_t *other = remaps[k] + start;
                if (palette[shades[0]] == palette[other[0]] && palette[shades[1]] == palette[other[1]] &&
                    palette[j] == palette[other[2]]) {
                    duplicate = true;
                    break;
                }
            }
            if (!duplicate) {
                shades[2] = (uint8_t)j;
                best = distance;
                if (!distance) break;
            }
        }
    }
    return true;
}

SPRITE_HOT static void write_sprite_overlay(volatile uint8_t *dest, uint8_t value)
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

typedef union {
    uint8_t b[324];
    uint16_t h[162];
    uint32_t w[81];
} OverlayLine;

SPRITE_HOT static void write_overlay_run(volatile uint8_t *dest, const OverlayLine *buf,
                                         unsigned align, unsigned x0, unsigned x1)
{
    unsigned x = x0;
    if ((((uintptr_t)dest) & 3u) == align) {
        unsigned p = align + x;
        if (x < x1 && (p & 1u)) {
            write_sprite_overlay(dest + x, buf->b[p]);
            ++x;
            ++p;
        }
        if (x + 2u <= x1 && (p & 2u)) {
            *(volatile uint16_t *)(dest + x) = buf->h[p >> 1];
            x += 2u;
            p += 2u;
        }
        volatile uint32_t *dw = (volatile uint32_t *)(dest + x);
        const uint32_t *sw = buf->w + (p >> 2);
        while (x + 4u <= x1) {
            *dw++ = *sw++;
            x += 4u;
        }
        if (x + 2u <= x1) {
            *(volatile uint16_t *)(dest + x) = buf->h[(align + x) >> 1];
            x += 2u;
        }
    }
    while (x < x1) {
        write_sprite_overlay(dest + x, buf->b[align + x]);
        ++x;
    }
}

SPRITE_HOT static unsigned scaled_edge(unsigned source, unsigned step, uint32_t reciprocal)
{
    uint32_t numerator = (source << 16) + step - 1;
    if (!reciprocal) return numerator / step;

    unsigned edge = (unsigned)(((uint64_t)numerator * reciprocal) >> 32);
    /* The rounded-up reciprocal can overestimate by one. With a step
       below 2^31, the wrapped remainder's high bit detects that case. */
    return edge - ((numerator - edge * step) >> 31);
}

void game_sprite_blit_overlay(const GameSprite *sprite, const uint8_t *remap, volatile uint8_t *color,
                              unsigned stride, unsigned width, unsigned height, const RasterHooks *hooks)
{
    game_sprite_blit_overlay_fx(sprite, remap, color, stride, width, height, NULL, hooks);
}

SPRITE_HOT void game_sprite_blit_serviced(const GameSprite *sprite, const uint8_t *remap,
                                          volatile uint8_t *color, uint16_t *depth, unsigned width, unsigned height,
                                          int x, int y, unsigned draw_width, unsigned draw_height,
                                          uint16_t z, const RasterHooks *hooks)
{
    unsigned step_x, step_y, sx_base, sy;
    int x0, y0, x1, y1, dy;
    if (!sprite || !sprite->pixels || !sprite->width || !sprite->height || !remap || !color ||
        !draw_width || !draw_height || draw_width > 512 || draw_height > 512 ||
        !width || width > 512 || !height || height > 512 || x < -512 || y < -512 ||
        x >= (int)width || y >= (int)height) return;
    x0 = x < 0 ? 0 : x;
    y0 = y < 0 ? 0 : y;
    x1 = x + (int)draw_width;
    y1 = y + (int)draw_height;
    if (x1 > (int)width) x1 = (int)width;
    if (y1 > (int)height) y1 = (int)height;
    if (x0 >= x1 || y0 >= y1) return;
    step_x = ((unsigned)sprite->width << 16) / draw_width;
    step_y = ((unsigned)sprite->height << 16) / draw_height;
    sx_base = (unsigned)(x0 - x) * step_x;
    sy = (unsigned)(y0 - y) * step_y;
    unsigned bits = span_bits(sprite->row_spans);
    for (dy = y0; dy < y1; ++dy, sy += step_y) {
        if (hooks && !(dy & 3) && hooks->progress) hooks->progress(hooks->context);
        const uint8_t *row;
        unsigned target = (unsigned)dy * width + (unsigned)x0;
        unsigned sx = sx_base;
        int dx;
        if (sprite->row_spans) {
            unsigned source_y = sy >> 16;
            const uint8_t *cursor = sprite->pixels + be16(sprite->pixels + 2u * source_y);
            const uint8_t *end = sprite->pixels + be16(sprite->pixels + 2u * (source_y + 1u));
            unsigned begin = 0, finish = 0;
            if (cursor == end) continue;
            row = cursor;
            for (dx = x0; dx < x1; ++dx, sx += step_x, ++target) {
                unsigned source_x = sx >> 16;
                while (source_x >= finish && cursor < end) {
                    begin = cursor[0];
                    finish = begin + cursor[1];
                    row = cursor + 2;
                    cursor = row + span_bytes(cursor[1], bits);
                }
                if (source_x >= finish) break;
                if (source_x >= begin && (!depth || z < depth[target])) {
                    color[target] = remap[span_pixel(row, source_x - begin, bits)];
                    if (depth) depth[target] = z;
                }
            }
            continue;
        }
        row = sprite->pixels + (sy >> 16) * sprite->width;
        for (dx = x0; dx < x1; ++dx, sx += step_x, ++target) {
            uint8_t value = row[sx >> 16];
            if (value && (!depth || z < depth[target])) {
                color[target] = remap[value];
                if (depth) depth[target] = z;
            }
        }
    }
}

SPRITE_HOT static bool fx_is_arm(uint8_t raw_pixel, uint8_t mapped, const GameSpriteFx *fx)
{
    uint8_t lo = fx->armor_min ? fx->armor_min : 249u;
    uint8_t hi = fx->armor_max ? fx->armor_max : 251u;
    return fx->armor_min ? (raw_pixel >= lo && raw_pixel <= hi)
                         : ((mapped >= lo && mapped <= hi) || (raw_pixel >= lo && raw_pixel <= hi));
}

SPRITE_HOT static int fx_shade_pixel(uint8_t raw_pixel, uint8_t mapped, unsigned sx, unsigned sy,
                                     bool is_edge, bool in_wipe_band, const GameSpriteFx *fx)
{
    static const uint8_t bayer2x2[4] = {0, 2, 3, 1};
    uint8_t flags = fx->flags;
    if ((flags & GAME_SPRITE_FX_ARM_MASK) && !fx_is_arm(raw_pixel, mapped, fx))
        return (int)mapped;
    unsigned nx = (sx + fx->phase) & 15u;
    unsigned ny = (sy + (fx->phase >> 1)) & 15u;
    uint8_t raw_n = fx->noise_16x16 ? fx->noise_16x16[(ny << 4) | nx]
                                    : (uint8_t)(((nx * 17u) ^ (ny * 31u) ^ (fx->phase * 13u)) & 255u);
    uint8_t sample = (fx->noise_16x16 && raw_n < 16u) ? (uint8_t)(raw_n * 17u) : raw_n;
    /* Bottom-to-top shield recharge wave: bright plasma-noise static sweeping upward. */
    if ((flags & GAME_SPRITE_FX_SHIELD_RECHARGE) && in_wipe_band && (is_edge || sample >= 40u)) {
        uint8_t ink = fx->shield_ink[is_edge || sample >= 176u ? 2 : sample >= 96u ? 1 : 0];
        if (ink) return (int)ink;
    }
    /* Depleted shield crackle: intermittent Halo CE gold/white + electric cyan arcs along armor edges. */
    if ((flags & GAME_SPRITE_FX_SHIELD_DEPLETED) &&
        ((is_edge && sample >= 112u) || (sample >= 204u && (((sx ^ sy ^ fx->phase) & 3u) == 0u)))) {
        uint8_t ink = sample >= 200u ? fx->shield_ink[2] :
                      (((nx ^ ny) & 1u) && fx->overshield_ink[0]) ? fx->overshield_ink[0] : fx->shield_ink[1];
        if (ink) return (int)ink;
    }
    /* Overshield Fresnel shimmer: vivid golden-white edge aura + animated plasma-noise speckles. */
    uint8_t os_thresh = (flags & GAME_SPRITE_FX_ARM_MASK) ? 88u : 144u;
    if ((flags & GAME_SPRITE_FX_OVERSHIELD) && (is_edge || sample >= os_thresh)) {
        uint8_t ink = fx->overshield_ink[is_edge ? (sample >= 136u ? 2 : 1) : (sample >= 192u ? 2 : 0)];
        if (ink) return (int)ink;
    }
    /* Shield hit Fresnel static: authentic Halo CE electric cyan + ice-blue + white plasma static
       (no jarring yellow/cyan checkerboard, keeping Overshield's golden shimmer unmistakable). */
    uint8_t hit_thresh = (flags & GAME_SPRITE_FX_ARM_MASK) ? 84u : 152u;
    if ((flags & GAME_SPRITE_FX_SHIELD_HIT) && (is_edge || sample >= hit_thresh)) {
        uint8_t ink = is_edge ? (sample >= 160u ? fx->shield_ink[2] : fx->shield_ink[1])
                              : (sample >= 208u ? fx->shield_ink[2] : sample >= 172u ? fx->shield_ink[1] : fx->shield_ink[0]);
        if (ink) return (int)ink;
    }
    if (flags & GAME_SPRITE_FX_CAMO) {
        if (is_edge) {
            if (((sx + sy + fx->phase) & 1u) == 0)
                return (int)(fx->camo_edge_ink ? fx->camo_edge_ink : mapped);
            return -1;
        }
        unsigned bayer = bayer2x2[((sy & 1u) << 1) | (sx & 1u)];
        if (bayer != (fx->phase & 3u)) return -1;
    }
    return (int)mapped;
}

SPRITE_HOT static bool span_v_edge(const GameSprite *sprite, unsigned source_y)
{
    return source_y == 0 || source_y + 1u == sprite->height ||
           be16(sprite->pixels + 2u * (source_y - 1u)) == be16(sprite->pixels + 2u * source_y) ||
           be16(sprite->pixels + 2u * (source_y + 1u)) == be16(sprite->pixels + 2u * (source_y + 2u));
}

SPRITE_HOT static bool fx_in_wipe(unsigned remaining, unsigned span_h, const GameSpriteFx *fx)
{
    if (!(fx->flags & GAME_SPRITE_FX_SHIELD_RECHARGE)) return false;
    unsigned from_bottom = span_h > 1 ? (remaining * 255u) / (span_h - 1u) : 0u;
    int wipe_diff = (int)from_bottom - (int)fx->wipe_y;
    return wipe_diff >= -36 && wipe_diff <= 36;
}

SPRITE_HOT void game_sprite_blit_overlay_fx(const GameSprite *sprite, const uint8_t *remap, volatile uint8_t *color,
                                            unsigned stride, unsigned width, unsigned height,
                                            const GameSpriteFx *fx, const RasterHooks *hooks)
{
    if (!sprite || !sprite->pixels || !sprite->width || !sprite->height || !remap || !color ||
        !width || width > stride || stride > 320 || !height || height > 224) return;
    bool has_fx = fx && fx->flags;
    unsigned step_x = ((unsigned)sprite->width << 16) / width;
    unsigned step_y = ((unsigned)sprite->height << 16) / height;
    unsigned bits = span_bits(sprite->row_spans);
    uint32_t reciprocal = 0;
    if (sprite->row_spans && step_x <= INT32_MAX &&
        be16(sprite->pixels + 2u * sprite->height) != be16(sprite->pixels))
        reciprocal = UINT32_MAX / step_x + 1u;
    OverlayLine line;
    unsigned align = (unsigned)((uintptr_t)color & 3u);
    uint8_t *buf = line.b + align;
    uint16_t span_x0[16], span_x1[16];
    unsigned span_count = 0, prev_source_y = ~0u;
    bool arm_mask = has_fx && (fx->flags & GAME_SPRITE_FX_ARM_MASK);
    for (unsigned y = 0, sy = 0; y < height; ++y, sy += step_y) {
        unsigned source_y = sy >> 16;
        volatile uint8_t *dest = color + y * stride;
        if (sprite->row_spans) {
            if (!has_fx && source_y == prev_source_y) {
                for (unsigned i = 0; i < span_count; ++i)
                    write_overlay_run(dest, &line, align, span_x0[i], span_x1[i]);
            } else {
                bool in_wipe = has_fx && fx_in_wipe(height - 1u - y, height, fx);
                bool v_edge = has_fx && span_v_edge(sprite, source_y);
                const uint8_t *cursor = sprite->pixels + be16(sprite->pixels + 2u * source_y);
                const uint8_t *end = sprite->pixels + be16(sprite->pixels + 2u * (source_y + 1u));
                span_count = 0;
                while (cursor < end) {
                    unsigned begin = cursor[0], count = cursor[1], finish = begin + count;
                    const uint8_t *row = cursor + 2;
                    unsigned x0 = scaled_edge(begin, step_x, reciprocal);
                    unsigned stop = scaled_edge(finish, step_x, reciprocal);
                    if (stop > width) stop = width;
                    unsigned prev_px = ~0u;
                    uint8_t raw = 0, mapped = 0;
                    if (!has_fx) {
                        for (unsigned x = x0, sx = x0 * step_x; x < stop; ++x, sx += step_x) {
                            unsigned cur_px = sx >> 16;
                            if (cur_px != prev_px) {
                                prev_px = cur_px;
                                mapped = remap[span_pixel(row, cur_px - begin, bits)];
                            }
                            buf[x] = mapped;
                        }
                        if (x0 < stop) {
                            write_overlay_run(dest, &line, align, x0, stop);
                            if (span_count < 16u) {
                                span_x0[span_count] = (uint16_t)x0;
                                span_x1[span_count] = (uint16_t)stop;
                            }
                            ++span_count;
                        }
                    } else {
                        unsigned run_start = x0;
                        bool skip_fx = false;
                        for (unsigned x = x0, sx = x0 * step_x; x < stop; ++x, sx += step_x) {
                            unsigned src_x = sx >> 16;
                            if (src_x != prev_px) {
                                prev_px = src_x;
                                raw = span_pixel(row, src_x - begin, bits);
                                mapped = remap[raw];
                                skip_fx = arm_mask && !fx_is_arm(raw, mapped, fx);
                            }
                            int out = skip_fx ? (int)mapped
                                              : fx_shade_pixel(raw, mapped, x, y,
                                                               v_edge || src_x <= begin + 1u || src_x + 2u >= finish,
                                                               in_wipe, fx);
                            if (out >= 0) {
                                buf[x] = (uint8_t)out;
                            } else {
                                if (x > run_start) write_overlay_run(dest, &line, align, run_start, x);
                                run_start = x + 1u;
                            }
                        }
                        if (stop > run_start) write_overlay_run(dest, &line, align, run_start, stop);
                    }
                    cursor = row + span_bytes(count, bits);
                }
                prev_source_y = (!has_fx && span_count <= 16u) ? source_y : ~0u;
            }
        } else {
            bool in_wipe = has_fx && fx_in_wipe(height - 1u - y, height, fx);
            const uint8_t *row = sprite->pixels + source_y * sprite->width;
            const uint8_t *row_up = source_y > 0 ? row - sprite->width : NULL;
            const uint8_t *row_dn = source_y + 1u < sprite->height ? row + sprite->width : NULL;
            for (unsigned x = 0, sx = 0; x < width; ++x, sx += step_x) {
                unsigned src_x = sx >> 16;
                uint8_t raw = row[src_x];
                if (!raw) continue;
                int out = (int)remap[raw];
                if (has_fx) {
                    bool edge = src_x == 0 || src_x + 1u == sprite->width || !row[src_x - 1u] || !row[src_x + 1u] ||
                                !row_up || !row_up[src_x] || !row_dn || !row_dn[src_x];
                    out = fx_shade_pixel(raw, (uint8_t)out, x, y, edge, in_wipe, fx);
                }
                if (out >= 0) write_sprite_overlay(dest + x, (uint8_t)out);
            }
        }
        if (hooks && !(y & 7u) && hooks->progress) hooks->progress(hooks->context);
    }
}

SPRITE_HOT void game_sprite_blit_fx(const GameSprite *sprite, const uint8_t *remap,
                                    volatile uint8_t *color, uint16_t *depth, unsigned width, unsigned height,
                                    int x, int y, unsigned draw_width, unsigned draw_height,
                                    uint16_t z, const GameSpriteFx *fx, const RasterHooks *hooks)
{
    if (!fx || !fx->flags) {
        game_sprite_blit_serviced(sprite, remap, color, depth, width, height, x, y,
                                  draw_width, draw_height, z, hooks);
        return;
    }
    unsigned step_x, step_y, sx_base, sy;
    int x0, y0, x1, y1, dy;
    if (!sprite || !sprite->pixels || !sprite->width || !sprite->height || !remap || !color ||
        !draw_width || !draw_height || draw_width > 512 || draw_height > 512 ||
        !width || width > 512 || !height || height > 512 || x < -512 || y < -512 ||
        x >= (int)width || y >= (int)height) return;
    x0 = x < 0 ? 0 : x;
    y0 = y < 0 ? 0 : y;
    x1 = x + (int)draw_width;
    y1 = y + (int)draw_height;
    if (x1 > (int)width) x1 = (int)width;
    if (y1 > (int)height) y1 = (int)height;
    if (x0 >= x1 || y0 >= y1) return;
    step_x = ((unsigned)sprite->width << 16) / draw_width;
    step_y = ((unsigned)sprite->height << 16) / draw_height;
    sx_base = (unsigned)(x0 - x) * step_x;
    sy = (unsigned)(y0 - y) * step_y;
    unsigned bits = span_bits(sprite->row_spans);
    unsigned span_h = (unsigned)(y1 - y0);
    for (dy = y0; dy < y1; ++dy, sy += step_y) {
        if (hooks && !(dy & 3) && hooks->progress) hooks->progress(hooks->context);
        bool in_wipe = fx_in_wipe((unsigned)(y1 - 1 - dy), span_h, fx);
        const uint8_t *row;
        unsigned target = (unsigned)dy * width + (unsigned)x0;
        unsigned sx = sx_base;
        int dx;
        if (sprite->row_spans) {
            unsigned source_y = sy >> 16;
            const uint8_t *cursor = sprite->pixels + be16(sprite->pixels + 2u * source_y);
            const uint8_t *end = sprite->pixels + be16(sprite->pixels + 2u * (source_y + 1u));
            unsigned begin = 0, finish = 0;
            if (cursor == end) continue;
            bool v_edge = span_v_edge(sprite, source_y);
            row = cursor;
            for (dx = x0; dx < x1; ++dx, sx += step_x, ++target) {
                unsigned source_x = sx >> 16;
                while (source_x >= finish && cursor < end) {
                    begin = cursor[0];
                    finish = begin + cursor[1];
                    row = cursor + 2;
                    cursor = row + span_bytes(cursor[1], bits);
                }
                if (source_x >= finish) break;
                if (source_x >= begin && (!depth || z < depth[target])) {
                    uint8_t raw = span_pixel(row, source_x - begin, bits);
                    bool edge = v_edge || source_x <= begin + 1u || source_x + 2u >= finish;
                    int out = fx_shade_pixel(raw, remap[raw], (unsigned)dx, (unsigned)dy, edge, in_wipe, fx);
                    if (out >= 0) {
                        color[target] = (uint8_t)out;
                        if (depth) depth[target] = z;
                    }
                }
            }
            continue;
        }
        unsigned source_y = sy >> 16;
        row = sprite->pixels + source_y * sprite->width;
        const uint8_t *row_up = source_y > 0 ? row - sprite->width : NULL;
        const uint8_t *row_dn = source_y + 1u < sprite->height ? row + sprite->width : NULL;
        for (dx = x0; dx < x1; ++dx, sx += step_x, ++target) {
            unsigned source_x = sx >> 16;
            uint8_t value = row[source_x];
            if (value && (!depth || z < depth[target])) {
                bool edge = source_x == 0 || source_x + 1u == sprite->width ||
                            !row[source_x - 1u] || !row[source_x + 1u] ||
                            !row_up || !row_up[source_x] || !row_dn || !row_dn[source_x];
                int out = fx_shade_pixel(value, remap[value], (unsigned)dx, (unsigned)dy, edge, in_wipe, fx);
                if (out >= 0) {
                    color[target] = (uint8_t)out;
                    if (depth) depth[target] = z;
                }
            }
        }
    }
}

void game_sprite_blit(const GameSprite *sprite, const uint8_t *remap,
                      volatile uint8_t *color, uint16_t *depth, unsigned width, unsigned height,
                      int x, int y, unsigned draw_width, unsigned draw_height, uint16_t z)
{
    game_sprite_blit_serviced(sprite, remap, color, depth, width, height, x, y,
                              draw_width, draw_height, z, NULL);
}
