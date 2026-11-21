#ifndef GAME_SESSION_BANKED_TEXTURES_H
#define GAME_SESSION_BANKED_TEXTURES_H

#include "banks.h"
#include "textures.h"

/* Chart metadata stays in the fixed window. The pixel lease begins only
   when a perspective span passes the depth test. */
int world_banked_texture_face(const WorldTextures *textures, unsigned face, unsigned mode,
                              RasterTexture *texture, uint8_t *flat_index, GameBankChart *chart);
const uint8_t *world_banked_texture_pixels(const GameBankChart *chart);
RasterStatus raster_banked_triangle(RasterSurface *surface, const RasterVertex vertices[3],
                                    const RasterTexture *texture, const GameBankChart *chart,
                                    RasterStats *stats, const RasterHooks *hooks);

#endif
