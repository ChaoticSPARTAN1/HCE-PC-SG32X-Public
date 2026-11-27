#include "grenade_fx.h"

#include <assert.h>
#include <stdio.h>
#include <string.h>

enum { WIDTH = 80, HEIGHT = 28, AREA = WIDTH * HEIGHT, GUARD = 8, UNIT = 65536 };

static ViewPrepared prepare(unsigned x, unsigned y)
{
    const ViewCamera camera = {{0, 0, 0}, {0, 1073741824, 0, 0, 0, 1073741824, 1073741824, 0, 0}};
    const ViewFrustum frustum = {256, 64 * UNIT, UNIT, UNIT * HEIGHT / WIDTH};
    const ViewViewport viewport = {(uint16_t)x, (uint16_t)y, WIDTH, HEIGHT};
    ViewPrepared view;
    assert(view_prepare(&camera, &frustum, &viewport, &view) == VIEW_OK);
    return view;
}

static void count_row(void *context)
{
    ++*(unsigned *)context;
}

static void test_frames(void)
{
    uint8_t frames[2 * WORLD_WEAPON_FX_FRAME_BYTES] = {0};
    frames[0] = 0x1f;
    frames[WORLD_WEAPON_FX_FRAME_BYTES] = 0x2f;
    const uint32_t start = UINT32_MAX - 1;
    assert(*world_weapon_fx_frame(frames, 2, 4, start - start) == 0x1f);
    assert(*world_weapon_fx_frame(frames, 2, 4, UINT32_MAX - start) == 0x1f);
    assert(*world_weapon_fx_frame(frames, 2, 4, 0u - start) == 0x2f);
    assert(*world_weapon_fx_frame(frames, 2, 4, 1u - start) == 0x2f);
    assert(!world_weapon_fx_frame(frames, 2, 4, 2u - start));
    assert(!world_weapon_fx_frame(frames, 2, 4, (start - 1) - start));
    assert(!world_weapon_fx_frame(frames, 2, 0, 0));
    assert(!world_weapon_fx_frame(frames, 5, 4, 0));
}

static void test_two_viewports(void)
{
    const ViewPrepared first = prepare(0, 0), second = prepare(10, HEIGHT);
    const int32_t position[] = {2 * UNIT, 0, 0};
    uint8_t frame[WORLD_WEAPON_FX_FRAME_BYTES];
    const uint8_t palette[16] = {0, 4, 5};
    uint8_t blend[16 * 256];
    uint8_t color[2 * AREA + 2 * GUARD];
    uint16_t depth[2 * AREA + 2 * GUARD], original_depth[2 * AREA + 2 * GUARD];
    unsigned serviced = 0;
    const RasterHooks hooks = {count_row, &serviced};
    memset(frame, 0x2f, sizeof(frame));
    /* The top-left texel is transparent. Remaining texels add 3 to the
       background through this synthetic lookup table. */
    frame[0] = 0x20;
    for (unsigned i = 0; i < sizeof(blend); ++i)
        blend[i] = (i >> 8) == 2 && (i & 255u) <= 252 ? (uint8_t)(i + 3) : (uint8_t)i;
    memset(color, 1, sizeof(color));
    memset(depth, 0, sizeof(depth));
    for (unsigned y = 0; y < HEIGHT; ++y)
        for (unsigned x = 0; x < WIDTH; ++x)
            depth[GUARD + AREA + y * WIDTH + x] = x < WIDTH / 2 ? UINT16_MAX : 0;
    memcpy(original_depth, depth, sizeof(depth));

    assert(!world_weapon_fx_draw(frame, UNIT, position, &first, color + GUARD, depth + GUARD,
                                 palette, NULL, NULL));
    assert(world_weapon_fx_draw(frame, UNIT, position, &second, color + GUARD + AREA, depth + GUARD + AREA,
                                NULL, blend, &hooks));

    assert(serviced == 20);
    assert(!memcmp(depth, original_depth, sizeof(depth)));
    for (unsigned i = 0; i < GUARD + AREA; ++i) assert(color[i] == 1);
    for (unsigned y = 0; y < HEIGHT; ++y)
        for (unsigned x = 0; x < WIDTH; ++x) {
            bool covered = x >= 30 && x < 40 && y >= 4 && y < 24 && !(x < 32 && y < 6);
            assert(color[GUARD + AREA + y * WIDTH + x] == (covered ? 4 : 1));
        }
    for (unsigned i = GUARD + 2 * AREA; i < sizeof(color); ++i) assert(color[i] == 1);

    memset(depth + GUARD, 255, AREA * sizeof(*depth));
    assert(world_weapon_fx_draw(frame, UNIT, position, &first, color + GUARD, depth + GUARD,
                                palette, NULL, NULL));
    assert(color[GUARD + 14 * WIDTH + 40] == 5);
}

static void test_clip(void)
{
    const ViewPrepared view = prepare(10, HEIGHT);
    const uint8_t palette[16] = {0, 4};
    const int32_t edge[] = {2 * UNIT, 2 * UNIT + UNIT / 4, 0};
    const int32_t offscreen[] = {2 * UNIT, 4 * UNIT, 0};
    const int32_t near[] = {255, 0, 0}, far[] = {65 * UNIT, 0, 0};
    const int32_t center[] = {2 * UNIT, 0, 0};
    uint8_t frame[WORLD_WEAPON_FX_FRAME_BYTES];
    uint8_t color[AREA + 2 * GUARD];
    uint16_t depth[AREA];
    memset(frame, 0x1f, sizeof(frame));
    memset(color, 0, sizeof(color));
    memset(depth, 255, sizeof(depth));

    assert(world_weapon_fx_draw(frame, UNIT, edge, &view, color + GUARD, depth, palette, NULL, NULL));
    for (unsigned y = 0; y < HEIGHT; ++y)
        for (unsigned x = 0; x < WIDTH; ++x)
            assert(color[GUARD + y * WIDTH + x] == (x >= 75 && y >= 4 && y < 24 ? 4 : 0));
    for (unsigned i = 0; i < GUARD; ++i)
        assert(color[i] == 0 && color[GUARD + AREA + i] == 0);

    assert(!world_weapon_fx_draw(frame, UNIT, offscreen, &view, color + GUARD, depth, palette, NULL, NULL));
    assert(!world_weapon_fx_draw(frame, UNIT, near, &view, color + GUARD, depth, palette, NULL, NULL));
    assert(!world_weapon_fx_draw(frame, UNIT, far, &view, color + GUARD, depth, palette, NULL, NULL));
    assert(!world_weapon_fx_draw(frame, 17u * UNIT, center, &view, color + GUARD, depth, palette, NULL, NULL));
    assert(world_weapon_fx_draw(frame, 16u * UNIT, center, &view, color + GUARD, depth, palette, NULL, NULL));

    memset(frame, 0x18, sizeof(frame));
    memset(color, 0, sizeof(color));
    assert(world_weapon_fx_draw(frame, UNIT, center, &view, color + GUARD, depth, palette, NULL, NULL));
    unsigned covered = 0;
    for (unsigned i = GUARD; i < GUARD + AREA; ++i) covered += color[i] == 4;
    assert(covered == 200);
}

static void test_existing_layer_wrappers(void)
{
    const ViewPrepared view = prepare(0, 0);
    const int32_t position[] = {2 * UNIT, 0, 0};
    uint8_t frames[2 * WORLD_WEAPON_FX_FRAME_BYTES], color[AREA];
    uint16_t depth[AREA];
    GrenadeFx fx = {0};
    const unsigned target = 14 * WIDTH + 40;
    memset(frames, 0x1f, WORLD_WEAPON_FX_FRAME_BYTES);
    memset(frames + WORLD_WEAPON_FX_FRAME_BYTES, 0x2f, WORLD_WEAPON_FX_FRAME_BYTES);
    memset(color, 0, sizeof(color));
    memset(depth, 255, sizeof(depth));
    fx.layers[0] = (GrenadeFxLayer){frames, UNIT, 2, 2, 0, 0};
    fx.remap[1] = 7;
    fx.remap[2] = 9;
    fx.mounted[0] = (GrenadeFxLayer){frames, UNIT, 2, 2, 2, 0};
    fx.mounted_remap[1] = 11;
    fx.mounted_remap[2] = 13;

    assert(grenade_fx_draw(&fx, 0, 0, position, &view, color, depth, NULL));
    assert(color[target] == 7);
    assert(grenade_fx_draw(&fx, 0, 1, position, &view, color, depth, NULL));
    assert(color[target] == 9);
    assert(!grenade_fx_draw(&fx, 0, 2, position, &view, color, depth, NULL));
    assert(!mounted_fx_draw(&fx, 0, 0, position, &view, color, depth, NULL, true));
    assert(color[target] == 9);
    assert(mounted_fx_draw(&fx, 0, 1, position, &view, color, depth, NULL, false));
    assert(color[target] == 13);

    /* Scorpion 90mm cannon flash (layer 2) stays visible to the driver (own_view=true). */
    fx.mounted[FX_SCORPION_CANNON_LAYER] = (GrenadeFxLayer){frames, 6 * UNIT, 2, 2, 2, 0};
    assert(mounted_fx_draw(&fx, FX_SCORPION_CANNON_LAYER, 0, position, &view, color, depth, NULL, true));
    assert(color[target] == 11);
}

static void test_orb_and_rocket(void)
{
    const ViewPrepared view = prepare(10, HEIGHT);
    const int32_t pos[] = {3 * UNIT, 0, 0};
    const int32_t tail[] = {3 * UNIT + UNIT, UNIT, 0};
    uint8_t color[AREA + 2 * GUARD];
    uint16_t depth[AREA], original[AREA];

    memset(color, 1, sizeof(color));
    memset(depth, 0, sizeof(depth));
    assert(!world_weapon_fx_draw_orb(pos, UNIT / 4, 20, 21, NULL, 0, &view, color + GUARD, depth));
    assert(!world_weapon_fx_draw_rocket(pos, tail, UNIT / 4, 20, 21, 22, &view, color + GUARD, depth));

    memset(depth, 255, sizeof(depth));
    memcpy(original, depth, sizeof(depth));
    assert(world_weapon_fx_draw_orb(pos, UNIT / 4, 20, 21, NULL, 0, &view, color + GUARD, depth));
    assert(!memcmp(depth, original, sizeof(depth)));
    assert(color[GUARD + 14 * WIDTH + 40] == 20);
    for (unsigned i = 0; i < GUARD; ++i)
        assert(color[i] == 1 && color[GUARD + AREA + i] == 1);

    /* Tailed orb (Scorpion 90mm shell) writes both core and smoke tail. */
    memset(color, 1, sizeof(color));
    assert(world_weapon_fx_draw_orb(pos, UNIT / 3, 30, 31, tail, 32, &view, color + GUARD, depth));
    unsigned saw_core = 0, saw_tail = 0;
    for (unsigned i = GUARD; i < GUARD + AREA; ++i) {
        saw_core += color[i] == 30;
        saw_tail += color[i] == 32;
    }
    assert(saw_core > 0 && saw_tail > 0);

    /* Two-part rocket exhaust writes bright core and dark smoke trail. */
    memset(color, 1, sizeof(color));
    assert(world_weapon_fx_draw_rocket(pos, tail, UNIT / 4, 40, 41, 42, &view, color + GUARD, depth));
    unsigned saw_rocket_core = 0, saw_smoke = 0;
    for (unsigned i = GUARD; i < GUARD + AREA; ++i) {
        saw_rocket_core += color[i] == 40;
        saw_smoke += color[i] == 42;
    }
    assert(saw_rocket_core > 0 && saw_smoke > 0);
    assert(!memcmp(depth, original, sizeof(depth)));
}

static void test_blood_and_scorch(void)
{
    const ViewPrepared view = prepare(0, 0);
    const int32_t pos[] = {2 * UNIT, 0, 0};
    uint8_t color[AREA + 2 * GUARD];
    uint16_t depth[AREA], original[AREA];

    memset(color, 0, sizeof(color));
    memset(depth, 0, sizeof(depth));
    assert(!world_weapon_fx_draw_blood_droplets(pos, 0, 42, 50, 51, &view, color + GUARD, depth));
    assert(!world_weapon_fx_draw_scorch(pos, UNIT / 2, 0, 30, 60, 61, &view, color + GUARD, depth));

    memset(depth, 255, sizeof(depth));
    memcpy(original, depth, sizeof(depth));
    assert(world_weapon_fx_draw_blood_droplets(pos, 1, 42, 50, 51, &view, color + GUARD, depth));
    unsigned blood_px = 0;
    for (unsigned i = GUARD; i < GUARD + AREA; ++i)
        blood_px += (color[i] == 50 || color[i] == 51);
    /* 5-8 droplets of 2-4 px each -> crisp scattered droplets, never giant blobs. */
    assert(blood_px >= 6 && blood_px <= 36);
    assert(!world_weapon_fx_draw_blood_droplets(pos, 8, 42, 50, 51, &view, color + GUARD, depth));

    memset(color, 0, sizeof(color));
    assert(world_weapon_fx_draw_scorch(pos, UNIT / 2, 1, 30, 60, 61, &view, color + GUARD, depth));
    unsigned scorch_dark = 0, scorch_ember = 0;
    for (unsigned i = GUARD; i < GUARD + AREA; ++i) {
        scorch_dark += color[i] == 60;
        scorch_ember += color[i] == 61;
    }
    assert(scorch_dark > 0 && scorch_ember > 0);
    assert(!world_weapon_fx_draw_scorch(pos, UNIT / 2, 30, 30, 60, 61, &view, color + GUARD, depth));
    assert(!memcmp(depth, original, sizeof(depth)));
    for (unsigned i = 0; i < GUARD; ++i)
        assert(color[i] == 0 && color[GUARD + AREA + i] == 0);
}

static void test_shield_noise_and_tracer(void)
{
    /* Minimal GFX1 (4 non-additive 1-frame layers) + SHN1 (268 bytes). */
    enum { GFX1_BYTES = 48 + 4 * 12 + 4 * 256, SHN1_BYTES = 12 + FX_SHIELD_NOISE_BYTES };
    uint8_t packet[GFX1_BYTES + SHN1_BYTES];
    uint16_t palette[] = {0, 0x001f, 0x7fff};
    memset(packet, 0, sizeof(packet));
    packet[0] = 'G'; packet[1] = 'F'; packet[2] = 'X'; packet[3] = '1';
    packet[6] = (GFX1_BYTES >> 8) & 255u; packet[7] = GFX1_BYTES & 255u;
    packet[11] = 4;
    packet[15] = 16;
    for (unsigned i = 0; i < 4; ++i) {
        uint8_t *row = packet + 48 + i * 12;
        uint32_t off = 48 + 4 * 12 + i * 256;
        row[0] = 1; row[1] = 3;
        row[5] = 1; /* size_q16 = 65536 */
        row[10] = (uint8_t)(off >> 8); row[11] = (uint8_t)(off & 255u);
    }
    uint8_t *shn = packet + GFX1_BYTES;
    shn[0] = 'S'; shn[1] = 'H'; shn[2] = 'N'; shn[3] = '1';
    shn[6] = (SHN1_BYTES >> 8) & 255u; shn[7] = SHN1_BYTES & 255u;
    shn[8] = 16; shn[9] = 16; shn[10] = 15; shn[11] = 0;
    for (unsigned i = 0; i < FX_SHIELD_NOISE_BYTES; ++i) shn[12 + i] = (uint8_t)(i & 15u);

    GrenadeFx fx;
    /* Backwards compatible without SHN1. */
    assert(grenade_fx_open(packet, GFX1_BYTES, palette, 3, &fx));
    assert(game_grenade_fx_shield_noise(&fx) == NULL);
    /* With SHN1. */
    assert(grenade_fx_open(packet, sizeof(packet), palette, 3, &fx));
    const uint8_t *noise = game_grenade_fx_shield_noise(&fx);
    assert(noise != NULL);
    for (unsigned i = 0; i < FX_SHIELD_NOISE_BYTES; ++i) assert(noise[i] == (uint8_t)(i & 15u));
    /* Invalid sample > 15 fails closed. */
    shn[12 + 7] = 16;
    assert(!grenade_fx_open(packet, sizeof(packet), palette, 3, &fx));
    shn[12 + 7] = 7;

    /* Tracer tick-0 wall clamp + split-viewport rendering. */
    uint8_t strip[8] = {0x1f, 0x1f, 0x1f, 0x1f, 0x1f, 0x1f, 0x1f, 0x1f};
    fx.tracer_rules[0] = (MatchTracerRule){{UNIT / 2, 0, 0}, 8 * UNIT, 4096, 4};
    fx.tracer_pixels[0] = strip;
    fx.tracer_remap[1] = 9;
    const ViewPrepared split_view = prepare(0, HEIGHT);
    uint8_t color[AREA];
    uint16_t depth[AREA];

    /* Barrel poked past close wall (end closer than start at tick 0) must not draw. */
    MatchTracer clamped = {.start = {UNIT / 2, 0, 0}, .end = {UNIT / 4, 0, 0}, .tick = 10, .kind = 1};
    memset(color, 0, sizeof(color));
    memset(depth, 255, sizeof(depth));
    assert(!game_tracer_draw(&fx, &clamped, 10, &split_view, color, depth));

    /* Barrel tip occluded behind a wall at tick 0 must not pierce out the back. */
    MatchTracer occluded = {.start = {UNIT / 2, 0, 0}, .end = {4 * UNIT, 0, 0}, .tick = 10, .kind = 1};
    memset(depth, 0, sizeof(depth));
    assert(!game_tracer_draw(&fx, &occluded, 10, &split_view, color, depth));

    /* Normal forward shot in split-screen bottom viewport draws cleanly. */
    MatchTracer valid = {.start = {UNIT, -UNIT / 4, 0}, .end = {4 * UNIT, UNIT / 4, 0}, .tick = 10, .kind = 1};
    memset(depth, 255, sizeof(depth));
    assert(game_tracer_draw(&fx, &valid, 10, &split_view, color, depth));
}

int main(void)
{
    test_frames();
    test_two_viewports();
    test_clip();
    test_existing_layer_wrappers();
    test_orb_and_rocket();
    test_blood_and_scorch();
    test_shield_noise_and_tracer();
    puts("World effects passed frame timing, blend, occlusion, coverage, split clipping, SHN1, tracers, and primitives");
    return 0;
}
