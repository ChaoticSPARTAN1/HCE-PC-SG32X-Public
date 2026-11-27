#include "grenade_fx.h"

enum { HEADER = 48, ROW_BYTES = 12, ADDITIVE = 0x80, BLEND_HEADER = 8, BLEND_BYTES = 16 * 256,
       SHIELD_NOISE_HEADER = 12, SHIELD_NOISE_CHUNK = SHIELD_NOISE_HEADER + FX_SHIELD_NOISE_BYTES };

static uint32_t word(const uint8_t *p)
{
    return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3];
}

static unsigned color_distance(unsigned a, unsigned b)
{
    int red = (int)(a & 31) - (int)(b & 31);
    int green = (int)((a >> 5) & 31) - (int)((b >> 5) & 31);
    int blue = (int)((a >> 10) & 31) - (int)((b >> 10) & 31);
    return (unsigned)(red * red + green * green + blue * blue);
}

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
__attribute__((optimize("Os")))
#endif
bool game_fx_remap(const uint8_t *source, const uint16_t *palette, unsigned colors, uint8_t remap[16])
{
    if (!palette || colors < 2 || colors > 253) return false;
    for (unsigned i = 0; i < 16; ++i) {
        unsigned word = source[2 * i] * 256u + source[2 * i + 1];
        unsigned best = 3072;
        if (word & 0x8000) return false;
        for (unsigned j = 1; j < colors; ++j) {
            unsigned distance = color_distance(word, palette[j]);
            if (distance < best) {
                best = distance;
                remap[i] = (uint8_t)j;
            }
        }
    }
    return true;
}

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
__attribute__((optimize("Os")))
#endif
static const uint8_t *open_blend(const uint8_t source[32], const uint8_t *binding,
                                 const uint16_t *palette, unsigned colors)
{
    if (word(binding) != UINT32_C(0x41444431)) return NULL;
    uint32_t hash = UINT32_C(2166136261);
    for (unsigned i = 0; i < 32; ++i)
        hash = (hash ^ source[i]) * UINT32_C(16777619);
    for (unsigned i = 0; i < colors; ++i) {
        unsigned color = palette[i];
        if (color & 0x8000u) return NULL;
        hash = (hash ^ (color >> 8)) * UINT32_C(16777619);
        hash = (hash ^ (color & 255u)) * UINT32_C(16777619);
    }
    if (word(binding + 4) != hash) return NULL;
    const uint8_t *table = binding + BLEND_HEADER;
    for (unsigned light = 0; light < 16; ++light) {
        bool black = !(source[2 * light] | source[2 * light + 1]);
        const uint8_t *row = table + light * 256u;
        for (unsigned background = 0; background < 256; ++background) {
            if (black || background >= colors) {
                if (row[background] != background) return NULL;
            } else if (row[background] >= colors) return NULL;
        }
    }
    return table;
}

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
__attribute__((optimize("Os")))
#endif
static bool open_layers(const uint8_t *data, uint32_t bytes, const uint16_t *palette, unsigned colors,
                        GrenadeFxLayer *layers, uint8_t remap[16], unsigned count, unsigned version,
                        const uint8_t **blend)
{
    bool mounted = version != 1, needs_blend = false;
    uint32_t expected = HEADER + ROW_BYTES * count;
    if (bytes < expected || word(data) != UINT32_C(0x47465830) + version ||
        word(data + 4) != bytes || word(data + 8) != count || word(data + 12) != WORLD_WEAPON_FX_SIDE ||
        !game_fx_remap(data + 16, palette, colors, remap)) return false;
    for (unsigned i = 0; i < count; ++i) {
        const uint8_t *row = data + HEADER + i * ROW_BYTES;
        unsigned frames = row[0], ticks = row[1], mode = row[2];
        uint32_t size = word(row + 4);
        if (mounted && !(word(row) | size | word(row + 8))) continue;
        bool additive = mode & ADDITIVE;
        mode &= ~ADDITIVE;
        if (!frames || frames > 4 || !ticks || row[3] || (mode && (!mounted || mode != 2)) ||
            !size || size > 16u * 65536 || word(row + 8) != expected ||
            frames * WORLD_WEAPON_FX_FRAME_BYTES > bytes - expected) return false;
        layers[i] = (GrenadeFxLayer){data + expected, size, (uint8_t)frames, (uint8_t)ticks,
                                     (uint8_t)mode, additive};
        needs_blend |= additive;
        expected += frames * WORLD_WEAPON_FX_FRAME_BYTES;
    }
    if (!needs_blend) return expected == bytes;
    if (bytes - expected != BLEND_HEADER + BLEND_BYTES) return false;
    *blend = open_blend(data + 16, data + expected, palette, colors);
    return *blend != NULL;
}

static bool open_tracers(const uint8_t *data, uint32_t bytes, const uint16_t *palette, unsigned colors, GrenadeFx *fx)
{
    enum { ROW = 28 };
    if (bytes != HEADER + ROW * MATCH_TRACER_KINDS || word(data) != UINT32_C(0x47465835) ||
        word(data + 4) != bytes || word(data + 8) != MATCH_TRACER_KINDS || word(data + 12) != 8 ||
        !game_fx_remap(data + 16, palette, colors, fx->tracer_remap)) return false;
    for (unsigned i = 0; i < MATCH_TRACER_KINDS; ++i) {
        const uint8_t *row = data + HEADER + i * ROW;
        MatchTracerRule *rule = &fx->tracer_rules[i];
        for (unsigned axis = 0; axis < 3; ++axis) {
            int32_t origin = (int32_t)word(row + axis * 4);
            if (origin < -65536 || origin > 65536) return false;
            rule->origin[axis] = origin;
        }
        uint32_t length = word(row + 12);
        if (!length || length > 256u * 65536 || !(row[16] | row[17]) || !row[18] || row[18] > 32 || row[19])
            return false;
        rule->length_q16 = (int32_t)length;
        rule->width_q16 = (uint16_t)(row[16] * 256u + row[17]);
        rule->ticks = row[18];
        fx->tracer_pixels[i] = row + 20;
    }
    return true;
}

static bool open_shield_noise(const uint8_t *data, uint32_t bytes, GrenadeFx *fx)
{
    if (bytes != SHIELD_NOISE_CHUNK || word(data) != UINT32_C(0x53484e31) ||
        word(data + 4) != SHIELD_NOISE_CHUNK || data[8] != FX_SHIELD_NOISE_SIDE ||
        data[9] != FX_SHIELD_NOISE_SIDE || data[10] != 15u || data[11] != 0u) return false;
    const uint8_t *tile = data + SHIELD_NOISE_HEADER;
    for (unsigned i = 0; i < FX_SHIELD_NOISE_BYTES; ++i)
        if (tile[i] > 15u) return false;
    fx->shield_noise = tile;
    return true;
}

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
__attribute__((optimize("Os")))
#endif
bool grenade_fx_open(const uint8_t *data, uint32_t bytes, const uint16_t *palette, unsigned colors, GrenadeFx *out)
{
    if (!data || !out || bytes < HEADER) return false;
    uint32_t first = word(data + 4);
    GrenadeFx fx = {0};
    if (first > bytes || !open_layers(data, first, palette, colors, fx.layers, fx.remap, FX_GRENADE_LAYERS, 1, &fx.blend[0]))
        return false;
    uint32_t remaining = bytes - first;
    const uint8_t *cursor = data + first;
    if (remaining) {
        if (remaining == SHIELD_NOISE_CHUNK && word(cursor) == UINT32_C(0x53484e31)) {
            if (!open_shield_noise(cursor, remaining, &fx)) return false;
            remaining = 0;
        } else {
            if (remaining < HEADER) return false;
            uint32_t second = word(cursor + 4);
            if (second > remaining || !open_layers(cursor, second, palette, colors, fx.mounted,
                                                   fx.mounted_remap, FX_PRIMARY_MOUNTED_LAYERS, 2, &fx.blend[1])) return false;
            cursor += second;
            remaining -= second;
        }
    }
    if (remaining) {
        if (remaining == SHIELD_NOISE_CHUNK && word(cursor) == UINT32_C(0x53484e31)) {
            if (!open_shield_noise(cursor, remaining, &fx)) return false;
            remaining = 0;
        } else {
            if (remaining < HEADER) return false;
            uint32_t third = word(cursor + 4);
            if (third > remaining || !open_layers(cursor, third, palette, colors, fx.mounted + FX_PRIMARY_MOUNTED_LAYERS,
                                                  fx.secondary_remap, FX_SECONDARY_MOUNTED_LAYERS, 3, &fx.blend[2])) return false;
            cursor += third;
            remaining -= third;
        }
    }
    if (remaining) {
        if (remaining == SHIELD_NOISE_CHUNK && word(cursor) == UINT32_C(0x53484e31)) {
            if (!open_shield_noise(cursor, remaining, &fx)) return false;
            remaining = 0;
        } else {
            if (remaining < HEADER) return false;
            uint32_t fourth = word(cursor + 4);
            if (fourth > remaining || !open_layers(cursor, fourth, palette, colors,
                fx.mounted + FX_HANDHELD_IMPACT_BASE, fx.handheld_remap, FX_HANDHELD_IMPACT_LAYERS, 4, &fx.blend[3])) return false;
            cursor += fourth;
            remaining -= fourth;
        }
    }
    if (remaining) {
        if (remaining == SHIELD_NOISE_CHUNK && word(cursor) == UINT32_C(0x53484e31)) {
            if (!open_shield_noise(cursor, remaining, &fx)) return false;
            remaining = 0;
        } else {
            if (remaining < HEADER) return false;
            uint32_t fifth = word(cursor + 4);
            if (fifth > remaining || !open_tracers(cursor, fifth, palette, colors, &fx)) return false;
            cursor += fifth;
            remaining -= fifth;
        }
    }
    if (remaining) {
        if (!open_shield_noise(cursor, remaining, &fx)) return false;
    }
    *out = fx;
    return true;
}

const uint8_t *game_grenade_fx_shield_noise(const GrenadeFx *fx)
{
    return fx ? fx->shield_noise : NULL;
}

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
__attribute__((noinline))
#endif
static bool draw_layer(const GrenadeFxLayer *layer, const uint8_t remap[16], uint32_t age,
                       const int32_t position[3], const ViewPrepared *view, uint8_t *color,
                       const uint16_t *depth, const RasterHooks *hooks, const uint8_t *blend)
{
    const uint8_t *pixels = world_weapon_fx_frame(layer->pixels, layer->frames, layer->ticks, age);
    return pixels && world_weapon_fx_draw(pixels, layer->size_q16, position, view, color, depth,
                                         remap, layer->additive ? blend : NULL, hooks);
}

bool grenade_fx_draw(const GrenadeFx *fx, unsigned kind, uint32_t age, const int32_t position[3],
                      const ViewPrepared *view, uint8_t *color, const uint16_t *depth, const RasterHooks *hooks)
{
    return kind < FX_GRENADE_LAYERS && draw_layer(&fx->layers[kind], fx->remap, age, position,
                                                  view, color, depth, hooks, fx->blend[0]);
}

bool mounted_fx_draw(const GrenadeFx *fx, unsigned kind, uint32_t age, const int32_t position[3],
                     const ViewPrepared *view, uint8_t *color, const uint16_t *depth,
                     const RasterHooks *hooks, bool own_view)
{
    if (kind >= FX_MOUNTED_LAYERS ||
        (own_view && kind != FX_SCORPION_CANNON_LAYER && fx->mounted[kind].third_person)) return false;
    unsigned section = kind < FX_PRIMARY_MOUNTED_LAYERS ? 1 : kind < FX_HANDHELD_IMPACT_BASE ? 2 : 3;
    const uint8_t *remap = section == 1 ? fx->mounted_remap :
                           section == 2 ? fx->secondary_remap : fx->handheld_remap;
    return draw_layer(&fx->mounted[kind], remap, age, position, view, color, depth, hooks, fx->blend[section]);
}

static int32_t trail_lerp(int32_t start, int32_t end, uint32_t fraction)
{
    return start + (int32_t)((((int64_t)end - start) * fraction) >> 16);
}

static uint32_t clip_split_q16(int64_t da, int64_t db)
{
    /* Compute clamp(round_down(|da| * 65536 / |da - db|), 0, 65536) using 32-bit division only. */
    uint64_t num = da < 0 ? (uint64_t)(-da) : (uint64_t)da;
    int64_t diff = da - db;
    uint64_t den = diff < 0 ? (uint64_t)(-diff) : (uint64_t)diff;
    if (!den) return 0;
    if (num >= den) return 65536u;
    while (den > UINT32_C(0x0000ffff)) {
        num >>= 1;
        den >>= 1;
    }
    return (uint32_t)(((uint32_t)num << 16) / (uint32_t)den);
}

static bool trail_clip(const ViewPrepared *view, const ViewVertex *start, const ViewVertex *end,
                       ViewVertex *a, ViewVertex *b)
{
    const int32_t tan_x = view->frustum.tan_x, tan_y = view->frustum.tan_y;
    const int64_t sx = ((int64_t)start->z * tan_x) >> 16, sy = ((int64_t)start->z * tan_y) >> 16;
    const int64_t ex = ((int64_t)end->z * tan_x) >> 16, ey = ((int64_t)end->z * tan_y) >> 16;
    int64_t da[6] = {(int64_t)start->z - view->frustum.near_z, (int64_t)view->frustum.far_z - start->z,
                     sx + start->x, sx - start->x, sy + start->y, sy - start->y};
    int64_t db[6] = {(int64_t)end->z - view->frustum.near_z, (int64_t)view->frustum.far_z - end->z,
                     ex + end->x, ex - end->x, ey + end->y, ey - end->y};
    uint32_t low = 0, high = 65536;
    for (unsigned i = 0; i < 6; ++i) {
        if (da[i] >= 0 && db[i] >= 0) continue;
        if (da[i] < 0 && db[i] < 0) return false;
        uint32_t split = clip_split_q16(da[i], db[i]);
        if (da[i] < 0 && split > low) low = split;
        if (db[i] < 0 && split < high) high = split;
    }
    if (high <= low) return false;
    uint32_t limits[2] = {low, high};
    ViewVertex *ends[2] = {a, b};
    for (unsigned i = 0; i < 2; ++i) {
        ViewVertex *point = ends[i];
        point->z = trail_lerp(start->z, end->z, limits[i]);
        if (point->z < view->frustum.near_z) point->z = view->frustum.near_z;
        if (point->z > view->frustum.far_z) point->z = view->frustum.far_z;
        int32_t x = trail_lerp(start->x, end->x, limits[i]), y = trail_lerp(start->y, end->y, limits[i]);
        int32_t side = (int32_t)(((int64_t)point->z * tan_x) >> 16);
        int32_t up = (int32_t)(((int64_t)point->z * tan_y) >> 16);
        point->x = x < -side ? -side : x > side ? side : x;
        point->y = y < -up ? -up : y > up ? up : y;
    }
    return true;
}

bool game_tracer_draw(const GrenadeFx *fx, const MatchTracer *trail, uint32_t tick, const ViewPrepared *view,
                      uint8_t *color, const uint16_t *depth)
{
    if (!fx || !trail || !view || !color || !depth || !trail->kind || trail->kind > MATCH_TRACER_KINDS) return false;
    unsigned kind = trail->kind - 1u;
    const MatchTracerRule *rule = &fx->tracer_rules[kind];
    uint32_t age = tick - trail->tick;
    if (age >= rule->ticks || !fx->tracer_pixels[kind]) return false;
    ViewVertex from = {trail->start[0], trail->start[1], trail->start[2], {0}};
    ViewVertex to = {trail->end[0], trail->end[1], trail->end[2], {0}};
    ViewVertex start, end, a = {0}, b = {0};
    ViewProjectedVertex pa, pb;
    if (view_transform(view, &from, &start) != VIEW_OK || view_transform(view, &to, &end) != VIEW_OK)
        return false;
    /* Clamp tick-0 trails so a gun barrel pressed against a wall never draws backwards
       or pierces through the wall behind the barrel. */
    enum { BARREL_ZONE_Q16 = 98304 };
    if (age == 0 && start.z > 0 && start.z <= BARREL_ZONE_Q16 &&
        start.x >= -65536 && start.x <= 65536 && start.y >= -65536 && start.y <= 65536 &&
        end.z <= start.z) return false;
    if (!trail_clip(view, &start, &end, &a, &b) || view_project_vertex(view, &a, a.z, &pa) != VIEW_OK ||
        view_project_vertex(view, &b, b.z, &pb) != VIEW_OK) return false;
    unsigned width = view->viewport.width, height = view->viewport.height;
    int ax0 = pa.raster.x / 16 - view->viewport.x;
    int ay0 = pa.raster.y / 16 - view->viewport.y;
    if (age == 0 && a.z <= BARREL_ZONE_Q16 && a.z < b.z &&
        (unsigned)ax0 < width && (unsigned)ay0 < height &&
        pa.raster.depth > depth[(unsigned)ay0 * width + (unsigned)ax0]) return false;
    int dx = pb.raster.x - pa.raster.x, dy = pb.raster.y - pa.raster.y;
    int ax = dx < 0 ? -dx : dx, ay = dy < 0 ? -dy : dy;
    unsigned count = (unsigned)((ax > ay ? ax : ay) + 15) / 16u + 1u;
    unsigned opacity = (rule->ticks - age) * 16u / rule->ticks;
    uint32_t increment = 65536u / count;
    uint32_t nearest = (uint32_t)(a.z < b.z ? a.z : b.z);
    uint64_t scaled = ((uint64_t)view->focal_x_q16 * rule->width_q16) >> 20;
    unsigned size = (scaled > UINT32_MAX ? UINT32_MAX : (uint32_t)scaled) / nearest;
    bool written = false;
    for (unsigned step = 0, fraction = 0; step < count; ++step, fraction += increment) {
        uint8_t pixel = fx->tracer_pixels[kind][fraction >> 13];
        unsigned alpha = (pixel & 15u) * opacity >> 4;
        int x = trail_lerp(pa.raster.x, pb.raster.x, fraction) / 16 - view->viewport.x;
        int y = trail_lerp(pa.raster.y, pb.raster.y, fraction) / 16 - view->viewport.y;
        unsigned z = (unsigned)trail_lerp(pa.raster.depth, pb.raster.depth, fraction);
        for (int offset = size > 1 ? -1 : 0; offset <= (size > 2 ? 1 : 0); ++offset) {
            unsigned px = (unsigned)(x + (ay > ax ? offset : 0));
            unsigned py = (unsigned)(y + (ay <= ax ? offset : 0));
            if (px >= width || py >= height || (alpha != 15 && alpha <= game_fx_coverage[(py & 3) * 4 + (px & 3)]))
                continue;
            unsigned position = py * width + px;
            if (z <= depth[position]) {
                uint8_t value = fx->tracer_remap[pixel >> 4];
                written |= color[position] != value;
                color[position] = value;
            }
        }
    }
    return written;
}
