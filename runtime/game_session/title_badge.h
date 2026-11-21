#ifndef GAME_TITLE_BADGE_H
#define GAME_TITLE_BADGE_H

#include <stdbool.h>
#include "game_ui.h"

enum { TITLE_BADGE_IMPACT = 14, TITLE_BADGE_SETTLED = 20 };

typedef struct {
    const uint8_t *pixels;
    uint16_t palette[16];
} TitleBadge;

bool title_badge_open(const uint8_t *data, uint32_t bytes, TitleBadge *out);
void title_badge_palette(const TitleBadge *badge, volatile uint16_t *palette);
void title_badge_draw(const TitleBadge *badge, unsigned tick, const GameUiCanvas *canvas);

#endif
