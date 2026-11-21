#include "textures.h"
static uint32_t word(const uint8_t *p)
{return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3];}
int world_textures_open(const uint8_t *data,uint32_t bytes,uint32_t expected_faces,WorldTextures *out,const RasterHooks *hooks)
{
    WorldTextures t;uint32_t i,j,pixels;
    if(!data || !out || bytes<64 || word(data)!=0x54585035 || word(data+4)!=1 || word(data+8)!=bytes)return 0;
    t.data=data;t.bytes=bytes;t.faces=word(data+12);t.size=word(data+16);t.palette=word(data+20);
    t.face_offset=word(data+24);t.palette_offset=word(data+28);t.pixel_offset=word(data+32);pixels=word(data+36);
    if(!t.faces || t.faces!=expected_faces || t.faces>(bytes-64)/20 || (t.size!=16 && t.size!=32) || !t.palette || t.palette>252 ||
       t.face_offset!=64 || t.palette_offset!=64+t.faces*20 || t.palette*2>bytes-t.palette_offset || t.pixel_offset<t.palette_offset+t.palette*2 ||
       t.pixel_offset>bytes || pixels!=bytes-t.pixel_offset)return 0;
    for(i=40;i<64;i+=4)if(word(data+i))return 0;
    for(i=0;i<t.faces;i++) {
        const uint8_t *f=data+t.face_offset+i*20;
        if(word(f)!=i || (word(f+4)&~1u) || word(f+8)>=t.palette)return 0;
        for(j=12;j<=16;j+=4) {
            uint32_t offset=word(f+j);
            if(offset!=UINT32_MAX && (offset<t.pixel_offset || offset>bytes || t.size*t.size>bytes-offset))return 0;
        }
        if(hooks && hooks->progress && !(i&31))hooks->progress(hooks->context);
    }
    for(i=t.pixel_offset;i<bytes;i++) {
        if(data[i]>=t.palette)return 0;
        if(hooks && hooks->progress && !(i&255))hooks->progress(hooks->context);
    }
    *out=t;return 1;
}
uint16_t world_texture_palette(const WorldTextures *t,unsigned index)
{const uint8_t *p=t->data+t->palette_offset+index*2;return (uint16_t)(p[0]*256u+p[1]);}
int world_texture_face(const WorldTextures *t,unsigned face,unsigned mode,RasterTexture *texture,uint8_t *flat_index)
{
    const uint8_t *f;uint32_t offset;
    if(!t || !texture || !flat_index || face>=t->faces || mode>WORLD_BAKED)return -1;
    f=t->data+t->face_offset+face*20;*flat_index=(uint8_t)word(f+8);
    if(mode==WORLD_FLAT)return 0;
    offset=word(f+(mode==WORLD_BASE ? 12 : 16));if(offset==UINT32_MAX)return 0;
    texture->pixels=t->data+offset;texture->width=texture->height=(uint16_t)t->size;texture->capacity_pixels=t->size*t->size;
    texture->masked=(uint8_t)(RASTER_TEXTURE_CLAMP|(word(f+4)&RASTER_TEXTURE_MASK_ZERO));return 1;
}
