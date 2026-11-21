#ifndef RASTER_H
#define RASTER_H
#include <stdint.h>

enum { RASTER_FLAT=0, RASTER_AFFINE=1, RASTER_PERSPECTIVE_16=2 };
enum { RASTER_TEXTURE_MASK_ZERO=1, RASTER_TEXTURE_CLAMP=2 };
typedef enum { RASTER_OK=0, RASTER_INVALID, RASTER_RANGE, RASTER_DEGENERATE } RasterStatus;
/* Screen coordinates are signed 16.4, UVs signed 16.16; q is positive 16.16.
   Depth is projected/monotonic uint16, smaller near; 65535 is the clear value.
   Projection/near-plane clipping belongs to the caller, before this API. */
typedef struct { int32_t x,y,u,v,q; uint16_t depth; } RasterVertex;
typedef struct {
    uint8_t *color; uint16_t *depth;
    uint16_t width,height,stride,clip_x0,clip_y0,clip_x1,clip_y1;
    uint32_t capacity_pixels;
} RasterSurface;
/* The legacy masked member carries explicit texture flags: bit0 masks zero,
   bit1 clamps UV to the edge. Zero retains the original opaque/wrap behavior. */
typedef struct { const uint8_t *pixels; uint16_t width,height; uint8_t masked; uint32_t capacity_pixels; } RasterTexture;
typedef struct { uint32_t submitted,drawn,degenerate,rejected,tested,covered,depth_rejected,masked,written; } RasterStats;
typedef void (*RasterProgress)(void *context);
typedef struct { RasterProgress progress; void *context; } RasterHooks;

RasterStatus raster_surface_valid(const RasterSurface *surface);
RasterStatus raster_clear(RasterSurface *surface,uint8_t color,const RasterHooks *hooks);
RasterStatus raster_triangle(RasterSurface *surface,const RasterVertex vertices[3],
                            unsigned mode,uint8_t flat_color,const RasterTexture *texture,
                            RasterStats *stats,const RasterHooks *hooks);
#endif
