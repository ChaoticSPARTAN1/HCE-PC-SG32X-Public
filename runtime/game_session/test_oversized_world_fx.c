#include "world_weapon_fx.h"

#include <assert.h>
#include <limits.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

enum { UNIT = 65536, MAX_AREA = 320 * 224, GUARD = 16, SIDE = WORLD_WEAPON_FX_SIDE };
static const uint8_t ranks[] = {0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5};

typedef struct {
    ViewViewport viewport;
    ViewFrustum frustum;
    int32_t camera[3], position[3];
    uint32_t extent;
    bool additive;
} Fixture;

typedef struct {
    unsigned size, depth;
    int64_t left, top;
} Projected;

static long double focal(unsigned pixels, int32_t tangent)
{
    return floorl(ldexpl((long double)pixels * 8, 32) / tangent + 0.5L);
}

static Projected project(const Fixture *fixture)
{
    long double z = (int64_t)fixture->position[0] - fixture->camera[0];
    long double x = (int64_t)fixture->position[1] - fixture->camera[1];
    long double y = (int64_t)fixture->position[2] - fixture->camera[2];
    const ViewFrustum frustum = fixture->frustum;
    const ViewViewport viewport = fixture->viewport;
    if (z < frustum.near_z || z > frustum.far_z) return (Projected){0};

    long double fx = focal(viewport.width, frustum.tan_x), fy = focal(viewport.height, frustum.tan_y);
    unsigned size = (unsigned)floorl(ldexpl(fx * fixture->extent / z, -20));
    long double cx, cy;
    if (fabsl(x) * UNIT <= z * frustum.tan_x && fabsl(y) * UNIT <= z * frustum.tan_y) {
        long double dx16 = roundl(ldexpl(truncl(ldexpl(x / z, 20)) * fx, -36));
        long double dy16 = roundl(ldexpl(truncl(ldexpl(y / z, 20)) * fy, -36));
        cx = floorl(viewport.width / 2.0L + dx16 / 16);
        cy = floorl(viewport.height / 2.0L - dy16 / 16);
    } else {
        cx = viewport.width / 2 + truncl(ldexpl(x * fx / z, -20));
        cy = viewport.height / 2 - truncl(ldexpl(y * fy / z, -20));
    }
    long double depth_ratio = ((z - frustum.near_z) * frustum.far_z) / (z * (frustum.far_z - frustum.near_z));
    long double quantized = ldexpl(floorl(ldexpl(depth_ratio, 30)), -30);
    unsigned depth = (unsigned)roundl(quantized * 65534);
    return (Projected){size, depth, (int64_t)cx - size / 2, (int64_t)cy - size / 2};
}

static unsigned texel(unsigned offset, unsigned size, unsigned viewport_width)
{
    if (size <= 2 * viewport_width)
        return (unsigned)(((uint64_t)offset * ((SIDE * (1u << 16)) / size)) / (1u << 16));
    return (unsigned)((uint64_t)offset * SIDE / size);
}

static void service(void *context)
{
    ++*(unsigned *)context;
}

static Projected verify(const Fixture *fixture)
{
    const ViewViewport viewport = fixture->viewport;
    const size_t area = (size_t)viewport.width * viewport.height;
    uint8_t frame[WORLD_WEAPON_FX_FRAME_BYTES], remap[16], blend[16 * 256];
    static uint8_t colors[MAX_AREA + 2 * GUARD];
    static uint16_t depth[MAX_AREA + 2 * GUARD], before_depth[MAX_AREA + 2 * GUARD];
    memset(colors, 222, sizeof(colors));
    memset(depth, 17, sizeof(depth));
    for (unsigned i = 0; i < sizeof(frame); ++i) {
        static const unsigned alpha[] = {0, 8, 15, 15, 15};
        frame[i] = (uint8_t)((((i % SIDE) * 3 + (i / SIDE) * 7) % 16) * 16 + alpha[i % 5]);
    }
    for (unsigned i = 0; i < sizeof(remap); ++i) remap[i] = (uint8_t)(20 + i);
    for (unsigned i = 0; i < sizeof(blend); ++i) blend[i] = (uint8_t)(i % 256 + 2 * (i / 256) + 1);

    const Projected expected = project(fixture);
    for (size_t i = 0; i < area; ++i) {
        colors[GUARD + i] = (uint8_t)(i % 17 + 1);
        depth[GUARD + i] = i % 4 == 0 ? 0 : i % 4 == 1 && expected.depth ?
                           (uint16_t)(expected.depth - 1) : i % 4 == 2 ? (uint16_t)expected.depth : UINT16_MAX;
    }
    memcpy(before_depth, depth, sizeof(depth));
    ViewCamera camera = {{fixture->camera[0], fixture->camera[1], fixture->camera[2]},
                         {0, 1073741824, 0, 0, 0, 1073741824, 1073741824, 0, 0}};
    ViewPrepared view;
    assert(view_prepare(&camera, &fixture->frustum, &viewport, &view) == VIEW_OK);
    unsigned rows = 0, expected_rows = 0;
    const RasterHooks hooks = {service, &rows};
    bool changed = world_weapon_fx_draw(frame, fixture->extent, fixture->position, &view,
                                        colors + GUARD, depth + GUARD, fixture->additive ? NULL : remap,
                                        fixture->additive ? blend : NULL, &hooks);

    bool expected_changed = false;
    for (unsigned y = 0; y < viewport.height; ++y) {
        int64_t offset_y = (int64_t)y - expected.top;
        bool in_row = expected.size && offset_y >= 0 && offset_y < expected.size;
        bool in_any_column = false;
        for (unsigned x = 0; x < viewport.width; ++x) {
            int64_t offset_x = (int64_t)x - expected.left;
            size_t dst = (size_t)y * viewport.width + x;
            uint8_t background = (uint8_t)(dst % 17 + 1), value = background;
            if (in_row && offset_x >= 0 && offset_x < expected.size) {
                in_any_column = true;
                if (expected.depth <= before_depth[GUARD + dst]) {
                    unsigned sx = texel((unsigned)offset_x, expected.size, viewport.width);
                    unsigned sy = texel((unsigned)offset_y, expected.size, viewport.width);
                    assert(sx < SIDE && sy < SIDE);
                    unsigned pixel = frame[sy * SIDE + sx], alpha = pixel % 16, index = pixel / 16;
                    if (alpha == 15 || alpha > ranks[(y % 4) * 4 + x % 4])
                        value = fixture->additive ? blend[index * 256 + background] : remap[index];
                }
            }
            expected_changed |= value != background;
            assert(colors[GUARD + dst] == value);
        }
        expected_rows += in_any_column;
    }
    assert(rows == expected_rows && changed == expected_changed);
    assert(!memcmp(depth, before_depth, sizeof(depth)));
    for (unsigned i = 0; i < GUARD; ++i)
        assert(colors[i] == 222 && colors[GUARD + area + i] == 222);
    return expected;
}

int main(void)
{
    const ViewFrustum frustum = {256, 64 * UNIT, UNIT, UNIT * 28 / 80};
    Fixture centered = {{0, 0, 80, 28}, frustum, {0, 0, 0}, {2 * UNIT, 0, 0}, UNIT, false};
    assert(verify(&centered).size == 20);
    centered.extent = 8 * UNIT;
    assert(verify(&centered).size == 160);
    centered.extent += UNIT / 16;
    assert(verify(&centered).size == 161);
    centered.extent = UNIT;
    centered.position[0] = UNIT / 8;
    assert(verify(&centered).size == 320);

    Fixture split = centered;
    split.viewport = (ViewViewport){12, 28, 80, 28};
    split.camera[0] = UNIT;
    split.camera[1] = -UNIT;
    split.position[0] += split.camera[0];
    split.position[1] = split.camera[1] + 38912;
    split.additive = true;
    assert(verify(&split).left == 70);
    split.position[1] = split.camera[1] - 38912;
    assert(verify(&split).left + 320 == 10);
    split.position[1] = split.camera[1];
    split.position[2] = 39526;
    assert(verify(&split).top < 0);

    Fixture huge = {{0, 0, 320, 224}, {256, 64 * UNIT, 4096, 4096},
                    {0, 0, 0}, {256, 0, 0}, 16u * UNIT, true};
    assert(verify(&huge).size == 10485760);
    huge.position[1] = 8 * UNIT;
    assert(verify(&huge).left == 160);
    huge.position[1] = INT32_MAX;
    huge.position[2] = INT32_MIN;
    assert(verify(&huge).left > INT32_MAX);
    huge.position[1] = 0;
    huge.position[2] = 0;
    huge.position[0] = 255;
    assert(verify(&huge).size == 0);
    huge.position[0] = frustum.far_z;
    assert(verify(&huge).size > 0);
    huge.position[0] += 1;
    assert(verify(&huge).size == 0);

    Fixture tiny = {{3, 13, 3, 2}, {256, 64 * UNIT, UNIT, UNIT},
                    {0, 0, 0}, {2 * UNIT, 0, 0}, 10u * UNIT, false};
    assert(verify(&tiny).size == 7);

    for (int i = 1; i <= 144; ++i) {
        centered.position[0] = 256 + i * 1280;
        centered.position[1] = (i % 6 - 3) * 32768;
        centered.position[2] = (i % 8 - 4) * 12288;
        centered.extent = (unsigned)(i % 16 + 1) * UNIT;
        centered.additive = i % 2 != 0;
        verify(&centered);
    }
    puts("Original scalar oracle passed legacy and oversized projection, sampling, depth, guards, and hooks");
    return 0;
}
