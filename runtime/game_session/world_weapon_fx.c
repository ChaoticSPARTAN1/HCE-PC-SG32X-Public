#include "world_weapon_fx.h"

const uint8_t game_fx_coverage[16] = {0,8,2,10,12,4,14,6,3,11,1,9,15,7,13,5};

static unsigned projected_extent(const ViewPrepared *view, uint32_t extent_q16, int32_t view_z)
{
    if (view_z <= 0 || !extent_q16) return 0;
    uint64_t scaled = ((uint64_t)view->focal_x_q16 * extent_q16) >> 20;
    uint32_t numerator = scaled > UINT32_MAX ? UINT32_MAX : (uint32_t)scaled;
    return numerator / (uint32_t)view_z;
}

static int32_t div_s64_pos32_shift20(int64_t product, uint32_t denominator)
{
    bool negative = product < 0;
    uint64_t magnitude = (negative ? (uint64_t)(-product) : (uint64_t)product) >> 20;
    uint32_t quotient = magnitude > UINT32_MAX ? UINT32_MAX : (uint32_t)magnitude / denominator;
    if (quotient > (uint32_t)INT32_MAX) quotient = (uint32_t)INT32_MAX;
    return negative ? -(int32_t)quotient : (int32_t)quotient;
}

static uint64_t q48_ceil_div(unsigned numerator, uint32_t denominator)
{
    uint32_t hi = ((uint32_t)numerator << 16) / denominator;
    uint32_t rem = ((uint32_t)numerator << 16) % denominator;
    uint32_t lo = 0;
    for (unsigned bit = 0; bit < 32; ++bit) {
        lo <<= 1;
        bool carry = (rem & UINT32_C(0x80000000)) != 0;
        rem <<= 1;
        if (carry || rem >= denominator) {
            rem -= denominator;
            lo |= 1u;
        }
    }
    uint64_t step = ((uint64_t)hi << 32) | lo;
    return rem ? step + 1u : step;
}

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
#define FX_NOINLINE __attribute__((noinline))
#else
#define FX_NOINLINE
#endif

static FX_NOINLINE bool project_point(const ViewPrepared *view, const int32_t position[3],
                                      int *cx, int *cy, uint16_t *z_out, int32_t *view_z_out)
{
    ViewVertex origin = {position[0], position[1], position[2], {0}}, center;
    if (view_transform(view, &origin, &center) != VIEW_OK ||
        center.z < view->frustum.near_z || center.z > view->frustum.far_z) return false;
    ViewProjectedVertex projected;
    if (view_project_vertex(view, &center, center.z, &projected) == VIEW_OK) {
        *cx = projected.raster.x / 16 - view->viewport.x;
        *cy = projected.raster.y / 16 - view->viewport.y;
    } else {
        int sx = div_s64_pos32_shift20((int64_t)center.x * view->focal_x_q16, (uint32_t)center.z)
                 + (int)(view->viewport.width / 2);
        int sy = (int)(view->viewport.height / 2)
                 - div_s64_pos32_shift20((int64_t)center.y * view->focal_y_q16, (uint32_t)center.z);
        if (sx < -32 || sx > (int)view->viewport.width + 32 ||
            sy < -32 || sy > (int)view->viewport.height + 32) return false;
        *cx = sx;
        *cy = sy;
        center.x = center.y = 0;
        if (view_project_vertex(view, &center, center.z, &projected) != VIEW_OK) return false;
    }
    *z_out = projected.raster.depth;
    if (view_z_out) *view_z_out = center.z;
    return true;
}

static bool plot_pixel(unsigned width, unsigned height, int x, int y, uint16_t z, uint8_t value,
                       uint8_t *color, const uint16_t *depth)
{
    if ((unsigned)x >= width || (unsigned)y >= height) return false;
    unsigned pos = (unsigned)y * width + (unsigned)x;
    if (z > depth[pos]) return false;
    bool changed = color[pos] != value;
    color[pos] = value;
    return changed;
}

static FX_NOINLINE bool draw_disc(int cx, int cy, int radius, uint16_t z, uint8_t inner_color, uint8_t outer_color,
                      unsigned alpha_level, unsigned width, unsigned height,
                      uint8_t *color, const uint16_t *depth)
{
    int x0 = cx - radius, y0 = cy - radius, x1 = cx + radius, y1 = cy + radius;
    if (x0 < 0) x0 = 0;
    if (y0 < 0) y0 = 0;
    if (x1 >= (int)width) x1 = (int)width - 1;
    if (y1 >= (int)height) y1 = (int)height - 1;
    if (x0 > x1 || y0 > y1) return false;
    int r2 = radius * radius;
    int core = radius > 1 ? radius >> 1 : 0;
    int core2 = core * core;
    int soft2 = (r2 * 3) >> 2;
    bool written = false;
    for (int y = y0; y <= y1; ++y) {
        int dy = y - cy;
        int dy2 = dy * dy;
        const uint8_t *cov = game_fx_coverage + (y & 3) * 4;
        unsigned pos = (unsigned)y * width + (unsigned)x0;
        for (int x = x0; x <= x1; ++x, ++pos) {
            int dx = x - cx;
            int d2 = dx * dx + dy2;
            if (d2 > r2 || z > depth[pos]) continue;
            unsigned level = d2 <= core2 ? alpha_level :
                             d2 <= soft2 ? (alpha_level * 3u) >> 2 : alpha_level >> 1;
            if (level < 15u && level <= cov[x & 3]) continue;
            uint8_t value = d2 <= core2 ? inner_color : outer_color;
            if (color[pos] != value) {
                color[pos] = value;
                written = true;
            }
        }
    }
    return written;
}

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
__attribute__((optimize("Os")))
#endif
bool world_weapon_fx_draw(const uint8_t *pixels, uint32_t extent_q16, const int32_t position[3],
                          const ViewPrepared *view, uint8_t *color, const uint16_t *depth,
                          const uint8_t *remap, const uint8_t *blend, const RasterHooks *hooks)
{
    if (!pixels || !extent_q16 || extent_q16 > 16u * 65536 || !position || !view || !color || !depth ||
        (!remap && !blend)) return false;

    ViewVertex origin = {position[0], position[1], position[2], {0}}, center;
    if (view_transform(view, &origin, &center) != VIEW_OK || center.z < view->frustum.near_z ||
        center.z > view->frustum.far_z) return false;

    unsigned width = view->viewport.width, height = view->viewport.height;
    /* The prepared focal length projects to 16.4 coordinates. */
    unsigned size = projected_extent(view, extent_q16, center.z);
    if (!size) return false;

    ViewProjectedVertex projected;
    int cx, cy;
    if (view_project_vertex(view, &center, center.z, &projected) == VIEW_OK) {
        cx = projected.raster.x / 16 - view->viewport.x;
        cy = projected.raster.y / 16 - view->viewport.y;
    } else {
        /* A billboard can overlap the viewport with its center outside. */
        int sx = div_s64_pos32_shift20((int64_t)center.x * view->focal_x_q16, (uint32_t)center.z)
                 + (int)(width / 2);
        int sy = (int)(height / 2)
                 - div_s64_pos32_shift20((int64_t)center.y * view->focal_y_q16, (uint32_t)center.z);
        if (sx < -(int)size || sx > (int)(width + size) || sy < -(int)size || sy > (int)(height + size)) return false;
        cx = sx;
        cy = sy;
        center.x = center.y = 0;
        if (view_project_vertex(view, &center, center.z, &projected) != VIEW_OK) return false;
    }

    int left = cx - (int)(size / 2), top = cy - (int)(size / 2);
    int x0 = left < 0 ? 0 : left, y0 = top < 0 ? 0 : top;
    int x1 = left + (int)size, y1 = top + (int)size;
    if (x1 > (int)width) x1 = (int)width;
    if (y1 > (int)height) y1 = (int)height;
    if (x0 >= x1 || y0 >= y1) return false;

    /* In the supported range size is below 2^24. A Q48 reciprocal
       rounded up has less than 1/size error across the whole rectangle, so
       it yields exact texel indices. Embed the old Q16 step for legacy sizes. */
    uint64_t step = size > 2 * width
        ? q48_ceil_div(WORLD_WEAPON_FX_SIDE, size)
        : (uint64_t)((WORLD_WEAPON_FX_SIDE << 16) / size) << 32;
    uint64_t u_start = (unsigned)(x0 - left) * step;
    uint64_t v = (unsigned)(y0 - top) * step;
    uint16_t z = projected.raster.depth;
    bool written = false;
    for (int y = y0; y < y1; ++y, v += step) {
        const uint8_t *row = pixels + (unsigned)(v >> 48) * WORLD_WEAPON_FX_SIDE;
        const uint8_t *coverage = game_fx_coverage + (y & 3) * 4;
        uint64_t u = u_start;
        unsigned dest = (unsigned)y * width + (unsigned)x0;
        for (int x = x0; x < x1; ++x, ++dest, u += step) {
            if (z > depth[dest]) continue;
            uint8_t pixel = row[(unsigned)(u >> 48)];
            unsigned alpha = pixel & 15u, index = pixel >> 4;
            if (alpha == 15 || alpha > coverage[x & 3]) {
                uint8_t previous = color[dest];
                uint8_t value = blend ? blend[index * 256u + previous] : remap[index];
                if (previous != value) {
                    color[dest] = value;
                    written = true;
                }
            }
        }
        if (hooks && hooks->progress) hooks->progress(hooks->context);
    }
    return written;
}

bool world_weapon_fx_draw_orb(const int32_t position[3], uint32_t radius_q16,
                              uint8_t core_color, uint8_t halo_color,
                              const int32_t tail_position[3], uint8_t tail_color,
                              const ViewPrepared *view, uint8_t *color, const uint16_t *depth)
{
    if (!position || !radius_q16 || radius_q16 > 8u * 65536 || !view || !color || !depth) return false;
    int cx, cy;
    uint16_t z;
    int32_t view_z;
    if (!project_point(view, position, &cx, &cy, &z, &view_z)) return false;

    unsigned width = view->viewport.width, height = view->viewport.height;
    int max_r = width > 80u ? 8 : 5;
    int radius = (int)projected_extent(view, radius_q16, view_z);
    if (radius < 1) radius = 1;
    if (radius > max_r) radius = max_r;

    bool written = false;
    if (tail_position) {
        int tx, ty;
        uint16_t tz;
        if (project_point(view, tail_position, &tx, &ty, &tz, NULL)) {
            int dx = tx - cx, dy = ty - cy;
            int max_span = width > 80u ? 14 : 9;
            if (dx > max_span) dx = max_span;
            else if (dx < -max_span) dx = -max_span;
            if (dy > max_span) dy = max_span;
            else if (dy < -max_span) dy = -max_span;
            int dz = (int)tz - (int)z;
            for (int step = 1; step <= 4; ++step) {
                int px = cx + ((dx * step) >> 2);
                int py = cy + ((dy * step) >> 2);
                uint16_t pz = (uint16_t)((int)z + ((dz * step) >> 2));
                int puff = radius > 2 ? (radius * (5 - step)) >> 2 : 1;
                unsigned level = (unsigned)(14 - step * 2);
                written |= draw_disc(px, py, puff, pz, tail_color, tail_color, level,
                                     width, height, color, depth);
            }
        }
    }
    written |= draw_disc(cx, cy, radius, z, core_color, halo_color, 15u, width, height, color, depth);
    return written;
}

bool world_weapon_fx_draw_rocket(const int32_t position[3], const int32_t tail_position[3],
                                 uint32_t radius_q16, uint8_t core_color,
                                 uint8_t exhaust_color, uint8_t smoke_color,
                                 const ViewPrepared *view, uint8_t *color, const uint16_t *depth)
{
    if (!position || !radius_q16 || radius_q16 > 8u * 65536 || !view || !color || !depth) return false;
    int cx, cy;
    uint16_t z;
    int32_t view_z;
    if (!project_point(view, position, &cx, &cy, &z, &view_z)) return false;

    unsigned width = view->viewport.width, height = view->viewport.height;
    int max_r = width > 80u ? 7 : 4;
    int radius = (int)projected_extent(view, radius_q16, view_z);
    if (radius < 1) radius = 1;
    if (radius > max_r) radius = max_r;

    bool written = false;
    if (tail_position) {
        int tx, ty;
        uint16_t tz;
        if (project_point(view, tail_position, &tx, &ty, &tz, NULL)) {
            int dx = tx - cx, dy = ty - cy;
            if (dx > 28) dx = 28;
            else if (dx < -28) dx = -28;
            if (dy > 28) dy = 28;
            else if (dy < -28) dy = -28;
            int dz = (int)tz - (int)z;
            /* Draw expanding dark smoke puffs from back to front behind the exhaust core. */
            for (int step = 4; step >= 1; --step) {
                int px = cx + ((dx * step) >> 2);
                int py = cy + ((dy * step) >> 2);
                uint16_t pz = (uint16_t)((int)z + ((dz * step) >> 2));
                int puff = (radius >> 1) + step;
                if (puff > 8) puff = 8;
                unsigned level = (unsigned)(14 - step * 2);
                written |= draw_disc(px, py, puff, pz, smoke_color, smoke_color, level,
                                     width, height, color, depth);
            }
        }
    }
    /* Crisp bright rocket exhaust core at the nozzle. */
    written |= draw_disc(cx, cy, radius, z, core_color, exhaust_color, 15u, width, height, color, depth);
    return written;
}

bool world_weapon_fx_draw_blood_droplets(const int32_t position[3], uint32_t age, uint32_t seed,
                                         uint8_t bright_crimson, uint8_t dark_crimson,
                                         const ViewPrepared *view, uint8_t *color, const uint16_t *depth)
{
    enum { BLOOD_TICKS = 8 };
    if (!position || age >= BLOOD_TICKS || !view || !color || !depth) return false;
    int cx, cy;
    uint16_t z;
    if (!project_point(view, position, &cx, &cy, &z, NULL)) return false;

    unsigned width = view->viewport.width, height = view->viewport.height;
    uint32_t state = seed ^ UINT32_C(0x9e3779b9);
    state ^= state >> 16;
    state *= UINT32_C(0x7feb352d);
    unsigned droplets = 5u + (state & 3u);
    int fall = (int)((age * age) >> 1);
    bool written = false;

    for (unsigned i = 0; i < droplets; ++i) {
        state = state * UINT32_C(1664525) + UINT32_C(1013904223);
        int vx = (int)((state >> 24) & 7u) - 3;
        int vy = (int)((state >> 20) & 7u) - 4;
        if (!vx && !vy) vx = (i & 1u) ? 2 : -2;
        int px = cx + ((vx * (int)(age + 1u)) >> 1);
        int py = cy + ((vy * (int)(age + 1u)) >> 1) + fall;
        /* Crisp 2-5 px droplet: 1-2 px bright core plus 1-2 px dark crimson rim/drip. */
        written |= plot_pixel(width, height, px, py, z, bright_crimson, color, depth);
        written |= plot_pixel(width, height, px + 1, py, z, dark_crimson, color, depth);
        if (age < 5u) {
            written |= plot_pixel(width, height, px, py + 1, z, dark_crimson, color, depth);
            if ((state & 1u) && age < 3u)
                written |= plot_pixel(width, height, px + 1, py + 1, z, bright_crimson, color, depth);
        }
    }
    return written;
}

bool world_weapon_fx_draw_scorch(const int32_t position[3], uint32_t radius_q16, uint32_t age,
                                 uint32_t duration, uint8_t dark_color, uint8_t ember_color,
                                 const ViewPrepared *view, uint8_t *color, const uint16_t *depth)
{
    if (!position || !radius_q16 || radius_q16 > 16u * 65536 || !duration || age >= duration ||
        !view || !color || !depth) return false;
    int cx, cy;
    uint16_t z;
    int32_t view_z;
    if (!project_point(view, position, &cx, &cy, &z, &view_z)) return false;

    unsigned width = view->viewport.width, height = view->viewport.height;
    int radius = (int)projected_extent(view, radius_q16, view_z);
    if (radius < 2) radius = 2;
    if (radius > 6) radius = 6;

    unsigned remaining = duration - age;
    unsigned opacity = (remaining * 12u) / duration;
    if (!opacity) opacity = 1u;
    if (opacity > 12u) opacity = 12u;

    bool written = draw_disc(cx, cy, radius, z, dark_color, dark_color, opacity,
                             width, height, color, depth);
    if (age < 10u) {
        int ember_r = radius > 3 ? radius >> 1 : 1;
        written |= draw_disc(cx, cy, ember_r, z, ember_color, ember_color, (unsigned)(15u - age),
                             width, height, color, depth);
    }
    if (age < 7u) {
        int spread = (int)(age + 1u);
        written |= plot_pixel(width, height, cx - spread, cy - (spread >> 1), z, ember_color, color, depth);
        written |= plot_pixel(width, height, cx + spread, cy - (spread >> 1), z, ember_color, color, depth);
        written |= plot_pixel(width, height, cx - (spread >> 1), cy + spread, z, ember_color, color, depth);
        written |= plot_pixel(width, height, cx + (spread >> 1), cy - spread, z, ember_color, color, depth);
    }
    return written;
}

bool world_weapon_fx_draw_impact_sparks(const int32_t position[3], uint32_t age, uint32_t seed,
                                        uint8_t bright_color, uint8_t rim_color, uint8_t mark_color,
                                        const ViewPrepared *view, uint8_t *color, const uint16_t *depth)
{
    enum { MARK_TICKS = 45, SPARK_TICKS = 6 };
    if (!position || age >= MARK_TICKS || !view || !color || !depth) return false;
    int cx, cy;
    uint16_t z;
    if (!project_point(view, position, &cx, &cy, &z, NULL)) return false;

    unsigned width = view->viewport.width, height = view->viewport.height;
    bool written = false;

    /* Crisp tiny 1-2 px bullet/plasma surface impact mark (never a giant dome). */
    written |= plot_pixel(width, height, cx, cy, z, age < 3u ? bright_color : mark_color, color, depth);
    if (age < 24u)
        written |= plot_pixel(width, height, cx + 1, cy, z, age < 2u ? rim_color : mark_color, color, depth);

    /* Bright weapon-colored spark burst during the first 6 ticks. */
    if (age < SPARK_TICKS) {
        uint32_t state = seed ^ UINT32_C(0x85ebca6b);
        state ^= state >> 15;
        state *= UINT32_C(0x2c1b3c6d);
        unsigned sparks = 5u + (state & 3u);
        int fall = (int)((age * age) >> 2);
        for (unsigned i = 0; i < sparks; ++i) {
            state = state * UINT32_C(1664525) + UINT32_C(1013904223);
            int vx = (int)((state >> 24) & 7u) - 3;
            int vy = (int)((state >> 20) & 7u) - 4;
            if (!vx && !vy) vx = (i & 1u) ? 2 : -2;
            int px = cx + ((vx * (int)(age + 1u)) >> 1);
            int py = cy + ((vy * (int)(age + 1u)) >> 1) + fall;
            uint8_t col = (age < 3u && (i & 1u) == 0) ? bright_color : rim_color;
            written |= plot_pixel(width, height, px, py, z, col, color, depth);
        }
    }
    return written;
}

bool world_weapon_fx_draw_needle(const int32_t position[3], const int32_t tail_position[3],
                                 uint8_t core_color, uint8_t needle_color,
                                 const ViewPrepared *view, uint8_t *color, const uint16_t *depth)
{
    if (!position || !view || !color || !depth) return false;
    int cx, cy;
    uint16_t z;
    int32_t view_z;
    if (!project_point(view, position, &cx, &cy, &z, &view_z)) return false;

    unsigned width = view->viewport.width, height = view->viewport.height;
    int max_tail = width > 80u ? 5 : 3;
    int r = (int)projected_extent(view, 2867u, view_z);
    if (r > (width > 80u ? 3 : 2)) r = width > 80u ? 3 : 2;
    bool written = plot_pixel(width, height, cx, cy, z, core_color, color, depth);
    if (r >= 2) {
        /* Crisp 1-px vivid pink crystal halo around the white-pink core when close. */
        written |= plot_pixel(width, height, cx - 1, cy, z, needle_color, color, depth);
        written |= plot_pixel(width, height, cx + 1, cy, z, needle_color, color, depth);
        written |= plot_pixel(width, height, cx, cy - 1, z, needle_color, color, depth);
        written |= plot_pixel(width, height, cx, cy + 1, z, needle_color, color, depth);
    }

    int dx = 0, dy = 0, dz = 0, steps = 0;
    if (tail_position) {
        int tx, ty;
        uint16_t tz;
        if (project_point(view, tail_position, &tx, &ty, &tz, NULL)) {
            dx = tx - cx;
            dy = ty - cy;
            dz = (int)tz - (int)z;
            int ax = dx < 0 ? -dx : dx;
            int ay = dy < 0 ? -dy : dy;
            steps = ax > ay ? ax : ay;
            if (steps > max_tail) {
                dx = (dx * max_tail) / steps;
                dy = (dy * max_tail) / steps;
                dz = (dz * max_tail) / steps;
                steps = max_tail;
            }
        }
    }

    if (steps > 0) {
        for (int s = 1; s <= steps; ++s) {
            int px = cx + (dx * s) / steps;
            int py = cy + (dy * s) / steps;
            uint16_t pz = (uint16_t)((int)z + (dz * s) / steps);
            uint8_t col = (s == 1 && steps >= 3 && r >= 2) ? core_color : needle_color;
            written |= plot_pixel(width, height, px, py, pz, col, color, depth);
        }
    } else if (r < 2) {
        /* Head-on or tick-0 distant needle: tiny crisp 2-px pink crystal glint. */
        written |= plot_pixel(width, height, cx + 1, cy, z, needle_color, color, depth);
    }
    return written;
}

bool world_weapon_fx_draw_supercombine(const int32_t position[3], uint32_t age, uint32_t duration,
                                       uint8_t flash_color, uint8_t pink_color,
                                       const ViewPrepared *view, uint8_t *color, const uint16_t *depth)
{
    if (!position || !duration || age >= duration || !view || !color || !depth) return false;
    int cx, cy;
    uint16_t z;
    int32_t view_z;
    if (!project_point(view, position, &cx, &cy, &z, &view_z)) return false;

    unsigned width = view->viewport.width, height = view->viewport.height;
    int max_base = width > 80u ? 20 : 14;
    int base_r = (int)projected_extent(view, 114688u, view_z);
    if (base_r < 4) base_r = 4;
    if (base_r > max_base) base_r = max_base;

    unsigned remaining = duration - age;
    unsigned alpha = (remaining * 15u) / duration;
    if (!alpha) alpha = 1u;
    if (alpha > 15u) alpha = 15u;

    bool written = false;

    /* Layer 1: Blinding pink-white flash core in the opening burst. */
    if (age * 2u < duration) {
        int core_r = base_r > 2 ? (base_r * (int)(duration - age * 2u)) / (int)duration : 2;
        if (core_r < 2) core_r = 2;
        written |= draw_disc(cx, cy, core_r, z, flash_color, pink_color, 15u,
                             width, height, color, depth);
    }

    /* Layer 2: Expanding neon-pink crystal shockwave ring (up to 16-20 internal px). */
    int ring_r = 3 + (int)(((age + 1u) * (unsigned)(base_r + 4)) / duration);
    int max_ring = width > 80u ? 24 : 18;
    if (ring_r > max_ring) ring_r = max_ring;
    int thick = width > 80u ? 3 : 2;
    int inner_r = ring_r > thick ? ring_r - thick : 0;
    int outer2 = ring_r * ring_r;
    int inner2 = inner_r * inner_r;
    int mid2 = (outer2 + inner2) >> 1;

    int x0 = cx - ring_r < 0 ? 0 : cx - ring_r;
    int y0 = cy - ring_r < 0 ? 0 : cy - ring_r;
    int x1 = cx + ring_r >= (int)width ? (int)width - 1 : cx + ring_r;
    int y1 = cy + ring_r >= (int)height ? (int)height - 1 : cy + ring_r;
    for (int y = y0; y <= y1; ++y) {
        int dy = y - cy;
        int dy2 = dy * dy;
        const uint8_t *cov = game_fx_coverage + (y & 3) * 4;
        unsigned pos = (unsigned)y * width + (unsigned)x0;
        for (int x = x0; x <= x1; ++x, ++pos) {
            int dx = x - cx;
            int d2 = dx * dx + dy2;
            if (d2 > outer2 || d2 < inner2 || z > depth[pos]) continue;
            if (alpha < 15u && alpha <= cov[x & 3]) continue;
            uint8_t col = (age * 3u < duration * 2u && d2 <= mid2) ? flash_color : pink_color;
            if (color[pos] != col) {
                color[pos] = col;
                written = true;
            }
        }
    }

    /* Layer 3: 12 radiating neon-pink crystal shards bursting outward. */
    static const int8_t shard_dx[12] = {4, 3, 2, 0, -2, -3, -4, -3, -2, 0, 2, 3};
    static const int8_t shard_dy[12] = {0, 2, 3, 4, 3, 2, 0, -2, -3, -4, -3, -2};
    int shard_dist = (ring_r * 5) >> 2;
    for (unsigned i = 0; i < 12u; ++i) {
        int sx = cx + ((shard_dx[i] * shard_dist) >> 2);
        int sy = cy + ((shard_dy[i] * shard_dist) >> 2);
        int tx = cx + ((shard_dx[i] * (shard_dist + 2)) >> 2);
        int ty = cy + ((shard_dy[i] * (shard_dist + 2)) >> 2);
        written |= plot_pixel(width, height, sx, sy, z, pink_color, color, depth);
        written |= plot_pixel(width, height, tx, ty, z, (age * 2u < duration) ? flash_color : pink_color,
                              color, depth);
    }
    return written;
}

static inline uint8_t sample_shn1(const uint8_t *noise_16x16, int x, int y)
{
    if (noise_16x16) return noise_16x16[((y & 15) << 4) | (x & 15)] & 15u;
    return (uint8_t)(((x * 7 + y * 13 + ((x ^ y) * 5)) >> 2) & 15u);
}

static inline void plot_1p_pixel(volatile uint8_t *color, unsigned stride,
                                 unsigned width, unsigned height, int x, int y, uint8_t val)
{
    if (val && (unsigned)x < width && (unsigned)y < height)
        color[(unsigned)y * stride + (unsigned)x] = val;
}

void world_weapon_fx_draw_1p_charge_orb(volatile uint8_t *color, unsigned stride,
                                        unsigned width, unsigned height,
                                        int origin_x, int origin_y,
                                        unsigned weapon_width, unsigned weapon_height,
                                        unsigned charge_pct, unsigned tick,
                                        uint8_t core_color, uint8_t plasma_color,
                                        const uint8_t *noise_16x16)
{
    if (!color || !width || !height || !weapon_width || !weapon_height || !charge_pct ||
        width > stride) return;
    if (charge_pct > 100u) charge_pct = 100u;
    if (!core_color) core_color = plasma_color;

    /* Scale shift: 0 at 80x56, 1 at 160x112 / split-screen, 2 at 320x224. */
    unsigned s_shift = weapon_width >= 240u ? 2u : (weapon_width >= 120u ? 1u : 0u);
    int s = 1 << s_shift;

    /* Exact source-derived Plasma Pistol front claw center (secondary trigger: 65%, 73%). */
    int cx = origin_x + (int)((weapon_width * 83u) >> 7);
    int cy = origin_y + (int)((weapon_height * 93u) >> 7);
    if (charge_pct >= 75u) {
        /* Subtle high-charge energy tremor between claws. */
        cx += ((tick & 1u) ? 1 : -1) * (s > 1 ? s >> 1 : 1);
        cy += ((tick & 2u) ? 1 : -1) * (s > 2 ? 1 : 0);
    }

    /* Charge grows smoothly from 1..100% with energetic pulse at higher charge. */
    int r_unit = 2 + (int)((charge_pct * 5u) >> 7); /* 2..5 in 80x56 space */
    int r = r_unit * s + ((charge_pct >= 40u && (tick & 1u)) ? (s > 1 ? s >> 1 : 1) : 0);
    int x0 = cx - r < 0 ? 0 : cx - r;
    int y0 = cy - r < 0 ? 0 : cy - r;
    int x1 = cx + r >= (int)width ? (int)width - 1 : cx + r;
    int y1 = cy + r >= (int)height ? (int)height - 1 : cy + r;

    int r2 = r * r;
    int core_r = (r * (charge_pct >= 75u ? 4 : 3)) >> 3;
    if (core_r < 1) core_r = 1;
    int core2 = core_r * core_r;
    int mid2 = (r2 * 5) >> 3;
    unsigned n_shift = s_shift > 1u ? 1u : 0u;
    int swirl_x = (int)(tick * 2u);
    int swirl_y = (int)(tick * 3u);

    /* Layer 1 & 2: Hot pulsing white inner core + SHN1-modulated swirling green corona. */
    for (int y = y0; y <= y1; ++y) {
        int dy = y - cy;
        int dy2 = dy * dy;
        volatile uint8_t *row = color + (unsigned)y * stride;
        int ny = (y >> n_shift) - swirl_y;
        for (int x = x0; x <= x1; ++x) {
            int dx = x - cx;
            int d2 = dx * dx + dy2;
            if (d2 > r2) continue;
            int nx = (x >> n_shift) + ((dy >= 0) ? swirl_x : -swirl_x);
            uint8_t n = sample_shn1(noise_16x16, nx, ny);
            uint8_t val = 0;
            if (d2 <= core2) {
                val = (d2 > (core2 >> 1) && n <= 1u) ? plasma_color : core_color;
            } else if (d2 <= mid2) {
                if (n >= 12u) val = core_color;
                else if (n >= 4u) val = plasma_color;
            } else {
                if (n >= 9u) val = plasma_color;
            }
            if (val) row[x] = val;
        }
    }

    /* Layer 3: 4-6 flickering crackling green/white plasma tendrils jittering outward. */
    static const int8_t arc_dx[8] = {4, 3, 0, -3, -4, -3, 0, 3};
    static const int8_t arc_dy[8] = {0, 3, 4, 3, 0, -3, -4, -3};
    unsigned tendrils = 4u + (charge_pct >= 50u ? 1u : 0u) + (charge_pct >= 85u ? 1u : 0u);
    int steps = 3 + (int)((charge_pct * 5u) >> 7); /* 3..6 segments per tendril */
    int step_len = s + (s >> 1);
    if (step_len < 1) step_len = 1;

    for (unsigned t = 0; t < tendrils; ++t) {
        unsigned dir = (t * 2u + tick + ((tick >> 1) & 1u)) & 7u;
        int px = cx + ((arc_dx[dir] * core_r) >> 2);
        int py = cy + ((arc_dy[dir] * core_r) >> 2);
        for (int k = 0; k < steps; ++k) {
            uint8_t jn = sample_shn1(noise_16x16, (int)(t * 5u + tick * 3u + (unsigned)k), (int)(tick + t));
            int jitter = (int)(jn & 3u) - 1; /* -1..+2 crackling bend */
            int nx_pos = px + ((arc_dx[dir] * step_len) >> 2) + (((-arc_dy[dir]) * jitter * s) >> 3);
            int ny_pos = py + ((arc_dy[dir] * step_len) >> 2) + ((arc_dx[dir] * jitter * s) >> 3);
            uint8_t col = (k == 0 || (jn >= 11u && k < steps - 1)) ? core_color : plasma_color;
            int mx = (px + nx_pos) >> 1;
            int my = (py + ny_pos) >> 1;
            plot_1p_pixel(color, stride, width, height, mx, my, col);
            plot_1p_pixel(color, stride, width, height, nx_pos, ny_pos, col);
            if (s >= 4 && k < steps - 1)
                plot_1p_pixel(color, stride, width, height, nx_pos + 1, ny_pos, plasma_color);
            px = nx_pos;
            py = ny_pos;
        }
    }
}

static FX_NOINLINE void draw_1p_vapor_plume(volatile uint8_t *color, unsigned stride,
                                unsigned width, unsigned height,
                                int vx, int vy, unsigned s_shift, unsigned tick, unsigned seed,
                                bool light_wisp, uint8_t hot_color, uint8_t vapor_color,
                                uint8_t dim_color, const uint8_t *noise_16x16)
{
    static const int8_t sway[16] = {0, 1, 2, 2, 2, 1, 0, -1, -2, -2, -2, -1, 0, 1, 1, 0};
    int s = 1 << s_shift;
    int plume_h = (light_wisp ? 8 : 16) * s;
    unsigned n_shift = s_shift > 1u ? 1u : 0u;
    uint8_t cool_col = dim_color ? dim_color : vapor_color;

    for (int row = 0; row < plume_h; ++row) {
        int y = vy - row;
        if (y < 0) break;
        if (y >= (int)height) continue;
        unsigned t_q4 = light_wisp ? (((unsigned)row << 1) >> s_shift) : ((unsigned)row >> s_shift);
        unsigned phase = (t_q4 + tick + seed) & 15u;
        int drift = (sway[phase] * s * (int)(t_q4 + 4u)) >> 4;
        int center_x = vx + drift;
        int half_w = (light_wisp ? (s > 1 ? s >> 1 : 1) : s) + (int)((t_q4 * (unsigned)s) >> 2);

        int x0 = center_x - half_w;
        int x1 = center_x + half_w;
        if (x0 < 0) x0 = 0;
        if (x1 >= (int)width) x1 = (int)width - 1;
        if (x0 > x1) continue;

        /* Vertical threshold rises from vent mouth to wispy dissipated top. */
        unsigned base_thresh = (light_wisp ? 7u : 4u) + ((t_q4 * 8u) >> 4);
        int ny = ((y + (int)(tick * 2u) + (int)seed) >> n_shift);
        volatile uint8_t *dst = color + (unsigned)y * stride;
        for (int x = x0; x <= x1; ++x) {
            int ax = x - center_x;
            if (ax < 0) ax = -ax;
            unsigned edge_pen = (ax * 4 > half_w * 3) ? 5u : (ax * 2 > half_w ? 2u : 0u);
            unsigned thresh = base_thresh + edge_pen;
            if (thresh > 14u) continue;
            int nx = ((x - drift + (int)(seed * 3u)) >> n_shift);
            uint8_t n = sample_shn1(noise_16x16, nx, ny);
            if (n < thresh) continue;
            if ((t_q4 >= 7u || light_wisp) && n < thresh + 2u && ((x ^ y ^ (int)tick) & 1)) continue;
            /* Cool smoothly as vapor rises: hot white core at base -> cyan/green mid -> dim upper wisps. */
            uint8_t val;
            if (!light_wisp && t_q4 < 5u && ax <= s && n >= 9u && hot_color) val = hot_color;
            else if (t_q4 >= 10u || ax * 2 > half_w) val = cool_col;
            else val = vapor_color;
            if (val) dst[x] = val;
        }
    }
}

void world_weapon_fx_draw_1p_overheat_vent(volatile uint8_t *color, unsigned stride,
                                           unsigned width, unsigned height,
                                           int origin_x, int origin_y,
                                           unsigned weapon_width, unsigned weapon_height,
                                           unsigned weapon_id, unsigned tick,
                                           unsigned heat_pct, bool overheated,
                                           uint8_t hot_color, uint8_t vapor_color, uint8_t dim_color,
                                           const uint8_t *noise_16x16)
{
    if (!color || !width || !height || !weapon_width || !weapon_height || width > stride) return;
    if (weapon_id != 5u && weapon_id != 7u && weapon_id != 8u) return;
    if (!overheated && heat_pct < 70u) return;
    if (!vapor_color) vapor_color = hot_color;
    if (!vapor_color) return;

    unsigned s_shift = weapon_width >= 240u ? 2u : (weapon_width >= 120u ? 1u : 0u);
    int s = 1 << s_shift;

    if (weapon_id == 5u && overheated) {
        /* Plasma Rifle opened chassis vent cavity hot core (68%, 32%). */
        int hx = origin_x + (int)((weapon_width * 87u) >> 7);
        int hy = origin_y + (int)((weapon_height * 41u) >> 7);
        int hr = 2 * s, hr2 = hr * hr;
        unsigned n_shift = s_shift > 1u ? 1u : 0u;
        for (int dy = -hr; dy <= hr; ++dy) {
            int y = hy + dy;
            if ((unsigned)y >= height) continue;
            volatile uint8_t *dst = color + (unsigned)y * stride;
            for (int dx = -hr; dx <= hr; ++dx) {
                int d2 = dx * dx + dy * dy, x = hx + dx;
                if (d2 > hr2 || (unsigned)x >= width) continue;
                uint8_t n = sample_shn1(noise_16x16, (x >> n_shift) + (int)tick, (y >> n_shift) - (int)tick);
                if (d2 > (hr2 >> 1) && n < 7u) continue;
                uint8_t val = (d2 <= (hr2 >> 2) && hot_color) ? hot_color : vapor_color;
                if (val) dst[x] = val;
            }
        }
    }

    /* Compact source-coordinate vent table: {x_q7, y_q7, seed} for 2 vents per (weapon, overheated). */
    static const uint8_t vents[6][2][3] = {
        {{97, 105, 0}, {110, 101, 7}}, /* 0: PR idle pre-vent */
        {{97,  50, 0}, {115,  50, 7}}, /* 1: PR overheated dual vents */
        {{86,  85, 3}, {  0,   0, 0}}, /* 2: PP idle pre-vent */
        {{102, 65, 3}, {111,  77, 11}},/* 3: PP overheated dual vents */
        {{87,  86, 5}, {  0,   0, 0}}, /* 4: Fuel Rod idle pre-vent */
        {{81,  73, 5}, { 87,  83, 13}},/* 5: Fuel Rod overheated dual vents */
    };
    unsigned row = (weapon_id == 5u ? 0u : weapon_id == 7u ? 2u : 4u) + (overheated ? 1u : 0u);
    for (unsigned i = 0; i < 2u; ++i) {
        if (!vents[row][i][0]) continue;
        int vx = origin_x + (int)((weapon_width * vents[row][i][0]) >> 7);
        int vy = origin_y + (int)((weapon_height * vents[row][i][1]) >> 7);
        draw_1p_vapor_plume(color, stride, width, height, vx, vy, s_shift, tick, vents[row][i][2],
                            !overheated, hot_color, vapor_color, dim_color, noise_16x16);
    }
}

void world_weapon_fx_draw_1p_flame_jet(volatile uint8_t *color, unsigned stride,
                                       unsigned wh_packed, int origin_x, int origin_y,
                                       unsigned wwh_packed, unsigned anim, uint32_t colors_rgb)
{
    unsigned width = wh_packed >> 16, height = wh_packed & 0xffffu;
    unsigned ww = wwh_packed >> 16, wh = wwh_packed & 0xffffu;
    unsigned shot_age = anim & 3u, tick = anim >> 2;
    uint8_t core = (uint8_t)colors_rgb, mid = (uint8_t)(colors_rgb >> 8), edge = (uint8_t)(colors_rgb >> 16);
    if (!color || !width || !height || !ww || !wh || width > stride || !mid) return;
    int s = ww >= 240u ? 4 : (ww >= 120u ? 2 : 1);
    int nx0 = origin_x + (int)((ww * 76u) >> 7);
    int ny0 = origin_y + (int)((wh * 69u) >> 7);
    int dx_tot = origin_x + (int)(ww >> 1) - nx0;
    int dy_tot = origin_y + (int)(wh >> 1) - ny0;
    for (int step = 0; step < 4; ++step) {
        int j = ((int)((tick * 3u + (unsigned)step * 5u) & 3u) - 1) * s;
        int cx = nx0 + ((dx_tot * step) >> 2) + (j >> 1);
        int cy = ny0 + ((dy_tot * step) >> 2);
        int r = (step + 2) * s - ((int)shot_age * s >> 1);
        if (r < s) r = s;
        int r2 = r * r;
        for (int dy = -r; dy <= r; ++dy) {
            int y = cy + dy;
            if ((unsigned)y >= height) continue;
            volatile uint8_t *dst = color + (unsigned)y * stride;
            int dy2 = dy * dy;
            for (int dx = -r; dx <= r; ++dx) {
                int x = cx + dx;
                int d2 = dx * dx + dy2;
                if ((unsigned)x >= width || d2 > r2) continue;
                if (d2 * 3 > r2 * 2 && (((x ^ y ^ (int)tick) & 1) != 0)) continue;
                dst[x] = (d2 * 3 <= r2 && step < 2 && core) ? core
                         : (d2 * 2 > r2 && edge) ? edge : mid;
            }
        }
    }
}
