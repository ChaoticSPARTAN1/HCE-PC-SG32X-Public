#include "grenade_fx.h"

enum { HEADER = 48, ROW_BYTES = 12, SIZE = 16, FRAME_BYTES = SIZE * SIZE };
const uint8_t game_fx_coverage[16] = {0,8,2,10,12,4,14,6,3,11,1,9,15,7,13,5};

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

static bool open_layers(const uint8_t *data, uint32_t bytes, const uint16_t *palette, unsigned colors,
                        GrenadeFxLayer *layers, uint8_t remap[16], unsigned count, unsigned version)
{
    bool mounted = version != 1;
    uint32_t expected = HEADER + ROW_BYTES * count;
    if (bytes < expected || word(data) != UINT32_C(0x47465830) + version ||
        word(data + 4) != bytes || word(data + 8) != count || word(data + 12) != SIZE ||
        !game_fx_remap(data + 16, palette, colors, remap)) return false;
    for (unsigned i = 0; i < count; ++i) {
        const uint8_t *row = data + HEADER + i * ROW_BYTES;
        unsigned frames = row[0], ticks = row[1], mode = row[2];
        uint32_t size = word(row + 4);
        if (mounted && !(word(row) | size | word(row + 8))) continue;
        if (!frames || frames > 4 || !ticks || row[3] || (mode && (!mounted || mode != 2)) ||
            !size || size > 16u * 65536 || word(row + 8) != expected ||
            frames * FRAME_BYTES > bytes - expected) return false;
        layers[i] = (GrenadeFxLayer){data + expected, size, (uint8_t)frames, (uint8_t)ticks, (uint8_t)mode};
        expected += frames * FRAME_BYTES;
    }
    return expected == bytes;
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

bool grenade_fx_open(const uint8_t *data, uint32_t bytes, const uint16_t *palette, unsigned colors, GrenadeFx *out)
{
    if (!data || !out || bytes < HEADER) return false;
    uint32_t first = word(data + 4);
    GrenadeFx fx = {0};
    if (first > bytes || !open_layers(data, first, palette, colors, fx.layers, fx.remap, FX_GRENADE_LAYERS, 1))
        return false;
    if (first != bytes) {
        uint32_t remaining = bytes - first;
        const uint8_t *mounted = data + first;
        if (remaining < HEADER) return false;
        uint32_t second = word(mounted + 4);
        if (second > remaining || !open_layers(mounted, second, palette, colors, fx.mounted,
                                               fx.mounted_remap, FX_PRIMARY_MOUNTED_LAYERS, 2)) return false;
        if (second != remaining) {
            mounted += second;
            remaining -= second;
            if (remaining < HEADER) return false;
            uint32_t third = word(mounted + 4);
            if (third > remaining || !open_layers(mounted, third, palette, colors, fx.mounted + FX_PRIMARY_MOUNTED_LAYERS,
                                                  fx.secondary_remap, FX_SECONDARY_MOUNTED_LAYERS, 3)) return false;
            if (third != remaining) {
                mounted += third;
                remaining -= third;
                if (remaining < HEADER) return false;
                uint32_t fourth = word(mounted + 4);
                if (fourth > remaining || !open_layers(mounted, fourth, palette, colors,
                    fx.mounted + FX_HANDHELD_IMPACT_BASE, fx.handheld_remap, FX_HANDHELD_IMPACT_LAYERS, 4)) return false;
                if (fourth != remaining &&
                    !open_tracers(mounted + fourth, remaining - fourth, palette, colors, &fx)) return false;
            }
        }
    }
    *out = fx;
    return true;
}

static bool draw_layer(const GrenadeFxLayer *layer, const uint8_t remap[16], uint32_t age,
                       const int32_t position[3], const ViewPrepared *view, uint8_t *color,
                       const uint16_t *depth, const RasterHooks *hooks)
{
    if (!layer->pixels || age >= layer->ticks) return false;
    ViewVertex origin = {position[0], position[1], position[2], {0}}, center;
    ViewProjectedVertex projected;
    if (view_transform(view, &origin, &center) != VIEW_OK || center.z < view->frustum.near_z ||
        view_project_vertex(view, &center, center.z, &projected) != VIEW_OK) return false;
    unsigned width = view->viewport.width, height = view->viewport.height;
    /* The prepared focal length projects to 16.4 coordinates. Convert the
       size to whole pixels before clipping the destination rectangle. */
    unsigned size = (unsigned)(((uint64_t)view->focal_x_q16 * layer->size_q16 / (uint32_t)center.z) >> 20);
    if (!size || size > 2 * width) return false;
    unsigned frame = age * layer->frames / layer->ticks;
    const uint8_t *pixels = layer->pixels + frame * FRAME_BYTES;
    int left = projected.raster.x / 16 - (int)(size / 2), top = projected.raster.y / 16 - (int)(size / 2);
    int x0 = left < 0 ? 0 : left, y0 = top < 0 ? 0 : top;
    int x1 = left + (int)size, y1 = top + (int)size;
    if (x1 > (int)width) x1 = (int)width;
    if (y1 > (int)height) y1 = (int)height;
    unsigned step = (SIZE << 16) / size;
    uint16_t z = projected.raster.depth;
    bool written = false;
    for (int y = y0; y < y1; ++y) {
        const uint8_t *row = pixels + ((unsigned)(y - top) * step >> 16) * SIZE;
        unsigned u = (unsigned)(x0 - left) * step;
        unsigned dest = (unsigned)y * width + (unsigned)x0;
        for (int x = x0; x < x1; ++x, ++dest, u += step) {
            uint8_t pixel = row[u >> 16];
            unsigned alpha = pixel & 15u;
            if (z <= depth[dest] && (alpha == 15 || alpha > game_fx_coverage[(y & 3) * 4 + (x & 3)])) {
                written |= color[dest] != remap[pixel >> 4];
                color[dest] = remap[pixel >> 4];
            }
        }
        if (hooks && hooks->progress) hooks->progress(hooks->context);
    }
    return written;
}

bool grenade_fx_draw(const GrenadeFx *fx, unsigned kind, uint32_t age, const int32_t position[3],
                      const ViewPrepared *view, uint8_t *color, const uint16_t *depth, const RasterHooks *hooks)
{
    return kind < FX_GRENADE_LAYERS && draw_layer(&fx->layers[kind], fx->remap, age, position,
                                                  view, color, depth, hooks);
}

bool mounted_fx_draw(const GrenadeFx *fx, unsigned kind, uint32_t age, const int32_t position[3],
                     const ViewPrepared *view, uint8_t *color, const uint16_t *depth,
                     const RasterHooks *hooks, bool own_view)
{
    if (kind >= FX_MOUNTED_LAYERS || (own_view && fx->mounted[kind].third_person)) return false;
    const uint8_t *remap = kind < FX_PRIMARY_MOUNTED_LAYERS ? fx->mounted_remap :
                           kind < FX_HANDHELD_IMPACT_BASE ? fx->secondary_remap : fx->handheld_remap;
    return draw_layer(&fx->mounted[kind], remap, age, position, view, color, depth, hooks);
}

static int32_t trail_lerp(int32_t start, int32_t end, uint32_t fraction)
{
    return start + (int32_t)(((int64_t)end - start) * fraction / 65536);
}

static bool trail_clip(const ViewPrepared *view, const ViewVertex *start, const ViewVertex *end,
                       ViewVertex *a, ViewVertex *b)
{
    const int32_t tan_x = view->frustum.tan_x, tan_y = view->frustum.tan_y;
    const int64_t sx = (int64_t)start->z * tan_x / 65536, sy = (int64_t)start->z * tan_y / 65536;
    const int64_t ex = (int64_t)end->z * tan_x / 65536, ey = (int64_t)end->z * tan_y / 65536;
    int64_t da[6] = {(int64_t)start->z - view->frustum.near_z, (int64_t)view->frustum.far_z - start->z,
                     sx + start->x, sx - start->x, sy + start->y, sy - start->y};
    int64_t db[6] = {(int64_t)end->z - view->frustum.near_z, (int64_t)view->frustum.far_z - end->z,
                     ex + end->x, ex - end->x, ey + end->y, ey - end->y};
    uint32_t low = 0, high = 65536;
    for (unsigned i = 0; i < 6; ++i) {
        if (da[i] >= 0 && db[i] >= 0) continue;
        if (da[i] < 0 && db[i] < 0) return false;
        uint32_t split = (uint32_t)((da[i] * 65536) / (da[i] - db[i]));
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
        int32_t side = (int32_t)((int64_t)point->z * tan_x / 65536);
        int32_t up = (int32_t)((int64_t)point->z * tan_y / 65536);
        point->x = x < -side ? -side : x > side ? side : x;
        point->y = y < -up ? -up : y > up ? up : y;
    }
    return true;
}

bool game_tracer_draw(const GrenadeFx *fx, const MatchTracer *trail, uint32_t tick, const ViewPrepared *view,
                      uint8_t *color, const uint16_t *depth)
{
    if (!trail->kind || trail->kind > MATCH_TRACER_KINDS) return false;
    unsigned kind = trail->kind - 1u;
    const MatchTracerRule *rule = &fx->tracer_rules[kind];
    uint32_t age = tick - trail->tick;
    if (age >= rule->ticks) return false;
    ViewVertex from = {trail->start[0], trail->start[1], trail->start[2], {0}};
    ViewVertex to = {trail->end[0], trail->end[1], trail->end[2], {0}};
    ViewVertex start, end, a = {0}, b = {0};
    ViewProjectedVertex pa, pb;
    if (view_transform(view, &from, &start) != VIEW_OK || view_transform(view, &to, &end) != VIEW_OK ||
        !trail_clip(view, &start, &end, &a, &b) || view_project_vertex(view, &a, a.z, &pa) != VIEW_OK ||
        view_project_vertex(view, &b, b.z, &pb) != VIEW_OK) return false;
    int dx = pb.raster.x - pa.raster.x, dy = pb.raster.y - pa.raster.y;
    int ax = dx < 0 ? -dx : dx, ay = dy < 0 ? -dy : dy;
    unsigned count = (unsigned)((ax > ay ? ax : ay) + 15) / 16u + 1u;
    unsigned width = view->viewport.width, height = view->viewport.height;
    unsigned opacity = (rule->ticks - age) * 16u / rule->ticks;
    uint32_t increment = 65536u / count;
    uint32_t nearest = (uint32_t)(a.z < b.z ? a.z : b.z);
    unsigned size = (unsigned)(((uint64_t)view->focal_x_q16 * rule->width_q16 / nearest) >> 20);
    bool written = false;
    for (unsigned step = 0, fraction = 0; step < count; ++step, fraction += increment) {
        uint8_t pixel = fx->tracer_pixels[kind][fraction >> 13];
        unsigned alpha = (pixel & 15u) * opacity >> 4;
        int x = trail_lerp(pa.raster.x, pb.raster.x, fraction) / 16;
        int y = trail_lerp(pa.raster.y, pb.raster.y, fraction) / 16;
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
