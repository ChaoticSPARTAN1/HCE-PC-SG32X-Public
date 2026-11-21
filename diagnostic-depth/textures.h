#ifndef WORLD_TEXTURES_H
#define WORLD_TEXTURES_H
#include "raster.h"
enum { WORLD_FLAT=0,WORLD_BASE=1,WORLD_BAKED=2 };
typedef struct {const uint8_t *data;uint32_t bytes,faces,size,palette,face_offset,palette_offset,pixel_offset;} WorldTextures;
int world_textures_open(const uint8_t *data,uint32_t bytes,uint32_t expected_faces,WorldTextures *out,const RasterHooks *hooks);
uint16_t world_texture_palette(const WorldTextures *textures,unsigned index);
/* Returns 1 for a configured chart, 0 for an explicitly missing chart, -1 for
   invalid arguments. Flat mode still obtains the shared palette's flat index. */
int world_texture_face(const WorldTextures *textures,unsigned face,unsigned mode,RasterTexture *texture,uint8_t *flat_index);
#endif
