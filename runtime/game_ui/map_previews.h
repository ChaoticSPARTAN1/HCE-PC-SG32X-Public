#ifndef GAME_UI_MAP_PREVIEWS_H
#define GAME_UI_MAP_PREVIEWS_H

#include "game_ui.h"

enum { GAME_UI_PREVIEW_CATALOG_HEADER = 16,
       GAME_UI_PREVIEW_CATALOG_BYTES = GAME_UI_PREVIEW_CATALOG_HEADER +
                                      GAME_UI_MAPS * GAME_UI_PREVIEW_BYTES };

typedef struct { const uint8_t *data; } GameUiPreviewCatalog;

int game_ui_preview_valid(const void *data, uint32_t bytes);
/* A banked catalog must be mapped during open and whenever a preview is read. */
int game_ui_preview_catalog_open(GameUiPreviewCatalog *out, const void *data, uint32_t bytes);
const uint8_t *game_ui_preview_catalog_at(const GameUiPreviewCatalog *catalog, unsigned map);

#endif
