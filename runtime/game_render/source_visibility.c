#include "source_visibility.h"

#define MAGIC UINT32_C(0x50565331)
#define TERMINAL UINT32_C(0x80000000)
#define UNKNOWN UINT32_MAX
#define HEADER_BYTES 32u

static uint32_t word(const uint8_t *p)
{
#if defined(__sh__)
    return *(const uint32_t *)p;
#else
    return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3];
#endif
}

static int32_t signed_word(const uint8_t *p)
{
    uint32_t n = word(p);
    return n <= INT32_MAX ? (int32_t)n : -1 - (int32_t)(UINT32_MAX - n);
}

static uint32_t magnitude(int32_t n)
{
    return n < 0 ? 0u - (uint32_t)n : (uint32_t)n;
}

static int child_valid(uint32_t child, uint32_t nodes, uint32_t clusters)
{
    if (child == UNKNOWN) return 1;
    return (child & TERMINAL) ? (child & ~TERMINAL) < clusters : child < nodes;
}

int game_render_visibility_open(const uint8_t *data, uint32_t bytes, uint32_t faces,
                               GameRenderVisibility *out)
{
    if (!data || !out || ((uintptr_t)data & 3u) || bytes < HEADER_BYTES || bytes > (4u << 20) ||
        word(data) != MAGIC || word(data + 4) != bytes || word(data + 8) != faces ||
        !faces || faces > 65535 || word(data + 28)) return 0;
    uint32_t clusters = word(data + 12), nodes = word(data + 16), planes = word(data + 20);
    if (!clusters || clusters > 4096 || !nodes || nodes > 65535 || !planes || planes > 65535) return 0;
    uint32_t plane_offset = HEADER_BYTES + nodes * 12;
    uint32_t row_offset = plane_offset + planes * 16;
    uint32_t row_bytes = (faces + 7) >> 3;
    if (word(data + 24) != row_offset || row_offset + row_bytes * clusters != bytes) return 0;
    const uint8_t *node = data + HEADER_BYTES;
    for (uint32_t i = 0; i < nodes; i++, node += 12) {
        if (word(node) >= planes || !child_valid(word(node + 4), nodes, clusters) ||
            !child_valid(word(node + 8), nodes, clusters)) return 0;
    }
    const uint8_t *plane = data + plane_offset;
    for (uint32_t i = 0; i < planes; i++, plane += 16) {
        uint32_t x = magnitude(signed_word(plane)), y = magnitude(signed_word(plane + 4));
        uint32_t z = magnitude(signed_word(plane + 8)), d = magnitude(signed_word(plane + 12));
        if (x > (1u << 30) || y > (1u << 30) || z > (1u << 30) || x + y + z > INT32_MAX ||
            d > (1u << 27)) return 0;
    }
    GameRenderVisibility result = {data, faces, clusters, nodes, row_bytes, plane_offset, row_offset};
    *out = result;
    return 1;
}

const uint8_t *game_render_visibility_row(const GameRenderVisibility *packet, const int32_t eye[3])
{
    if (!packet || !packet->data || !eye) return 0;
    uint32_t current = 0;
    /* A plane normal is rounded by at most half a Q30 unit per component.
       Plane distance is rounded by at most half a Q16 unit. In Q46 these
       errors bound the source sign disagreement for any given Q16 eye. */
    uint64_t error = ((uint64_t)magnitude(eye[0]) + magnitude(eye[1]) + magnitude(eye[2]) + 1) / 2;
    error += UINT64_C(1) << 29;
    for (uint32_t step = 0; step < packet->nodes && step < 128; step++) {
        const uint8_t *node = packet->data + HEADER_BYTES + current * 12;
        const uint8_t *plane = packet->data + packet->plane_offset + word(node) * 16;
        int64_t distance = (int64_t)signed_word(plane) * eye[0] +
                           (int64_t)signed_word(plane + 4) * eye[1] +
                           (int64_t)signed_word(plane + 8) * eye[2] -
                           (int64_t)signed_word(plane + 12) * (UINT32_C(1) << 30);
        if (distance >= -(int64_t)error && distance <= (int64_t)error) return 0;
        current = word(node + (distance < 0 ? 4 : 8));
        if (current == UNKNOWN) return 0;
        if (current & TERMINAL) {
            return packet->data + packet->row_offset + (current & ~TERMINAL) * packet->row_bytes;
        }
    }
    return 0;
}
