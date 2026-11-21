#include "map_previews.h"

static unsigned u16(const uint8_t *p) { return ((unsigned)p[0] << 8) | p[1]; }
static uint32_t u32(const uint8_t *p) { return ((uint32_t)u16(p) << 16) | u16(p + 2); }

int game_ui_preview_valid(const void *data, uint32_t bytes)
{
    const uint8_t *p = data;
    if (!p || bytes != GAME_UI_PREVIEW_BYTES || u32(p) != 0x4d505631u) return 0;
    for (unsigned i = 0; i < 16; ++i)
        if (u16(p + 4 + i * 2) & 0x8000u) return 0;
    return 1;
}

int game_ui_preview_catalog_open(GameUiPreviewCatalog *out, const void *data, uint32_t bytes)
{
    const uint8_t *p = data;
    if (!out || !p || bytes != GAME_UI_PREVIEW_CATALOG_BYTES || u32(p) != 0x4d505643u ||
        u32(p + 4) != bytes || u16(p + 8) != GAME_UI_MAPS ||
        u16(p + 10) != GAME_UI_PREVIEW_BYTES || u32(p + 12)) return 0;
    p += GAME_UI_PREVIEW_CATALOG_HEADER;
    for (unsigned i = 0; i < GAME_UI_MAPS; ++i)
        if (!game_ui_preview_valid(p + i * GAME_UI_PREVIEW_BYTES, GAME_UI_PREVIEW_BYTES)) return 0;
    out->data = p;
    return 1;
}

const uint8_t *game_ui_preview_catalog_at(const GameUiPreviewCatalog *catalog, unsigned map)
{
    if (!catalog || !catalog->data || map >= GAME_UI_MAPS) return 0;
    return catalog->data + map * GAME_UI_PREVIEW_BYTES;
}
