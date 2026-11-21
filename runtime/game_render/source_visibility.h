#ifndef GAME_RENDER_SOURCE_VISIBILITY_H
#define GAME_RENDER_SOURCE_VISIBILITY_H

#include <stdint.h>

typedef struct {
    const uint8_t *data;
    uint32_t faces, clusters, nodes, row_bytes, plane_offset, row_offset;
} GameRenderVisibility;

int game_render_visibility_open(const uint8_t *data, uint32_t bytes, uint32_t faces,
                               GameRenderVisibility *out);
/* A null result means retain every face. The eye is source-space Q16.16. */
const uint8_t *game_render_visibility_row(const GameRenderVisibility *packet, const int32_t eye[3]);

#endif
