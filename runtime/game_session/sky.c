#include "sky.h"

enum { SKY_CLEAR = 255, SKY_PALETTE_LIMIT = 253, SKY_SIZE = 96 };

static uint32_t word(const uint8_t *p)
{
    return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3];
}

bool game_sky_open(const uint8_t *data, uint32_t bytes, unsigned world_colors, GameSky *out)
{
    if (!data || !out || bytes < 20 || !world_colors || world_colors >= SKY_PALETTE_LIMIT ||
        word(data) != UINT32_C(0x534b5931) || word(data + 4) != bytes ||
        word(data + 8) != SKY_SIZE || word(data + 12) != world_colors) return false;
    unsigned count = word(data + 16);
    if (count > SKY_PALETTE_LIMIT - world_colors || bytes != 20 + 2 * count + 6 * SKY_SIZE * SKY_SIZE)
        return false;
    const uint8_t *atlas = data + 20 + 2 * count;
    for (unsigned i = 0; i < count; ++i)
        if (data[20 + 2 * i] & 0x80) return false;
    for (unsigned i = 0; i < 6 * SKY_SIZE * SKY_SIZE; ++i)
        if (atlas[i] != SKY_CLEAR && (!atlas[i] || atlas[i] >= world_colors + count)) return false;
    *out = (GameSky){data + 20, atlas, (uint16_t)world_colors, (uint16_t)count};
    return true;
}

void game_sky_palette(const GameSky *sky, volatile uint16_t *palette)
{
    for (unsigned i = 0; i < sky->color_count; ++i)
        palette[sky->first_color + i] = (uint16_t)(sky->colors[2 * i] * 256u + sky->colors[2 * i + 1]);
}

static int32_t magnitude(int32_t value) { return value < 0 ? -value : value; }

static unsigned cube_pixel(int32_t x, int32_t y, int32_t z)
{
    int32_t ax = magnitude(x), ay = magnitude(y), az = magnitude(z), u, v, major;
    unsigned face;
    if (ax >= ay && ax >= az) {
        major = ax;
        face = x < 0;
        u = x < 0 ? -y : y;
        v = -z;
    } else if (ay >= az) {
        major = ay;
        face = 2u + (y < 0);
        u = y < 0 ? x : -x;
        v = -z;
    } else {
        major = az;
        face = 4u + (z < 0);
        u = y;
        v = z < 0 ? -x : x;
    }
    if (!major) return 0;
    unsigned col = (unsigned)(u + major) * SKY_SIZE / (2u * (unsigned)major);
    unsigned row = (unsigned)(v + major) * SKY_SIZE / (2u * (unsigned)major);
    if (col == SKY_SIZE) col--;
    if (row == SKY_SIZE) row--;
    return (face * SKY_SIZE + row) * SKY_SIZE + col;
}

void game_sky_draw(const GameSky *sky, const ViewCamera *camera, unsigned width, unsigned height,
                   int32_t tan_x, uint8_t *color, const uint16_t *depth, const RasterHooks *hooks)
{
    if (!sky->pixels || !width || width > 160 || !height || height > 112 || tan_x <= 0 || tan_x > 1048576)
        return;
    int32_t left[3], across[3], down[3];
    int32_t tan_y = (int32_t)((uint32_t)tan_x * height / width);
    if (tan_y <= 0 || tan_y > 1048576) return;
    /* Accumulate in Q24, then sample with Q16 ray components. The origin
       is the center of the first pixel, with no camera translation. */
    for (unsigned i = 0; i < 3; ++i) {
        int32_t right = (int32_t)((int64_t)camera->basis[i] * tan_x / 4194304);
        int32_t up = (int32_t)((int64_t)camera->basis[i + 3] * tan_y / 4194304);
        across[i] = (2 * right) / (int32_t)width;
        down[i] = (-2 * up) / (int32_t)height;
        left[i] = camera->basis[i + 6] / 64 - right + up + across[i] / 2 + down[i] / 2;
    }
    for (unsigned y = 0; y < height; ++y) {
        int32_t x_ray = left[0], y_ray = left[1], z_ray = left[2];
        unsigned base = y * width;
        for (unsigned x = 0; x < width; ++x) {
            unsigned i = base + x;
            if (depth[i] == UINT16_MAX && color[i] == SKY_CLEAR)
                color[i] = sky->pixels[cube_pixel(x_ray / 256, y_ray / 256, z_ray / 256)];
            x_ray += across[0];
            y_ray += across[1];
            z_ray += across[2];
        }
        for (unsigned i = 0; i < 3; ++i) left[i] += down[i];
        if (hooks && hooks->progress) hooks->progress(hooks->context);
    }
}
