#include "sky.h"

enum { SKY_CLEAR = 255, SKY_PALETTE_LIMIT = 253, SKY_SIZE = 96 };

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
#define SKY_HOT __attribute__((optimize("O2")))
#define SKY_HOT_NOINLINE __attribute__((noinline, optimize("O2")))
#else
#define SKY_HOT
#define SKY_HOT_NOINLINE
#endif

#if defined(__BYTE_ORDER__) && __BYTE_ORDER__ == __ORDER_BIG_ENDIAN__
#define SKY_PACK4(a, b, c, d) (((uint32_t)(a) << 24) | ((uint32_t)(b) << 16) | ((uint32_t)(c) << 8) | (uint32_t)(d))
#else
#define SKY_PACK4(a, b, c, d) (((uint32_t)(d) << 24) | ((uint32_t)(c) << 16) | ((uint32_t)(b) << 8) | (uint32_t)(a))
#endif

static inline uint32_t word(const uint8_t *p)
{
    return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3];
}

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
__attribute__((optimize("Os")))
#endif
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

SKY_HOT static int32_t magnitude(int32_t value) { return value < 0 ? -value : value; }

/* 256-entry L1-cached reciprocal LUT: round(48 * 2^18 / (256 + k + 0.5)). */
static const uint16_t sky_recip_u16[256] = {
    49056u, 48866u, 48677u, 48489u, 48303u, 48118u, 47935u, 47753u, 47572u, 47393u, 47215u, 47039u, 46864u, 46690u, 46517u, 46346u,
    46176u, 46007u, 45839u, 45673u, 45508u, 45344u, 45181u, 45019u, 44859u, 44700u, 44541u, 44384u, 44228u, 44073u, 43919u, 43767u,
    43615u, 43464u, 43315u, 43166u, 43019u, 42872u, 42726u, 42582u, 42438u, 42296u, 42154u, 42013u, 41873u, 41734u, 41596u, 41459u,
    41323u, 41188u, 41054u, 40920u, 40787u, 40656u, 40525u, 40395u, 40265u, 40137u, 40009u, 39882u, 39756u, 39631u, 39507u, 39383u,
    39260u, 39138u, 39017u, 38896u, 38776u, 38657u, 38539u, 38421u, 38304u, 38188u, 38072u, 37958u, 37843u, 37730u, 37617u, 37505u,
    37393u, 37283u, 37173u, 37063u, 36954u, 36846u, 36738u, 36631u, 36525u, 36419u, 36314u, 36210u, 36106u, 36003u, 35900u, 35798u,
    35696u, 35595u, 35495u, 35395u, 35296u, 35197u, 35099u, 35001u, 34904u, 34808u, 34711u, 34616u, 34521u, 34427u, 34333u, 34239u,
    34146u, 34054u, 33962u, 33871u, 33780u, 33689u, 33599u, 33510u, 33421u, 33332u, 33244u, 33157u, 33069u, 32983u, 32897u, 32811u,
    32725u, 32640u, 32556u, 32472u, 32388u, 32305u, 32223u, 32140u, 32058u, 31977u, 31896u, 31815u, 31735u, 31655u, 31576u, 31497u,
    31418u, 31340u, 31262u, 31184u, 31107u, 31031u, 30954u, 30878u, 30803u, 30728u, 30653u, 30578u, 30504u, 30430u, 30357u, 30284u,
    30211u, 30139u, 30067u, 29995u, 29924u, 29853u, 29782u, 29712u, 29642u, 29572u, 29503u, 29434u, 29365u, 29297u, 29229u, 29161u,
    29093u, 29026u, 28960u, 28893u, 28827u, 28761u, 28695u, 28630u, 28565u, 28500u, 28436u, 28372u, 28308u, 28244u, 28181u, 28118u,
    28056u, 27993u, 27931u, 27869u, 27808u, 27746u, 27685u, 27624u, 27564u, 27504u, 27444u, 27384u, 27324u, 27265u, 27206u, 27148u,
    27089u, 27031u, 26973u, 26915u, 26858u, 26801u, 26744u, 26687u, 26631u, 26574u, 26518u, 26462u, 26407u, 26352u, 26297u, 26242u,
    26187u, 26133u, 26079u, 26025u, 25971u, 25917u, 25864u, 25811u, 25758u, 25706u, 25653u, 25601u, 25549u, 25497u, 25446u, 25394u,
    25343u, 25292u, 25242u, 25191u, 25141u, 25091u, 25041u, 24991u, 24941u, 24892u, 24843u, 24794u, 24745u, 24697u, 24648u, 24600u,
};

typedef struct {
    unsigned face;
    int32_t u, v;
} SkySample;

SKY_HOT_NOINLINE static void cube_face_uv_q16(int32_t x, int32_t y, int32_t z, SkySample *out)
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
    if (!major) {
        out->face = 0;
        out->u = 0;
        out->v = 0;
        return;
    }
    uint32_t m = (uint32_t)major;
    uint32_t up = (uint32_t)u + m;
    uint32_t vp = (uint32_t)v + m;
    /* Normalize m into [4096, 8191] while scaling up and vp by the exact same
       power of two using only constant shifts (zero variable-shift calls on SH-2). */
    if (m >= 8192u) {
        if (m >= (UINT32_C(1) << 29)) { m >>= 16; up >>= 16; vp >>= 16; }
        if (m >= (UINT32_C(1) << 21)) { m >>= 8;  up >>= 8;  vp >>= 8;  }
        if (m >= (UINT32_C(1) << 17)) { m >>= 4;  up >>= 4;  vp >>= 4;  }
        if (m >= (UINT32_C(1) << 15)) { m >>= 2;  up >>= 2;  vp >>= 2;  }
        if (m >= (UINT32_C(1) << 14)) { m >>= 1;  up >>= 1;  vp >>= 1;  }
        if (m >= (UINT32_C(1) << 13)) { m >>= 1;  up >>= 1;  vp >>= 1;  }
    } else if (m < 4096u) {
        if (m < 16u)   { m <<= 8; up <<= 8; vp <<= 8; }
        if (m < 256u)  { m <<= 4; up <<= 4; vp <<= 4; }
        if (m < 1024u) { m <<= 2; up <<= 2; vp <<= 2; }
        if (m < 2048u) { m <<= 1; up <<= 1; vp <<= 1; }
        if (m < 4096u) { m <<= 1; up <<= 1; vp <<= 1; }
    }
    uint32_t recip = sky_recip_u16[(m >> 4) & 255u];
    uint32_t uq = ((uint32_t)(uint16_t)up * recip) >> 6;
    uint32_t vq = ((uint32_t)(uint16_t)vp * recip) >> 6;
    const uint32_t max_q16 = ((uint32_t)SKY_SIZE << 16) - 1u;
    if (uq > max_q16) uq = max_q16;
    if (vq > max_q16) vq = max_q16;
    out->face = face;
    out->u = (int32_t)uq;
    out->v = (int32_t)vq;
}

SKY_HOT_NOINLINE static void sky_fill_exact(const uint8_t *pixels, uint8_t *cp, const uint16_t *dp,
                                            unsigned count, int32_t xr, int32_t yr, int32_t zr,
                                            const int32_t across[3])
{
    int32_t ax = across[0], ay = across[1], az = across[2];
    for (unsigned k = 0; k < count; ++k) {
        if ((int16_t)dp[k] == -1 && cp[k] == SKY_CLEAR) {
            SkySample s;
            cube_face_uv_q16(xr, yr, zr, &s);
            cp[k] = pixels[(s.face * SKY_SIZE + ((uint32_t)s.v >> 16)) * SKY_SIZE + ((uint32_t)s.u >> 16)];
        }
        xr += ax;
        yr += ay;
        zr += az;
    }
}

SKY_HOT void game_sky_draw_rect(const GameSky *sky, const ViewCamera *camera,
                                unsigned width, unsigned height,
                                unsigned x_start, unsigned x_end,
                                unsigned y_start, unsigned y_end,
                                int32_t tan_x, uint8_t *color, const uint16_t *depth,
                                const RasterHooks *hooks)
{
    if (!sky || !sky->pixels || !camera || !color || !depth ||
        !width || width > 160 || !height || height > 112 ||
        x_start >= x_end || x_end > width ||
        y_start >= y_end || y_end > height || tan_x <= 0 || tan_x > 1048576)
        return;
    int32_t left[3], across[3], down[3];
    int32_t tan_y = (int32_t)((uint32_t)tan_x * height / width);
    if (tan_y <= 0 || tan_y > 1048576) return;
    /* Accumulate and sample directly in Q24 (cube_face_uv_q16 is scale-invariant).
       The origin is the center of the first pixel, with no camera translation. */
    for (unsigned i = 0; i < 3; ++i) {
        int32_t right = (int32_t)((int64_t)camera->basis[i] * tan_x / 4194304);
        int32_t up = (int32_t)((int64_t)camera->basis[i + 3] * tan_y / 4194304);
        across[i] = (2 * right) / (int32_t)width;
        down[i] = (-2 * up) / (int32_t)height;
        left[i] = camera->basis[i + 6] / 64 - right + up + across[i] / 2 + down[i] / 2 +
                  across[i] * (int32_t)x_start + down[i] * (int32_t)y_start;
    }
    const uint8_t *pixels = sky->pixels;
    int32_t ax = across[0], ay = across[1], az = across[2];
    int32_t ax8 = ax * 8, ay8 = ay * 8, az8 = az * 8;
    uint8_t *crow = color + y_start * width;
    const uint16_t *drow = depth + y_start * width;
    for (unsigned y = y_start; y < y_end; ++y, crow += width, drow += width) {
        int32_t x_ray = left[0], y_ray = left[1], z_ray = left[2];
        unsigned ray_x = x_start;
        unsigned cached_x = width + 1u;
        SkySample cached = {0, 0, 0};
        unsigned x = x_start;
        while (x + 8u <= x_end) {
            const uint16_t *dp = drow + x;
            uint8_t *cp = crow + x;
            bool all_sky = false;
            if (!(((uintptr_t)cp) & 3u)) {
                uint32_t c0, c1;
                __builtin_memcpy(&c0, __builtin_assume_aligned(cp, 4), 4);
                __builtin_memcpy(&c1, __builtin_assume_aligned(cp + 4, 4), 4);
                /* Check 8 color bytes in 2 SDRAM loads: non-SKY_CLEAR pixels skip depth entirely. */
                uint32_t any_c = (((~c0 - UINT32_C(0x01010101)) & c0) |
                                  ((~c1 - UINT32_C(0x01010101)) & c1)) & UINT32_C(0x80808080);
                if (!any_c) {
                    x += 8u;
                    continue;
                }
                if ((c0 & c1) == UINT32_MAX && !(((uintptr_t)dp) & 3u)) {
                    uint32_t d0, d1, d2, d3;
                    __builtin_memcpy(&d0, __builtin_assume_aligned(dp, 4), 4);
                    __builtin_memcpy(&d1, __builtin_assume_aligned(dp + 2, 4), 4);
                    __builtin_memcpy(&d2, __builtin_assume_aligned(dp + 4, 4), 4);
                    __builtin_memcpy(&d3, __builtin_assume_aligned(dp + 6, 4), 4);
                    all_sky = (d0 & d1 & d2 & d3) == UINT32_MAX;
                }
            }
            if (!all_sky) {
                bool any_sky = false;
                for (unsigned k = 0; k < 8u; ++k) {
                    if (cp[k] == SKY_CLEAR && (int16_t)dp[k] == -1) {
                        any_sky = true;
                        break;
                    }
                }
                if (!any_sky) {
                    x += 8u;
                    continue;
                }
            }
            unsigned step = x - ray_x;
            if (step) {
                x_ray += ax * (int32_t)step;
                y_ray += ay * (int32_t)step;
                z_ray += az * (int32_t)step;
                ray_x = x;
            }
            SkySample s0, s1;
            if (cached_x == x) {
                s0 = cached;
            } else {
                cube_face_uv_q16(x_ray, y_ray, z_ray, &s0);
            }
            int32_t ex = x_ray + ax8, ey = y_ray + ay8, ez = z_ray + az8;
            cube_face_uv_q16(ex, ey, ez, &s1);
            cached_x = x + 8u;
            cached = s1;
            if (s0.face == s1.face) {
                /* Truncated / 8 guarantees u and v remain strictly in [0, (SKY_SIZE<<16)-1]
                   for all 8 samples without per-pixel clamping or division calls. */
                uint32_t du = (uint32_t)((s1.u - s0.u) / 8);
                uint32_t dv = (uint32_t)((s1.v - s0.v) / 8);
                uint32_t u = (uint32_t)s0.u;
                uint32_t v = (uint32_t)s0.v;
                const uint8_t *face_base = pixels + s0.face * (SKY_SIZE * SKY_SIZE);
                if (all_sky) {
                    /* Pack 4 texels per 32-bit store to cut SH-2 write-through SDRAM traffic 4x. */
                    for (unsigned w = 0; w < 8u; w += 4u) {
                        uint8_t p0 = face_base[(v >> 16) * SKY_SIZE + (u >> 16)]; u += du; v += dv;
                        uint8_t p1 = face_base[(v >> 16) * SKY_SIZE + (u >> 16)]; u += du; v += dv;
                        uint8_t p2 = face_base[(v >> 16) * SKY_SIZE + (u >> 16)]; u += du; v += dv;
                        uint8_t p3 = face_base[(v >> 16) * SKY_SIZE + (u >> 16)]; u += du; v += dv;
                        uint32_t word4 = SKY_PACK4(p0, p1, p2, p3);
                        __builtin_memcpy(__builtin_assume_aligned(cp + w, 4), &word4, 4);
                    }
                } else {
                    for (unsigned k = 0; k < 8u; ++k) {
                        if (cp[k] == SKY_CLEAR && (int16_t)dp[k] == -1)
                            cp[k] = face_base[(v >> 16) * SKY_SIZE + (u >> 16)];
                        u += du;
                        v += dv;
                    }
                }
            } else {
                /* Seam crossing: fall back to exact per-pixel projection. */
                sky_fill_exact(pixels, cp, dp, 8u, x_ray, y_ray, z_ray, across);
            }
            x_ray = ex;
            y_ray = ey;
            z_ray = ez;
            ray_x = x + 8u;
            x += 8u;
        }
        if (x < x_end) {
            unsigned step = x - ray_x;
            if (step) {
                x_ray += ax * (int32_t)step;
                y_ray += ay * (int32_t)step;
                z_ray += az * (int32_t)step;
            }
            sky_fill_exact(pixels, crow + x, drow + x, x_end - x, x_ray, y_ray, z_ray, across);
        }
        left[0] += down[0];
        left[1] += down[1];
        left[2] += down[2];
        if (hooks && hooks->progress && !(y & 7u)) hooks->progress(hooks->context);
    }
}

SKY_HOT void game_sky_draw_band(const GameSky *sky, const ViewCamera *camera,
                                unsigned width, unsigned height, unsigned y_start, unsigned y_end,
                                int32_t tan_x, uint8_t *color, const uint16_t *depth,
                                const RasterHooks *hooks)
{
    game_sky_draw_rect(sky, camera, width, height, 0u, width, y_start, y_end, tan_x, color, depth, hooks);
}

void game_sky_draw(const GameSky *sky, const ViewCamera *camera, unsigned width, unsigned height,
                   int32_t tan_x, uint8_t *color, const uint16_t *depth, const RasterHooks *hooks)
{
    game_sky_draw_band(sky, camera, width, height, 0, height, tan_x, color, depth, hooks);
}
