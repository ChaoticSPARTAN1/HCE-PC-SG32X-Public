#include "title_badge.h"

enum { WIDTH = 96, HEIGHT = 44, HEADER = 40, PALETTE_BASE = 208 };

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
__attribute__((optimize("Os")))
#endif
bool title_badge_open(const uint8_t *data, uint32_t bytes, TitleBadge *out)
{
    if (!data || !out || bytes != HEADER + WIDTH * HEIGHT / 2 || data[0] != 'T' || data[1] != 'B' ||
        data[2] != 'D' || data[3] != '1' || data[4] || data[5] != WIDTH || data[6] || data[7] != HEIGHT)
        return false;
    TitleBadge badge = {.pixels = data + HEADER};
    for (unsigned i = 0; i < 16; ++i) {
        unsigned word = data[8 + i * 2] * 256u + data[9 + i * 2];
        if (word & 0x8000u) return false;
        badge.palette[i] = (uint16_t)word;
    }
    *out = badge;
    return true;
}

void title_badge_palette(const TitleBadge *badge, volatile uint16_t *palette)
{
    if (badge->pixels)
        for (unsigned i = 0; i < 16; ++i) palette[PALETTE_BASE + i] = badge->palette[i];
}

void title_badge_draw(const TitleBadge *badge, unsigned tick, const GameUiCanvas *canvas)
{
    static const int x_offset[TITLE_BADGE_SETTLED + 1] = {
        208,208,208,208,208,200,188,173,154,132,107,80,52,23,-8,5,-3,2,-1,1,0
    };
    static const int y_impact[] = {2,-3,2,-1,1,0,0};
    if (!badge->pixels || canvas->width < 320 || canvas->height < 179) return;
    if (tick > TITLE_BADGE_SETTLED) tick = TITLE_BADGE_SETTLED;
    unsigned left = (unsigned)(112 + x_offset[tick]);
    unsigned top = (unsigned)(122 + (tick >= TITLE_BADGE_IMPACT ? y_impact[tick - TITLE_BADGE_IMPACT] : 0));
    if (left >= canvas->width) return;
    unsigned span = canvas->width - left;
    if (span > WIDTH) span = WIDTH;
    for (unsigned y = 0; y < HEIGHT; ++y) {
        const uint8_t *source = badge->pixels + y * WIDTH / 2;
        volatile uint8_t *dest = canvas->pixels + (top + y) * canvas->stride + left;
        for (unsigned x = 0; x < span; ++x) {
            unsigned pair = source[x / 2];
            dest[x] = (uint8_t)(PALETTE_BASE + ((x & 1) ? pair & 15u : pair >> 4));
        }
        if (canvas->progress) canvas->progress(canvas->context);
    }
}
