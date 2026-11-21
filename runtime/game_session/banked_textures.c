#include "scene-config.h"

#if GAME_BANKED
#include "bank_window.h"
#include "banked_textures.h"

static GameBankTextures banked_textures;

int world_textures_open(const uint8_t *data, uint32_t bytes, uint32_t expected_faces,
                        WorldTextures *out, const RasterHooks *hooks)
{
    GameBankTextures textures;
    (void)hooks;
    uint32_t rom_bytes = GAME_ROM_BYTES;
#if GAME_STREAM
    rom_bytes = *(const uint32_t *)0x2201f008u;
#endif
    if (!out || !game_banked_textures_open(data, bytes, rom_bytes, expected_faces, &textures))
        return 0;
    banked_textures = textures;
    *out = (WorldTextures){.data = data, .bytes = bytes, .faces = textures.faces,
                           .size = textures.size, .palette = textures.palette};
    return 1;
}

uint16_t world_texture_palette(const WorldTextures *textures, unsigned index)
{
    uint16_t value = 0;
    if (textures && textures->data == banked_textures.data)
        game_banked_texture_palette(&banked_textures, index, &value);
    return value;
}

int world_banked_texture_face(const WorldTextures *textures, unsigned face, unsigned mode,
                              RasterTexture *texture, uint8_t *flat_index, GameBankChart *chart)
{
    if (!textures || textures->data != banked_textures.data || !texture || !flat_index ||
        !game_banked_texture_face(&banked_textures, face, mode, chart)) return -1;
    *flat_index = chart->flat_index;
    if (!chart->present) return 0;
    *texture = (RasterTexture){.width = (uint16_t)textures->size,
                               .height = (uint16_t)textures->size,
                               .masked = (uint8_t)(RASTER_TEXTURE_CLAMP | chart->masked),
                               .capacity_pixels = textures->size * textures->size};
    return 1;
}

const uint8_t *world_banked_texture_pixels(const GameBankChart *chart)
{
    const uint8_t *window = game_bank_window(chart->page);
    return window ? window + chart->offset : 0;
}

int world_texture_face(const WorldTextures *textures, unsigned face, unsigned mode,
                       RasterTexture *texture, uint8_t *flat_index)
{
    GameBankChart chart;
    int result = world_banked_texture_face(textures, face, mode, texture, flat_index, &chart);
    if (result == 1 && !(texture->pixels = world_banked_texture_pixels(&chart))) return -1;
    return result;
}
#else
typedef int GameUnbankedTextureBuild;
#endif
