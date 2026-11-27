"""Apply checked renderer substitutions to a private copy of the frozen baseline."""
from pathlib import Path
import hashlib
import shutil


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Renderer integration context mismatch: {old[:72]}")
    return text.replace(old, new)


def bounded_scene(source):
    source = replace_once(
        source,
        'static int32_t positions[WORLD_VERTEX_COUNT][3];\nstatic uint8_t generations[WORLD_VERTEX_COUNT],generation;',
        '#include "vertex_cache.h"\nstatic GameRenderVertex vertex_cache[GAME_RENDER_VERTEX_CACHE_SLOTS];',
    )
    first = source.index('        generation++;')
    last = source.index('    for(i=0;i<s->triangles;i++) {', first)
    source = source[:first] + '''    }
    for (i = 0; i < GAME_RENDER_VERTEX_CACHE_SLOTS; i++) {
        vertex_cache[i].key = 0;
        if (!(i & 255u)) progress(hooks);
    }
''' + source[last:]
    first = source.index('            if(bvh) {', source.index('int world_render('))
    last = source.index('            for(k=0;k<4;k++)', first)
    source = source[:first] + '''            GameRenderVertex *cached = game_render_vertex_slot(vertex_cache, index);
            if (cached->key != index + 1u) {
                ViewVertex input = {0}, output;
                input.x = signed_word(v);
                input.y = signed_word(v + 4);
                input.z = signed_word(v + 8);
                if (view_transform(&view, &input, &output) != VIEW_OK) return 3;
                cached->key = index + 1u;
                cached->x = output.x;
                cached->y = output.y;
                cached->z = output.z;
                stats->transformed++;
            } else stats->cache_hits++;
            vertices[j].x = cached->x;
            vertices[j].y = cached->y;
            vertices[j].z = cached->z;
''' + source[last:]
    return replace_once(source, 'if(bvh)stats->transform_ticks+=now(clock)-started;',
                        'stats->transform_ticks+=now(clock)-started;')


def shared_gradient_division(source):
    source = replace_once(source, '#include "raster.h"', '#include "raster.h"\n#include "gradient_divide.h"')
    source = replace_once(source, 'int32_t av,int32_t bv,int32_t cv,int32_t area,',
                          'int32_t av,int32_t bv,int32_t cv,RenderDivisor divisor,')
    source = replace_once(source, '16*((int64_t)(bv-av)*(c->y-a->y)-(int64_t)(cv-av)*(b->y-a->y))/area',
                          'render_gradient_divide(16*((int64_t)(bv-av)*(c->y-a->y)-(int64_t)(cv-av)*(b->y-a->y)), divisor)')
    source = replace_once(source, '16*((int64_t)(b->x-a->x)*(cv-av)-(int64_t)(c->x-a->x)*(bv-av))/area',
                          'render_gradient_divide(16*((int64_t)(b->x-a->x)*(cv-av)-(int64_t)(c->x-a->x)*(bv-av)), divisor)')
    source = replace_once(source, 'a=mode==RASTER_FLAT ? 0 : (mode==RASTER_AFFINE ? 2 : 3);',
                          'RenderDivisor divisor = render_divisor((uint32_t)area);\n    a=mode==RASTER_FLAT ? 0 : (mode==RASTER_AFFINE ? 2 : 3);')
    source = replace_once(source, 'attrs[i][2],area,x0,y0,x1,y1)', 'attrs[i][2],divisor,x0,y0,x1,y1)')
    return replace_once(source, 'v[2].depth*256,area,x0,y0,x1,y1)', 'v[2].depth*256,divisor,x0,y0,x1,y1)')


def raster_small_spans(source):
    source = replace_once(source, '    a=mode==RASTER_FLAT ? 0 : (mode==RASTER_AFFINE ? 2 : 3);', '''
    /* A tiny projected triangle may contain no pixel center. Check the same
       biased edges before computing attributes that would never be used. */
    if (x1 - x0 <= 2 && y1 - y0 <= 2) {
        int has_sample = 0;
        for (int sy = 0; sy < y1 - y0; sy++) {
            int32_t e0 = e[0] + sy * ey[0];
            int32_t e1 = e[1] + sy * ey[1];
            int32_t e2 = e[2] + sy * ey[2];
            if ((e0 | e1 | e2) >= 0 || (x1 - x0 == 2 &&
                ((e0 + ex[0]) | (e1 + ex[1]) | (e2 + ex[2])) >= 0)) {
                has_sample = 1;
                break;
            }
        }
        if (!has_sample) {
            if (stats) {
                stats->drawn++;
                stats->tested += (uint32_t)(x1 - x0) * (uint32_t)(y1 - y0);
            }
            return RASTER_OK;
        }
    }
    a=mode==RASTER_FLAT ? 0 : (mode==RASTER_AFFINE ? 2 : 3);''')
    source = replace_once(source, '''                unsigned length;int32_t q_end,pu,pv,eu,ev,du,dv;''',
                          '                unsigned length;int32_t pu,pv,du=0,dv=0;')
    source = replace_once(source, '''                q_end=(int32_t)((int64_t)value[2]+(int64_t)step[2]*(length-1));
                if(value[2]<=0 || q_end<=0) {if(stats)stats->rejected++;return RASTER_RANGE;}
                pu=(int32_t)((int64_t)value[0]*65536/value[2]);
                pv=(int32_t)((int64_t)value[1]*65536/value[2]);
                eu=(int32_t)(((int64_t)value[0]+(int64_t)step[0]*(length-1))*65536/q_end);
                ev=(int32_t)(((int64_t)value[1]+(int64_t)step[1]*(length-1))*65536/q_end);
                du=length>1 ? (eu-pu)/(int32_t)(length-1) : 0;
                dv=length>1 ? (ev-pv)/(int32_t)(length-1) : 0;''', '''                if (value[2]<=0) {if(stats)stats->rejected++;return RASTER_RANGE;}
                pu=(int32_t)((int64_t)value[0]*65536/value[2]);
                pv=(int32_t)((int64_t)value[1]*65536/value[2]);
                if (length > 1) {
                    int32_t q_end=(int32_t)((int64_t)value[2]+(int64_t)step[2]*(length-1));
                    if (q_end<=0) {if(stats)stats->rejected++;return RASTER_RANGE;}
                    int32_t eu=(int32_t)(((int64_t)value[0]+(int64_t)step[0]*(length-1))*65536/q_end);
                    int32_t ev=(int32_t)(((int64_t)value[1]+(int64_t)step[1]*(length-1))*65536/q_end);
                    du=(eu-pu)/(int32_t)(length-1);
                    dv=(ev-pv)/(int32_t)(length-1);
                }''')
    return source


def raster_row_hooks(source):
    # The existing setup and row checkpoints remain. An entire row is bounded
    # by 320 pixels and does not need separate calls per 16-pixel texture block.
    source = replace_once(source, '''        progress(hooks);
    }
    if(!gradient(&g[3]''', '''    }
    if(!gradient(&g[3]''')
    return replace_once(source, '''                progress(hooks);
            }
        }
        rejected+=span.rejected''', '''            }
        }
        rejected+=span.rejected''')


def raster_fast_clamp(source):
    return replace_once(source, '''            int32_t x=u/65536,y=v/65536;uint8_t color;
            if(x<0)x=0;else if((uint32_t)x>=width)x=(int32_t)width-1;
            if(y<0)y=0;else if((uint32_t)y>=height)y=(int32_t)height-1;
            color=texture->pixels[(unsigned)y*width+(unsigned)x];''', '''            /* Negative coordinates produce a large unsigned index and
               enter the same range check as coordinates past the far edge. */
            unsigned x = (uint32_t)u >> 16, y = (uint32_t)v >> 16;
            if (x >= width) x = u < 0 ? 0 : width - 1;
            if (y >= height) y = v < 0 ? 0 : height - 1;
            uint8_t color = texture->pixels[y * width + x];''')


def affine_scene(source):
    return replace_once(source, 'chart?RASTER_PERSPECTIVE_16:RASTER_FLAT', 'chart?RASTER_AFFINE:RASTER_FLAT')


def reuse_projection(source):
    source = replace_once(source, 'ViewProjectedTriangle triangles[VIEW_TRIANGLE_CAPACITY];',
                          '''
    enum { DEPTH_BANDS = 3 };
    /* Keep one copy of each projected vertex until every band is valid. */
    ViewProjectedVertex bands[DEPTH_BANDS][VIEW_POLYGON_CAPACITY];
    uint8_t band_counts[DEPTH_BANDS] = {0};''')
    source = replace_once(source, '    for(band=0;band<3;band++) {',
                          '    for (band = 0; band < DEPTH_BANDS; ++band) {')
    source = replace_once(source, '        if(band==2 && split)return VIEW_RANGE;',
                          '        if (band == DEPTH_BANDS - 1 && split) return VIEW_RANGE;')
    old = '''        for(i=1;i+1<front.count;i++) {
            ViewVertex *corners[3]={&front.vertices[0],&front.vertices[i],&front.vertices[i+1]};
            if(used==VIEW_TRIANGLE_CAPACITY)return VIEW_CAPACITY;
            for(j=0;j<3;j++){status=view_project_vertex(view,corners[j],min,&triangles[used].vertices[j]);if(status!=VIEW_OK)return status;}
            used++;
        }'''
    new = '''        if (front.count >= 3) {
            ViewProjectedVertex *projected = bands[band];
            for (j = 0; j < front.count; j++) {
                status = view_project_vertex(view, &front.vertices[j], min, &projected[j]);
                if (status != VIEW_OK) return status;
            }
            used += front.count - 2;
            if (used > VIEW_TRIANGLE_CAPACITY) return VIEW_CAPACITY;
            band_counts[band] = (uint8_t)front.count;
        }'''
    source = replace_once(source, old, new)
    return replace_once(source, '''    if(used>capacity)return VIEW_CAPACITY;
    for(i=0;i<used;i++)out[i]=triangles[i];''', '''    if (used > capacity) return VIEW_CAPACITY;
    uint32_t output = 0;
    for (band = 0; band < DEPTH_BANDS; ++band) {
        const ViewProjectedVertex *projected = bands[band];
        for (i = 1; i + 1 < band_counts[band]; ++i) {
            out[output].vertices[0] = projected[0];
            out[output].vertices[1] = projected[i];
            out[output].vertices[2] = projected[i + 1];
            ++output;
        }
    }''')


def compact_clipping(source):
    start = source.index('static int same(')
    source = source[:start] + '''static unsigned view_outcode(const ViewPrepared *view, const ViewVertex *vertex)
{
    int64_t x = (int64_t)vertex->x * 65536;
    int64_t y = (int64_t)vertex->y * 65536;
    int64_t horizontal = (int64_t)vertex->z * view->frustum.tan_x;
    int64_t vertical = (int64_t)vertex->z * view->frustum.tan_y;
    unsigned code = 0;
    if (vertex->z < view->frustum.near_z) code |= 1u;
    if (vertex->z > view->frustum.far_z) code |= 2u;
    if (horizontal + x < 0) code |= 4u;
    if (horizontal - x < 0) code |= 8u;
    if (vertical + y < 0) code |= 16u;
    if (vertical - y < 0) code |= 32u;
    return code;
}

''' + source[start:]
    source = replace_once(source, 'const ViewVertex *a=&input->vertices[i],*b=&input->vertices[(i+1)%input->count];',
        'const ViewVertex *a=&input->vertices[i],*b=&input->vertices[i + 1 == input->count ? 0 : i + 1];')
    source = replace_once(source, '''    unsigned i,j;ViewStatus status;output->count=0;
    for(i=0;i<input->count;i++) {
        const ClipVertex *a=&input->vertices[i],*b=&input->vertices[(i+1)%input->count];
        int64_t da=clip_distance(view,a,plane),db=clip_distance(view,b,plane);
''', '''    unsigned i,j;ViewStatus status;output->count=0;
    const ClipVertex *a = &input->vertices[0];
    int64_t first_distance = clip_distance(view, a, plane);
    int64_t da = first_distance;
    for(i=0;i<input->count;i++) {
        unsigned next = i + 1 == input->count ? 0 : i + 1;
        const ClipVertex *b = &input->vertices[next];
        int64_t db = next ? clip_distance(view, b, plane) : first_distance;
''')
    source = replace_once(source, '''            ClipVertex vertex;const ClipVertex *first=a,*last=b,*swap;uint64_t t;
            if(clip_compare(first,last)>0){swap=first;first=last;last=swap;}
            da=clip_distance(view,first,plane);db=clip_distance(view,last,plane);
            t=fraction_q32(magnitude(da),magnitude(da)+magnitude(db));''', '''            ClipVertex vertex;
            const ClipVertex *first = a, *last = b;
            uint64_t magnitude_a = magnitude(da), magnitude_b = magnitude(db);
            uint64_t numerator = magnitude_a;
            if (clip_compare(first, last) > 0) {
                first = b;
                last = a;
                numerator = magnitude_b;
            }
            uint64_t t = fraction_q32(numerator, magnitude_a + magnitude_b);''')
    source = replace_once(source, '''        if(clip_distance(view,b,plane)>=0){status=clip_append(output,b);if(status!=VIEW_OK)return status;}
''', '''        if(db>=0){status=clip_append(output,b);if(status!=VIEW_OK)return status;}
        da = db;
        a = b;
''')
    source = replace_once(source, 'unsigned code=0;for(plane=0;plane<6;plane++)if(distance(view,&vertices[i],plane,0)<0)code|=1u<<plane;',
                          'unsigned code = view_outcode(view, &vertices[i]);')
    source = replace_once(source, '''    for(plane=0;plane<6;plane++) {
        status=precise_plane(view,&a,plane,&b);if(status!=VIEW_OK)return status;
        a.count=b.count;for(i=0;i<b.count;i++)a.vertices[i]=b.vertices[i];
        if(a.count<3){out->count=0;return VIEW_EMPTY;}
    }''', '''    ClipPolygon *input = &a, *output = &b;
    for(plane=0;plane<6;plane++) {
        status=precise_plane(view,input,plane,output);if(status!=VIEW_OK)return status;
        if(output->count<3){out->count=0;return VIEW_EMPTY;}
        ClipPolygon *swap = input;
        input = output;
        output = swap;
    }''')
    source = replace_once(source, 'for(i=0;i<a.count;i++) {', 'for(i=0;i<input->count;i++) {')
    source = replace_once(source, 'rounded_shift(a.vertices[i].values[j],8)', 'rounded_shift(input->vertices[i].values[j],8)')
    return replace_once(source, 'for(i=0;i<6;i++)if(distance(view,vertex,i,0)<0)return VIEW_RANGE;',
                        'if (view_outcode(view, vertex)) return VIEW_RANGE;')


def cache_projection_view(source):
    source = replace_once(source, '#include "view.h"', '#include "view.h"\n#include "projection_cache.h"')
    start = source.index('ViewStatus view_project_vertex(')
    end = source.index('ViewStatus view_project_triangle(', start)
    source = source[:start] + '''static ViewStatus project_vertex(const ViewPrepared *view, const ViewVertex *vertex,
                                 int32_t nearest_z, ViewProjectedVertex *out,
                                 GameRenderProjectionCache *cache)
{
    if (!valid(view) || !vertex || !out) return VIEW_INVALID;
    if (nearest_z < view->frustum.near_z || nearest_z > vertex->z) return VIEW_RANGE;
    uint32_t q = nearest_z == vertex->z ? 1048576u :
        (uint32_t)((uint64_t)(uint32_t)nearest_z * 1048576u / (uint32_t)vertex->z);
    if (q < 1024u) return VIEW_RANGE;

    GameRenderProjection *entry = 0;
    ViewProjectedVertex result;
    if (cache) {
        entry = &cache->entries[game_render_projection_index(vertex)];
    }
    if (entry && entry->z == vertex->z && entry->x == vertex->x && entry->y == vertex->y) {
        result.raster.x = entry->screen_x;
        result.raster.y = entry->screen_y;
        result.raster.depth = entry->depth;
    } else {
        if (view_outcode(view, vertex)) return VIEW_RANGE;
        int64_t rx = (int64_t)vertex->x * 1048576 / vertex->z;
        int64_t ry = (int64_t)vertex->y * 1048576 / vertex->z;
        int64_t sx = view->viewport.x * 16 + view->viewport.width * 8 + rounded_shift(rx * view->focal_x_q16, 36);
        int64_t sy = view->viewport.y * 16 + view->viewport.height * 8 - rounded_shift(ry * view->focal_y_q16, 36);
        if (sx < view->viewport.x * 16 || sx > (view->viewport.x + view->viewport.width) * 16 ||
            sy < view->viewport.y * 16 || sy > (view->viewport.y + view->viewport.height) * 16) return VIEW_RANGE;
        uint64_t numerator = (uint64_t)(uint32_t)view->frustum.far_z * (uint32_t)(vertex->z - view->frustum.near_z);
        uint64_t denominator = (uint64_t)(uint32_t)vertex->z * (uint32_t)(view->frustum.far_z - view->frustum.near_z);
        uint32_t fraction = fraction_q30(numerator, denominator);
        result.raster.x = (int32_t)sx;
        result.raster.y = (int32_t)sy;
        result.raster.depth = (uint16_t)(((uint64_t)fraction * 65534u + (1u << 29)) >> 30);
        if (entry) {
            entry->x = vertex->x;
            entry->y = vertex->y;
            entry->z = vertex->z;
            entry->screen_x = (uint16_t)sx;
            entry->screen_y = (uint16_t)sy;
            entry->depth = result.raster.depth;
        }
    }
    result.raster.u = vertex->attributes[0];
    result.raster.v = vertex->attributes[1];
    result.raster.q = (int32_t)q;
    for (unsigned i = 0; i < 4; i++) result.attributes[i] = vertex->attributes[i];
    *out = result;
    return VIEW_OK;
}

ViewStatus view_project_vertex(const ViewPrepared *view, const ViewVertex *vertex,
                               int32_t nearest_z, ViewProjectedVertex *out)
{
    return project_vertex(view, vertex, nearest_z, out, 0);
}

''' + source[end:]
    source = replace_once(source, 'ViewStatus view_project_triangle(const ViewPrepared *view,const ViewVertex vertices[3],ViewProjectedTriangle *out,uint32_t capacity,uint32_t *count)',
        'ViewStatus game_render_project_triangle(const ViewPrepared *view,const ViewVertex vertices[3],ViewProjectedTriangle *out,uint32_t capacity,uint32_t *count,GameRenderProjectionCache *cache)')
    source = replace_once(source, 'view_project_vertex(view, &front.vertices[j], min, &projected[j])',
                          'project_vertex(view, &front.vertices[j], min, &projected[j], cache)')
    return source + '''
ViewStatus view_project_triangle(const ViewPrepared *view, const ViewVertex vertices[3],
    ViewProjectedTriangle *out, uint32_t capacity, uint32_t *count)
{
    return game_render_project_triangle(view, vertices, out, capacity, count, 0);
}
'''


def cache_projection_scene(source):
    source = replace_once(source, '#include "scene.h"',
                          '#include "scene.h"\n#include "projection_cache.h"\nstatic GameRenderProjectionCache projection_cache;')
    source = replace_once(source, '    for(i=0;i<s->triangles;i++) {', '''
    for (i = 0; i < GAME_RENDER_PROJECTION_SLOTS; i++) projection_cache.entries[i].z = 0;
    progress(hooks);
    for(i=0;i<s->triangles;i++) {''')
    return replace_once(source, 'view_project_triangle(&view,vertices,projected,VIEW_TRIANGLE_CAPACITY,&count)',
                        'game_render_project_triangle(&view,vertices,projected,VIEW_TRIANGLE_CAPACITY,&count,&projection_cache)')


def source_visibility_scene(source):
    source = replace_once(source, '#include "scene.h"', '#include "scene.h"\n#include "source_visibility_render.h"')
    source = replace_once(source, 'int world_render(const WorldScene *s,',
                          'int world_render_with_source_visibility(const WorldScene *s,')
    source = replace_once(source, 'unsigned mode,const WorldBvh *bvh)\n{',
                          'unsigned mode,const WorldBvh *bvh,const GameRenderVisibility *visibility)\n{')
    source = replace_once(source, '    camera=*snapshot;', '''    camera=*snapshot;
    const uint8_t *visible_faces = visibility && visibility->faces == s->triangles ?
        game_render_visibility_row(visibility, camera.position) : 0;''')
    source = replace_once(source, '''        if(bvh && !world_bvh_selected(i)){stats->empty++;stats->culled++;if(!(i&31))progress(hooks);continue;}''', '''
        int retained = !bvh || world_bvh_selected(i);
        if (retained && visible_faces && !(visible_faces[i >> 3] & (1u << (i & 7u)))) {
            retained = 0;
            if (bvh) stats->candidates--;
        }
        if (!retained) {
            stats->empty++;
            stats->culled++;
            if (!(i & 31u)) progress(hooks);
            continue;
        }''')
    return source + '''
int world_render(const WorldScene *scene, const ViewCamera *camera,
                 unsigned width, unsigned height, uint8_t *color, uint16_t *depth,
                 WorldStats *stats, const RasterHooks *hooks, const WorldClock *clock,
                 const WorldTextures *textures, unsigned mode, const WorldBvh *bvh)
{
    return world_render_with_source_visibility(scene, camera, width, height, color, depth,
                                              stats, hooks, clock, textures, mode, bvh, 0);
}
'''


def device_raster_division(source):
    source = replace_once(source, '#include "raster.h"', '#include "raster.h"\n#include "divide.h"')
    substitutions = (
        ('(int64_t)value[0]*65536/value[2]', 'divide_positive((int64_t)value[0]*65536,value[2])'),
        ('(int64_t)value[1]*65536/value[2]', 'divide_positive((int64_t)value[1]*65536,value[2])'),
        ('((int64_t)value[0]+(int64_t)step[0]*(length-1))*65536/q_end',
         'divide_positive(((int64_t)value[0]+(int64_t)step[0]*(length-1))*65536,q_end)'),
        ('((int64_t)value[1]+(int64_t)step[1]*(length-1))*65536/q_end',
         'divide_positive(((int64_t)value[1]+(int64_t)step[1]*(length-1))*65536,q_end)'),
    )
    for old, new in substitutions:
        source = replace_once(source, old, new)
    return source


def device_projection_division(source):
    source = replace_once(source, '#include "view.h"', '#include "view.h"\n#include "divide.h"')
    substitutions = (
        ('(uint64_t)(uint32_t)nearest_z * 1048576u / (uint32_t)vertex->z',
         'divide_positive((int64_t)nearest_z * 1048576, vertex->z)'),
        ('(int64_t)vertex->x * 1048576 / vertex->z', 'divide_positive((int64_t)vertex->x * 1048576, vertex->z)'),
        ('(int64_t)vertex->y * 1048576 / vertex->z', 'divide_positive((int64_t)vertex->y * 1048576, vertex->z)'),
    )
    for old, new in substitutions:
        source = replace_once(source, old, new)
    return source


def exact_fraction_division(source):
    source = replace_once(source, 'if(numerator>=denominator)return 1u<<30;', '''if(numerator>=denominator)return 1u<<30;
    if (((numerator | denominator) & 65535u) == 0) {
        numerator >>= 16;
        denominator >>= 16;
    }
    if (numerator <= (UINT64_MAX >> 30)) return (uint32_t)((numerator << 30) / denominator);''')
    source = replace_once(source, 'if(numerator>=denominator)return (uint64_t)1<<32;', '''if(numerator>=denominator)return (uint64_t)1<<32;
    if (((numerator | denominator) & 65535u) == 0) {
        numerator >>= 16;
        denominator >>= 16;
    } else if (((numerator | denominator) & 255u) == 0) {
        numerator >>= 8;
        denominator >>= 8;
    }
    if (numerator <= UINT32_MAX) return (numerator << 32) / denominator;''')
    return replace_once(source, 'uint32_t fraction = fraction_q30(numerator, denominator);', '''/* Far-depth ratios are near one. Divide the small complement directly
           when its scaled numerator fits, preserving the exact Q30 floor. */
        uint64_t remainder = denominator - numerator;
        uint32_t fraction;
        if (!remainder) fraction = 1u << 30;
        else if (remainder <= (UINT64_MAX >> 30)) {
            uint64_t complement = ((remainder << 30) - 1) / denominator + 1;
            fraction = (1u << 30) - (uint32_t)complement;
        } else fraction = fraction_q30(numerator, denominator);''')


def quantized_depth_include(source):
    return replace_once(source, '#include "projection_cache.h"', '''#define GAME_RENDER_DEPTH_QUANTIZATION
#include "projection_cache.h"
#include "depth_quantization.h"''')


def quantized_depth_view(source):
    source = quantized_depth_include(source)
    first = source.index('        uint64_t numerator = (uint64_t)(uint32_t)view->frustum.far_z')
    end = source.index('        if (entry) {', first)
    previous = source[first:end]
    old_coordinates = '        result.raster.x = (int32_t)sx;\n        result.raster.y = (int32_t)sy;\n'
    fallback = replace_once(previous, old_coordinates, '')
    return source[:first] + old_coordinates + '''        if (!cache || !game_render_quantized_depth(cache->depth_bias, vertex->z, &result.raster.depth)) {
''' + ''.join('    ' + line for line in fallback.splitlines(keepends=True)) + '        }\n' + source[end:]


def quantized_depth_scene(source):
    source = quantized_depth_include(source)
    anchor = '    for (i = 0; i < GAME_RENDER_PROJECTION_SLOTS; i++) projection_cache.entries[i].z = 0;'
    return replace_once(source, anchor, anchor + '''
    projection_cache.depth_bias = game_render_depth_bias(view.frustum.near_z, view.frustum.far_z);''')


def deferred_bank_scene(source):
    source = replace_once(source, '#include "scene.h"', '#include "scene.h"\n#include "banked_textures.h"')
    source = replace_once(source, 'RasterTexture texture;uint8_t flat;int chart=0;',
                          'RasterTexture texture;GameBankChart bank_chart;uint8_t flat;int chart=0;')
    source = replace_once(source, 'world_texture_face(textures,i,mode,&texture,&flat)',
                          'world_banked_texture_face(textures,i,mode,&texture,&flat,&bank_chart)')
    return replace_once(source, '''            result=raster_triangle(&surface,triangle,chart?RASTER_PERSPECTIVE_16:RASTER_FLAT,flat,chart?&texture:0,&stats->raster,hooks);''',
                        '''            if (chart)
                result = raster_banked_triangle(&surface, triangle, &texture, &bank_chart, &stats->raster, hooks);
            else
                result = raster_triangle(&surface, triangle, RASTER_FLAT, flat, 0, &stats->raster, hooks);''')


def deferred_bank_raster(source):
    source = replace_once(source, '#include "raster.h"', '#include "raster.h"\n#include "banked_textures.h"')
    source = replace_once(source, '''RasterStatus raster_triangle(RasterSurface *s,const RasterVertex input[3],unsigned mode,
                            uint8_t flat_color,const RasterTexture *texture,RasterStats *stats,
                            const RasterHooks *hooks)''', '''static RasterStatus raster_triangle_core(RasterSurface *s, const RasterVertex input[3], unsigned mode,
                                         uint8_t flat_color, const RasterTexture *texture,
                                         const GameBankChart *chart, RasterStats *stats,
                                         const RasterHooks *hooks)''')
    source = replace_once(source, '    RasterVertex v[3],swap;',
                          '    RasterTexture bound;\n    RasterVertex v[3],swap;')
    source = replace_once(source, '!texture || !texture->pixels || !power_two(texture->width)',
                          '!texture || (!texture->pixels && !chart) || !power_two(texture->width)')
    source = replace_once(source, '                length=count<16 ? count : 16;', '''                /* The window stays leased until this triangle returns. The
                   progress hook only services input, simulation and audio. */
                if (chart && !texture->pixels) {
                    bound = *texture;
                    bound.pixels = world_banked_texture_pixels(chart);
                    if (!bound.pixels) return RASTER_INVALID;
                    texture = &bound;
                }
                length=count<16 ? count : 16;''')
    return source + '''
RasterStatus raster_triangle(RasterSurface *surface, const RasterVertex vertices[3],
                             unsigned mode, uint8_t flat_color, const RasterTexture *texture,
                             RasterStats *stats, const RasterHooks *hooks)
{
    return raster_triangle_core(surface, vertices, mode, flat_color, texture, 0, stats, hooks);
}

RasterStatus raster_banked_triangle(RasterSurface *surface, const RasterVertex vertices[3],
                                    const RasterTexture *texture, const GameBankChart *chart,
                                    RasterStats *stats, const RasterHooks *hooks)
{
    return raster_triangle_core(surface, vertices, RASTER_PERSPECTIVE_16, 0, texture, chart, stats, hooks);
}
'''


def unclipped_projection(source):
    source = replace_once(source, '''ViewStatus view_clip_triangle(const ViewPrepared *view,const ViewVertex vertices[3],ViewPolygon *out)
{
    ClipPolygon a,b;ViewPolygon result;unsigned i,j,plane,any=0,common=63;ViewStatus status;
    if(!valid(view) || !vertices || !out)return VIEW_INVALID;
    for(i=0;i<3;i++) {
        unsigned code = view_outcode(view, &vertices[i]);
        any|=code;common&=code;
    }''', '''static ViewStatus clip_triangle(const ViewPrepared *view, const ViewVertex vertices[3], ViewPolygon *out,
                                unsigned any, unsigned common)
{
    ClipPolygon a,b;ViewPolygon result;unsigned i,j,plane;ViewStatus status;''')
    source = replace_once(source, 'static ViewStatus project_vertex(', '''static void triangle_outcodes(const ViewPrepared *view, const ViewVertex vertices[3],
                              unsigned *any, unsigned *common)
{
    unsigned a = view_outcode(view, &vertices[0]);
    unsigned b = view_outcode(view, &vertices[1]);
    unsigned c = view_outcode(view, &vertices[2]);
    *any = a | b | c;
    *common = a & b & c;
}

ViewStatus view_clip_triangle(const ViewPrepared *view, const ViewVertex vertices[3], ViewPolygon *out)
{
    unsigned any, common;
    if (!valid(view) || !vertices || !out) return VIEW_INVALID;
    triangle_outcodes(view, vertices, &any, &common);
    return clip_triangle(view, vertices, out, any, common);
}

static ViewStatus project_vertex(''')
    source = replace_once(source, '''ViewStatus game_render_project_triangle(const ViewPrepared *view,const ViewVertex vertices[3],ViewProjectedTriangle *out,uint32_t capacity,uint32_t *count,GameRenderProjectionCache *cache)''', '''static ViewStatus project_polygon(const ViewPrepared *view, const ViewVertex vertices[3],
                                  ViewProjectedTriangle *out, uint32_t capacity, uint32_t *count,
                                  GameRenderProjectionCache *cache, unsigned any)''')
    source = replace_once(source, '''    if(!out || !count)return VIEW_INVALID;
    status=view_clip_triangle(view,vertices,&remaining);''',
                          '''    status=clip_triangle(view,vertices,&remaining,any,0);''')
    return replace_once(source, 'ViewStatus view_project_triangle(const ViewPrepared *view,', '''ViewStatus game_render_project_triangle(const ViewPrepared *view, const ViewVertex vertices[3],
                                        ViewProjectedTriangle *out, uint32_t capacity, uint32_t *count,
                                        GameRenderProjectionCache *cache)
{
    unsigned any, common;
    if (!valid(view) || !vertices || !out || !count) return VIEW_INVALID;
    triangle_outcodes(view, vertices, &any, &common);
    if (common) {
        *count = 0;
        return VIEW_EMPTY;
    }
    if (!any) {
        int32_t nearest = vertices[0].z, farthest = nearest;
        for (unsigned i = 1; i < 3; ++i) {
            if (vertices[i].z < nearest) nearest = vertices[i].z;
            if (vertices[i].z > farthest) farthest = vertices[i].z;
        }
        /* Inside the frustum and one depth band. Preserve the polygon path's
           projection and commit only after every vertex succeeds. */
        if (farthest <= (int64_t)nearest * 512) {
            ViewProjectedTriangle triangle;
            for (unsigned i = 0; i < 3; ++i) {
                ViewStatus status = project_vertex(view, &vertices[i], nearest, &triangle.vertices[i], cache);
                if (status != VIEW_OK) return status;
            }
            if (!capacity) return VIEW_CAPACITY;
            *out = triangle;
            *count = 1;
            return VIEW_OK;
        }
    }
    return project_polygon(view, vertices, out, capacity, count, cache, any);
}

ViewStatus view_project_triangle(const ViewPrepared *view,''')


def depth_rejection(source):
    source = replace_once(source, 'static int gradient(Gradient *g,', '''static unsigned absolute_coordinate(int value)
{
    return (unsigned)(value < 0 ? -value : value);
}

static unsigned maximum_sample_distance(int vertex, int first, int end)
{
    unsigned a = absolute_coordinate(first * 16 + 8 - vertex);
    unsigned b = absolute_coordinate((end - 1) * 16 + 8 - vertex);
    return a > b ? a : b;
}

static int fully_depth_covered(const RasterSurface *surface, const RasterVertex vertices[3],
                               int x0, int y0, int x1, int y1)
{
    unsigned nearest = vertices[0].depth;
    for (unsigned i = 1; i < 3; ++i)
        if (vertices[i].depth < nearest) nearest = vertices[i].depth;
    /* The exact depth plane on a covered sample is at least the minimum
       vertex depth. Each truncated Q8 gradient differs from the exact
       gradient by less than one Q8 unit per pixel. Starting the plane at
       the raster box origin adds less than one further Q8 unit of error.
       Round that total outward in whole depth units, including samples
       outside the geometric triangle in this enclosing rectangle. */
    unsigned error_q4 = maximum_sample_distance(vertices[0].x, x0, x1) +
                        maximum_sample_distance(vertices[0].y, y0, y1) + 16u;
    unsigned slack = (error_q4 + 4095u) >> 12;
    unsigned threshold = nearest > slack ? nearest - slack : 0;
    for (int y = y0; y < y1; ++y) {
        const uint16_t *depth = surface->depth + y * surface->stride;
        for (int x = x0; x < x1; ++x)
            if (depth[x] > threshold) return 0;
    }
    return 1;
}

static int gradient(Gradient *g,''')
    attributes = '''        attrs[0][i]=mode==RASTER_PERSPECTIVE_16 ? (int32_t)((int64_t)v[i].u*v[i].q/65536) : v[i].u;
        attrs[1][i]=mode==RASTER_PERSPECTIVE_16 ? (int32_t)((int64_t)v[i].v*v[i].q/65536) : v[i].v;
        attrs[2][i]=v[i].q;
'''
    source = replace_once(source, attributes, '')
    return replace_once(source, '    RenderDivisor divisor = render_divisor((uint32_t)area);', '''    if (fully_depth_covered(s, v, x0, y0, x1, y1)) return RASTER_OK;
    if (mode != RASTER_FLAT) {
        for (i = 0; i < 3; ++i) {
''' + ''.join('    ' + line for line in attributes.splitlines(keepends=True)) + '''        }
    }
    RenderDivisor divisor = render_divisor((uint32_t)area);''')


def cached_outcode_view(source):
    source = source.replace('view_outcode(', 'game_render_outcode(')
    source = replace_once(source, 'static unsigned game_render_outcode(', 'unsigned game_render_outcode(')
    start = source.index('ViewStatus game_render_project_triangle(')
    body = source.index('    if (!any) {', start)
    wrapper = source[start:body] + '''    return game_render_project_classified(view, vertices, out, capacity, count, cache, any);
}

'''
    source = source[:start] + '''ViewStatus game_render_project_classified(const ViewPrepared *view, const ViewVertex vertices[3],
                                        ViewProjectedTriangle *out, uint32_t capacity, uint32_t *count,
                                        GameRenderProjectionCache *cache, unsigned any)
{
''' + source[body:]
    at = source.index('ViewStatus view_project_triangle(')
    return source[:at] + wrapper + source[at:]


def cached_outcode_scene(source):
    source = replace_once(source, 'static GameRenderVertex vertex_cache[GAME_RENDER_VERTEX_CACHE_SLOTS];', '''static GameRenderVertex vertex_cache[GAME_RENDER_VERTEX_CACHE_SLOTS];
_Static_assert(WORLD_VERTEX_COUNT <= (UINT32_MAX >> 6), "Vertex tag must reserve six outcode bits");''')
    source = replace_once(source, '        stats->source_triangles++;', '''        unsigned any = 0, common = 63;
        const uint8_t *source_vertices[3];
        stats->source_triangles++;''')
    start = source.index('        flat=(uint8_t)word(raw+12);')
    end = source.index('        started=now(clock);', start)
    material = source[start:end]
    source = source[:start] + source[end:]
    source = replace_once(source, '            if (cached->key != index + 1u) {',
                          '            uint32_t tag = (index + 1u) << 6;\n            if ((cached->key & ~63u) != tag) {')
    source = replace_once(source, '                cached->key = index + 1u;',
                          '                cached->key = tag | game_render_outcode(&view, &output);')
    source = replace_once(source, '            for(k=0;k<4;k++)vertices[j].attributes[k]=signed_word(v+12+k*4);', '''            source_vertices[j] = v;
            unsigned code = cached->key & 63u;
            any |= code;
            common &= code;
        }
        if (common) {
            stats->transform_ticks+=now(clock)-started;
            stats->empty++;
            progress(hooks);
            continue;
        }
''' + material + '''        for (j = 0; j < 3; ++j) {
            const uint8_t *v = source_vertices[j];
            for(k=0;k<4;k++)vertices[j].attributes[k]=signed_word(v+12+k*4);''')
    return replace_once(source, 'game_render_project_triangle(&view,vertices,projected,VIEW_TRIANGLE_CAPACITY,&count,&projection_cache)',
                        'game_render_project_classified(&view,vertices,projected,VIEW_TRIANGLE_CAPACITY,&count,&projection_cache,any)')


def raster_edge_walk(source):
    source = replace_once(source, 'static int wide_valid(', '''typedef struct {
    int32_t limit, step;
    uint32_t remainder, remainder_step, divisor;
    int left;
} RasterEdgeWalk;

static int32_t floor_divide(int32_t numerator, int32_t denominator, uint32_t *remainder)
{
    int32_t quotient = numerator / denominator;
    int32_t rest = numerator - quotient * denominator;
    if (rest < 0) { --quotient; rest += denominator; }
    *remainder = (uint32_t)rest;
    return quotient;
}

static RasterEdgeWalk edge_walk(int32_t value, int32_t dx, int32_t dy)
{
    if (!dx) return (RasterEdgeWalk){.limit = value, .step = dy};
    int left = dx > 0;
    int32_t divisor = left ? dx : -dx;
    /* Each biased edge tests value + dx*x >= 0. Walk the exact first
       included sample or the first excluded sample in the next row. */
    int32_t numerator = left ? -value + divisor - 1 : value;
    RasterEdgeWalk walk = {.divisor = (uint32_t)divisor, .left = left};
    walk.limit = floor_divide(numerator, divisor, &walk.remainder) + !left;
    walk.step = floor_divide(left ? -dy : dy, divisor, &walk.remainder_step);
    return walk;
}

static void walked_span(RasterEdgeWalk edges[3], int *left, int *right)
{
    for (unsigned i = 0; i < 3; ++i) {
        RasterEdgeWalk *edge = &edges[i];
        if (!edge->divisor) {
            if (edge->limit < 0) *right = *left;
        } else if (edge->left) {
            if (edge->limit > *left) *left = edge->limit;
        } else if (edge->limit < *right) *right = edge->limit;
        edge->limit += edge->step;
        if (edge->divisor) {
            edge->remainder += edge->remainder_step;
            if (edge->remainder >= edge->divisor) {
                edge->remainder -= edge->divisor;
                ++edge->limit;
            }
        }
    }
    if (*left >= *right) *left = *right = 0;
}

static int wide_valid(''')
    source = replace_once(source, '    for(y=y0;y<y1;y++) {\n        int left=x0,right=x1;', '''    RasterEdgeWalk walk[3];
    int use_walk = x1 - x0 >= 12 && y1 - y0 >= 6;
    if (use_walk) for (i = 0; i < 3; ++i) walk[i] = edge_walk(e[i], ex[i], ey[i]);
    for(y=y0;y<y1;y++) {
        int left=x0,right=x1;''')
    old = '''        while(left<right && (le[0]|le[1]|le[2])<0) {for(i=0;i<3;i++)le[i]+=ex[i];left++;}
        for(i=0;i<3;i++)re[i]=e[i]+ex[i]*(right-x0-1);
        while(right>left && (re[0]|re[1]|re[2])<0) {for(i=0;i<3;i++)re[i]-=ex[i];right--;}'''
    return replace_once(source, old, '''        if (use_walk) {
            left = 0;
            right = x1 - x0;
            walked_span(walk, &left, &right);
            left += x0;
            right += x0;
        } else {
''' + ''.join('    ' + line + '\n' for line in old.splitlines()) + '''        }''')


def frustum_support_bvh(source):
    source = replace_once(source, '#include "culling.h"', '#include "frustum_support.h"')
    source = replace_once(source, """    stack[top++]=0;
    while(top) {""", """    CullAabb root;
    RenderFrustumSupport support;
    bounds(b->data + 64, &root);
    int use_support = render_frustum_support_prepare(&prepared, &view->camera, &root, &support);
    stack[top++]=0;
    while(top) {""")
    return replace_once(source, 'cull_test_aabb(&prepared,&box)==CULL_OUTSIDE',
                        """(use_support ? render_frustum_support_outside(&support, &box) :
                          cull_test_aabb(&prepared,&box)==CULL_OUTSIDE)""")


def compact_bvh_layout(source):
    source = replace_once(source, 'static int32_t signed_word', """#if GAME_BVH_COMPACT
#define BVH_NODE_BYTES 28u
#define BVH_INDEX_BYTES 2u
#define BVH_MAGIC 0x42564832u
#define BVH_MAGIC_V3 0x42564833u
#define BVH_VERSION 2u
#define BVH_LEAF 0x8000u
static uint32_t bvh_index(const uint8_t *p)
{
#ifdef __sh__
    return *(const uint16_t *)p;
#else
    return (uint32_t)p[0] << 8 | p[1];
#endif
}
#else
#define BVH_NODE_BYTES 32u
#define BVH_INDEX_BYTES 4u
#define BVH_MAGIC 0x42564831u
#define BVH_VERSION 1u
#define BVH_LEAF 0x80000000u
#define bvh_index word
#endif

static int32_t signed_word""")
    source = replace_once(
        source,
        '    if(!data || !scene || !out || bytes<64 || ((uintptr_t)data&3) || word(data)!=0x42564831 || word(data+4)!=1 || word(data+8)!=bytes)return 0;\n'
        '    b.data=data;b.bytes=bytes;b.faces=word(data+12);b.nodes=word(data+16);b.index_offset=word(data+28);b.depth=word(data+32);\n'
        '    if(b.faces!=scene->triangles || b.nodes!=WORLD_BVH_NODE_COUNT || b.depth!=WORLD_BVH_DEPTH || word(data+20)!=b.faces || word(data+24)!=64 ||\n'
        '       b.index_offset!=64+b.nodes*32 || bytes!=b.index_offset+b.faces*4 || !word(data+36) || word(data+36)>64)return 0;\n'
        '    for(i=40;i<64;i+=4)if(word(data+i))return 0;',
        '''    if(!data || !scene || !out || bytes<64 || ((uintptr_t)data&3) || word(data+8)!=bytes)return 0;
    uint32_t magic=word(data),ver=word(data+4);
#if GAME_BVH_COMPACT
    int is_bvh3=(magic==BVH_MAGIC_V3);
    if(is_bvh3 ? (ver!=3u && ver!=2u) : (magic!=BVH_MAGIC || ver!=BVH_VERSION))return 0;
#else
    const int is_bvh3=0;
    if(magic!=BVH_MAGIC || ver!=BVH_VERSION)return 0;
#endif
    b.data=data;b.bytes=bytes;b.faces=word(data+12);b.nodes=word(data+16);b.index_offset=word(data+28);b.depth=word(data+32);
    if(b.faces!=scene->triangles || b.nodes!=WORLD_BVH_NODE_COUNT || b.depth!=WORLD_BVH_DEPTH || word(data+20)!=b.faces || word(data+24)!=64 ||
       b.index_offset!=64+b.nodes*BVH_NODE_BYTES)return 0;
    uint32_t indices_end=b.index_offset+b.faces*BVH_INDEX_BYTES;
    uint32_t max_leaf=is_bvh3 ? (word(data+52) ? word(data+52) : 64u) : word(data+36);
    if(!max_leaf || max_leaf>64u)return 0;
    if(is_bvh3) {
        if(bytes<indices_end)return 0;
        uint32_t cone_off=word(data+36);
        uint32_t node_pvs_off=word(data+40);
        uint32_t cluster_pvs_off=word(data+44);
        uint32_t cluster_count=word(data+48);
        if(cone_off && ((cone_off&3u) || cone_off<indices_end || cone_off>bytes || b.nodes>((bytes-cone_off)>>2)))return 0;
        if((node_pvs_off!=0)!=(cluster_pvs_off!=0) || (node_pvs_off!=0)!=(cluster_count!=0))return 0;
        if(node_pvs_off && ((node_pvs_off&3u) || node_pvs_off<indices_end || node_pvs_off>bytes || b.nodes>((bytes-node_pvs_off)>>3)))return 0;
        if(cluster_pvs_off && ((cluster_pvs_off&3u) || cluster_pvs_off<indices_end || cluster_pvs_off>bytes || cluster_count>((bytes-cluster_pvs_off)>>3)))return 0;
    } else {
        if(bytes!=indices_end)return 0;
        for(i=40;i<64;i+=4)if(word(data+i))return 0;
    }''',
    )
    for old, new, count in (
        ('count>word(data+36)', 'count>max_leaf', 1),
        ('node*32', 'node*BVH_NODE_BYTES', 2),
        ('bounds(data+64+a*32', 'bounds(data+64+a*BVH_NODE_BYTES', 1),
        ('bounds(data+64+c*32', 'bounds(data+64+c*BVH_NODE_BYTES', 1),
        ('a=word(raw+24);c=word(raw+28);', 'a=bvh_index(raw+24);c=bvh_index(raw+24+BVH_INDEX_BYTES);', 2),
        ('if(c&0x80000000u)', 'if(c&BVH_LEAF)', 2),
        ('c&0x7fffffffu', 'c&(BVH_LEAF-1u)', 2),
        ('word(data+b.index_offset+(a+j)*4)', 'bvh_index(data+b.index_offset+(a+j)*BVH_INDEX_BYTES)', 1),
        ('word(b->data+b->index_offset+(a+j)*4)', 'bvh_index(b->data+b->index_offset+(a+j)*BVH_INDEX_BYTES)', 1),
    ):
        if source.count(old) != count:
            raise ValueError(f"Hierarchy integration context mismatch: {old}")
        source = source.replace(old, new)
    return source


def inherited_frustum_planes(source):
    first = source.index('int world_bvh_select(')
    prefix, selection = source[:first], source[first:]
    leaf = 'BVH_LEAF' if '#define BVH_LEAF ' in prefix else '0x80000000u'
    child_offset = '24+BVH_INDEX_BYTES' if leaf == 'BVH_LEAF' else '28'
    read_child = 'bvh_index' if leaf == 'BVH_LEAF' else 'word'
    selection = replace_once(selection, 'uint32_t stack[WORLD_BVH_DEPTH+1];',
                             'struct {uint32_t node; unsigned planes;} stack[WORLD_BVH_DEPTH+1];')
    start = selection.index('    stack[top++]=0;')
    end = selection.index('        if(c&', start)
    selection = selection[:start] + f'''    stack[top].node = 0;
    stack[top++].planes = RENDER_FRUSTUM_PLANES;
    while(top) {{
        --top;
        unsigned node = stack[top].node, planes = stack[top].planes;
        const uint8_t *raw = b->data+64+node*{'BVH_NODE_BYTES' if leaf == 'BVH_LEAF' else '32'};
        uint32_t c = {read_child}(raw+{child_offset});
        stats->tested++;
        if (planes) {{
            CullAabb box;
            bounds(raw, &box);
            if (use_support) planes = render_frustum_support_mask(&support, &box, planes, !(c & {leaf}));
            else if (cull_test_aabb(&prepared, &box) == CULL_OUTSIDE) planes = RENDER_FRUSTUM_OUTSIDE;
            if (planes == RENDER_FRUSTUM_OUTSIDE) {{
                stats->rejected++;
                progress(hooks);
                continue;
            }}
        }}
        uint32_t a = {read_child}(raw+24);
''' + selection[end:]
    selection = replace_once(selection, 'stack[top++]=c;stack[top++]=a;', '''stack[top].node = c;
            stack[top++].planes = planes;
            stack[top].node = a;
            stack[top++].planes = planes;''')
    return prefix + selection


def shared_world_positions(source):
    source = replace_once(
        source,
        'word(data)!=0x574c4435 || word(data+4)!=1 ||',
        '(word(data)!=0x574c4436 && word(data)!=0x574c4439) || (word(data+4)!=1 && !(word(data)==0x574c4439 && word(data+4)==2)) ||',
    )
    source = replace_once(source, '    if(s.vertices!=WORLD_VERTEX_COUNT', '''    uint32_t magic = word(data);
    int is_wld9 = magic == 0x574c4439u;
    uint32_t positions = is_wld9 ? s.vertices : word(data + 56);
    if (is_wld9 && word(data + 56) && word(data + 56) != s.vertices) return 0;
    if (!positions || positions > s.vertices || positions > 65536 || s.vertices > 65536 || word(data + 60)) return 0;
    if(s.vertices!=WORLD_VERTEX_COUNT''')
    source = replace_once(source, 's.vertex_offset!=64 || s.triangle_offset!=64+s.vertices*28',
                          '(is_wld9 ? (s.vertex_offset!=0 || s.triangle_offset!=64+positions*12) : (s.vertex_offset!=64+positions*12 || s.triangle_offset!=s.vertex_offset+s.vertices*16))')
    source = replace_once(source, '''        for(j=0;j<3;j++)if(word(t+j*4)>=s.vertices)return 0;
        if(word(t+12)>=s.palette)return 0;''', '''        if (is_wld9) {
            for (j = 0; j < 3; ++j) {
                unsigned position = ((unsigned)t[j * 2] << 8) | t[j * 2 + 1];
                if (position >= positions) return 0;
            }
            if (t[6] >= s.palette) return 0;
        } else {
            for (j = 0; j < 3; ++j) {
                uint32_t reference = word(t + j * 4);
                if ((reference & 65535u) >= s.vertices || (reference >> 16) >= positions) return 0;
            }
            if (word(t + 12) >= s.palette) return 0;
        }''')
    source = replace_once(source, '            unsigned index=word(raw+j*4);const uint8_t *v=s->data+s->vertex_offset+index*28;', '''            uint32_t reference = word(raw + j * 4);
            unsigned position = reference >> 16;
            const uint8_t *v = s->data + s->vertex_offset + (reference & 65535u) * 16;''')
    source = replace_once(source, 'game_render_vertex_slot(vertex_cache, index)',
                          'game_render_vertex_slot(vertex_cache, position)')
    source = replace_once(source, 'uint32_t tag = (index + 1u) << 6;', 'uint32_t tag = (position + 1u) << 6;')
    source = replace_once(source, '''                input.x = signed_word(v);
                input.y = signed_word(v + 4);
                input.z = signed_word(v + 8);''', '''                const uint8_t *xyz = s->data + 64 + position * 12;
                input.x = signed_word(xyz);
                input.y = signed_word(xyz + 4);
                input.z = signed_word(xyz + 8);''')
    return replace_once(source, 'signed_word(v+12+k*4)', 'signed_word(v+k*4)')


def shared_bvh_positions(source):
    return replace_once(source, '        unsigned index=word(triangle+i*4);const uint8_t *v=s->data+s->vertex_offset+index*28;',
                        '''        unsigned position = s->vertex_offset ? (word(triangle + i * 4) >> 16) : (((unsigned)triangle[i * 2] << 8) | triangle[i * 2 + 1]);
        const uint8_t *v = s->data + 64 + position * 12;''')


def gameplay_scene(source):
    source = replace_once(source, '#include "bvh.h"', """#include "bvh.h"
const uint8_t *world_bvh_mask(void);""")
    source = replace_once(source, '    if(!s || !color || !depth || !stats || !width',
                          """    /* The match renderer has no profiling consumer. Keep counters local
       and pass no raster counters so the compiler can remove their updates. */
    WorldStats discarded = {0};
    stats = &discarded;
    clock = 0;
    if(!s || !color || !depth || !width""")
    if '&stats->raster' not in source:
        raise ValueError('Missing scene raster counters')
    source = source.replace('&stats->raster', '0')
    source = replace_once(source, '    for(i=0;i<s->triangles;i++) {\n        ViewVertex',
                          """    const uint8_t *face_mask = bvh ? world_bvh_mask() : 0;
    for(i=0;i<s->triangles;i++) {
        ViewVertex""")
    source = replace_once(
        source, '        if(bvh && !world_bvh_selected(i)){stats->empty++;stats->culled++;if(!(i&31))progress(hooks);continue;}',
        """        if (face_mask) {
            unsigned selected = face_mask[i >> 3];
            if (!(selected & (1u << (i & 7)))) {
                if (!(i & 31u)) progress(hooks);
                /* Skip a whole empty byte without changing source order or
                   crossing the next input/audio service boundary. */
                if (!selected) i |= 7u;
                continue;
            }
        }""",
    )
    return replace_once(source,
                        '    for(i=0;i<width*height;i++){if(depth[i]!=65535)stats->unique++;if(!(i&255))progress(hooks);}',
                        '    progress(hooks);')


def gameplay_raster(source):
    source = replace_once(source, '    if(stats) stats->submitted++;',
                          '    stats = 0;\n    if(stats) stats->submitted++;')
    source = replace_once(source, '    int64_t dx=render_gradient_divide(', '''    if (av == bv && av == cv) {
        *g = (Gradient){.start = av};
        return 1;
    }
    int64_t dx=render_gradient_divide(''')
    return replace_once(source, '    x0=floor16(x0);x1=ceil16(x1);y0=floor16(y0);y1=ceil16(y1);', '''    /* A center must be between the inclusive projected extrema.
       Keep the original raster origin for every surviving gradient. */
    if (floor16(x0 + 7) >= floor16(x1 + 8) ||
        floor16(y0 + 7) >= floor16(y1 + 8)) return RASTER_OK;
    x0=floor16(x0);x1=ceil16(x1);y0=floor16(y0);y1=ceil16(y1);''')


def gameplay_bvh(source):
    return source + '\nconst uint8_t *world_bvh_mask(void) { return selected; }\n'


def cached_depth_scene(source):
    source = replace_once(source, 'const uint8_t *world_bvh_mask(void);', '''const uint8_t *world_bvh_mask(void);

static int cached_triangle(const GameRenderProjectionCache *cache, const ViewVertex vertices[3],
                           RasterVertex screen[3])
{
    int32_t near = vertices[0].z, far = near;
    for (unsigned i = 0; i < 3; ++i) {
        const ViewVertex *vertex = &vertices[i];
        const GameRenderProjection *entry = &cache->entries[game_render_projection_index(vertex)];
        if (entry->z != vertex->z || entry->x != vertex->x || entry->y != vertex->y) return 0;
        screen[i].x = entry->screen_x;
        screen[i].y = entry->screen_y;
        screen[i].depth = entry->depth;
        if (vertex->z < near) near = vertex->z;
        if (vertex->z > far) far = vertex->z;
    }
    /* The ordinary projection path leaves these three corners unsplit. */
    return far <= (int64_t)near * 512;
}''')
    return replace_once(source, '        flat=(uint8_t)word(raw+12);', '''        if (!any) {
            RasterVertex screen[3];
            if (cached_triangle(&projection_cache, vertices, screen) &&
                game_render_cached_depth_covered(&surface, screen)) {
                progress(hooks);
                continue;
            }
        }
        flat=(uint8_t)word(raw+12);''')


def cached_depth_raster(source):
    return source + '''
int game_render_cached_depth_covered(const RasterSurface *surface, const RasterVertex v[3])
{
    int x0 = v[0].x, x1 = x0, y0 = v[0].y, y1 = y0;
    for (unsigned i = 1; i < 3; ++i) {
        if (v[i].x < x0) x0 = v[i].x;
        if (v[i].x > x1) x1 = v[i].x;
        if (v[i].y < y0) y0 = v[i].y;
        if (v[i].y > y1) y1 = v[i].y;
    }
    x0 = floor16(x0); x1 = ceil16(x1);
    y0 = floor16(y0); y1 = ceil16(y1);
    if (x0 < surface->clip_x0) x0 = surface->clip_x0;
    if (y0 < surface->clip_y0) y0 = surface->clip_y0;
    if (x1 > surface->clip_x1) x1 = surface->clip_x1;
    if (y1 > surface->clip_y1) y1 = surface->clip_y1;
    if (x0 >= x1 || y0 >= y1) return 1;
    return fully_depth_covered(surface, v, x0, y0, x1, y1);
}
'''


def reuse_cached_triangle(source):
    source = replace_once(source, '#include "scene.h"', '#include "scene.h"\n#include "divide.h"')
    source = replace_once(source, 'static int cached_triangle(', 'static int32_t cached_triangle(')
    source = replace_once(source, '    return far <= (int64_t)near * 512;',
                          '    return far <= (int64_t)near * 512 ? near : 0;')
    source = replace_once(source, '''        if (!any) {
            RasterVertex screen[3];
            if (cached_triangle(&projection_cache, vertices, screen) &&
                game_render_cached_depth_covered(&surface, screen)) {
                progress(hooks);
                continue;
            }
        }
''', '''        RasterVertex screen[3];
        int32_t cached_near = any ? 0 : cached_triangle(&projection_cache, vertices, screen);
        if (cached_near && game_render_cached_depth_covered(&surface, screen)) {
            progress(hooks);
            continue;
        }
''')
    start = source.index('        for (j = 0; j < 3; ++j) {\n            const uint8_t *v = source_vertices[j];')
    end = source.index('        stats->projected+=count;', start)
    original = source[start:end]
    source = source[:start] + '''        if (cached_near) {
            /* The cache holds exact screen positions and depth. Only the
               chart coordinates and the triangle-relative reciprocal vary. */
            for (j = 0; j < 3; ++j) {
                screen[j].u = chart && j == 1 ? (int32_t)texture.width * 65536 : 0;
                screen[j].v = chart && j == 2 ? (int32_t)texture.height * 65536 : 0;
                screen[j].q = chart && vertices[j].z != cached_near ?
                    (int32_t)divide_positive((int64_t)cached_near * 1048576, vertices[j].z) : 1048576;
            }
            count = 1;
        } else {
''' + ''.join('    ' + line for line in original.splitlines(keepends=True)) + '''        }
''' + source[end:]
    return replace_once(source, '''            RasterVertex triangle[3];RasterStatus result;
            for(k=0;k<3;k++){triangle[k]=projected[j].vertices[k].raster;if(!chart)triangle[k].u=triangle[k].v=0;}
''', '''            RasterVertex projected_raster[3];
            const RasterVertex *triangle = screen;
            RasterStatus result;
            if (!cached_near) {
                for (k = 0; k < 3; ++k) {
                    projected_raster[k] = projected[j].vertices[k].raster;
                    if (!chart) projected_raster[k].u = projected_raster[k].v = 0;
                }
                triangle = projected_raster;
            }
''')


def grouped_depth_scene(source):
    source = replace_once(source, '#include "scene-config.h"', '''#include "scene-config.h"
#include "group_depth.h"

_Static_assert(GAME_WORLD_GROUP_FACES == 8, "One group must match one visibility byte");''')
    source = replace_once(source, 'int world_open(', '''static int32_t group_coordinate(const uint8_t *p)
{
    unsigned value = (unsigned)p[0] << 8 | p[1];
    return (int32_t)(value ^ 32768u) - 32768;
}

static void read_group(const uint8_t *raw, int32_t step, CullAabb *box)
{
    if (step) {
        for (unsigned axis = 0; axis < 3; ++axis) {
            box->min[axis] = group_coordinate(raw + 2 * axis) * step;
            box->max[axis] = group_coordinate(raw + 6 + 2 * axis) * step;
        }
    } else {
        for (unsigned axis = 0; axis < 3; ++axis) {
            box->min[axis] = signed_word(raw + 4 * axis);
            box->max[axis] = signed_word(raw + 12 + 4 * axis);
        }
    }
}

int world_open(''')
    source = replace_once(source, '(word(data)!=0x574c4436 && word(data)!=0x574c4439) || ', '')
    source = replace_once(
        source,
        '''    uint32_t magic = word(data);
    int is_wld9 = magic == 0x574c4439u;
    uint32_t positions = is_wld9 ? s.vertices : word(data + 56);''',
        '''    uint32_t magic = word(data);
    int is_wld9 = magic == 0x574c4439u;
    uint32_t positions = is_wld9 ? s.vertices : word(data + 56);
    uint32_t groups = word(data + 60);
    int packed_groups = magic == 0x574c4438u || (is_wld9 && groups != 0);
    if ((magic != 0x574c4436u && magic != 0x574c4437u && magic != 0x574c4438u && !is_wld9) ||
        (!is_wld9 && (magic != 0x574c4436u) != (groups != 0))) return 0;''',
    )
    source = replace_once(source, 's.vertices > 65536 || word(data + 60)', 's.vertices > 65536')
    source = replace_once(source, 's.palette_offset!=s.camera_offset+s.cameras*48 || s.palette_offset+s.palette*2!=bytes)return 0;',
                          '''s.palette_offset!=s.camera_offset+s.cameras*48)return 0;
    uint32_t palette_end = s.palette_offset + s.palette * 2;
    unsigned group_stride = packed_groups ? 12 : 24;
    int32_t group_step = 0;
    if (groups) {
        uint32_t count = (s.triangles + GAME_WORLD_GROUP_FACES - 1) / GAME_WORLD_GROUP_FACES;
        unsigned header = packed_groups ? 4 : 0;
        if (groups != ((palette_end + 3) & ~3u) || groups > bytes ||
            bytes - groups != header + count * group_stride) return 0;
        for (i = palette_end; i < groups; ++i) if (data[i]) return 0;
        if (packed_groups) {
            unsigned shift = word(data + groups);
            if (shift > 14) return 0;
            group_step = INT32_C(1) << shift;
            groups += header;
        }
    } else if (palette_end != bytes) return 0;
    CullAabb group = {{0}, {0}};''')
    source = replace_once(source, '        const uint8_t *t=data+s.triangle_offset+i*16;', '''        if (groups && !(i & (GAME_WORLD_GROUP_FACES - 1))) {
            read_group(data + groups + (i / GAME_WORLD_GROUP_FACES) * group_stride, group_step, &group);
            for (unsigned axis = 0; axis < 3; ++axis)
                if (group.min[axis] < -GAME_RENDER_GROUP_LIMIT || group.max[axis] > GAME_RENDER_GROUP_LIMIT ||
                    group.min[axis] > group.max[axis]) return 0;
        }
        const uint8_t *t=data+s.triangle_offset+i*16;''')
    source = replace_once(source, '''            for (j = 0; j < 3; ++j) {
                unsigned position = ((unsigned)t[j * 2] << 8) | t[j * 2 + 1];
                if (position >= positions) return 0;
            }''', '''            for (j = 0; j < 3; ++j) {
                unsigned position = ((unsigned)t[j * 2] << 8) | t[j * 2 + 1];
                if (position >= positions) return 0;
                if (groups) {
                    const uint8_t *xyz = data + 64 + position * 12;
                    for (unsigned axis = 0; axis < 3; ++axis) {
                        int32_t point = signed_word(xyz + 4 * axis);
                        if (point < group.min[axis] || point > group.max[axis]) return 0;
                    }
                }
            }''')
    source = replace_once(source, '                if ((reference & 65535u) >= s.vertices || (reference >> 16) >= positions) return 0;',
                          '''                unsigned position = reference >> 16;
                if ((reference & 65535u) >= s.vertices || position >= positions) return 0;
                if (groups) {
                    const uint8_t *xyz = data + 64 + position * 12;
                    for (unsigned axis = 0; axis < 3; ++axis) {
                        int32_t point = signed_word(xyz + 4 * axis);
                        if (point < group.min[axis] || point > group.max[axis]) return 0;
                    }
                }''')
    source = replace_once(source, '    const uint8_t *face_mask = bvh ? world_bvh_mask() : 0;',
                          '''    const uint8_t *face_mask = bvh ? world_bvh_mask() : 0;
    unsigned group_offset = word(s->data + 60);
    for (unsigned axis = 0; axis < 3; ++axis)
        if (camera.position[axis] < -GAME_RENDER_GROUP_LIMIT || camera.position[axis] > GAME_RENDER_GROUP_LIMIT)
            group_offset = 0;
    unsigned group_stride = 24;
    int32_t group_step = 0;
    if (group_offset && (word(s->data) == 0x574c4438 || word(s->data) == 0x574c4439)) {
        group_stride = 12;
        group_step = INT32_C(1) << word(s->data + group_offset);
        group_offset += 4;
    }''')
    return replace_once(source, '        if (face_mask) {', '''        if (group_offset && !(i & (GAME_WORLD_GROUP_FACES - 1)) &&
            (!face_mask || face_mask[i >> 3])) {
            CullAabb box;
            read_group(s->data + group_offset + (i / GAME_WORLD_GROUP_FACES) * group_stride, group_step, &box);
            if (game_group_depth_hidden(&view, &surface, &box)) {
                progress(hooks);
                i |= GAME_WORLD_GROUP_FACES - 1;
                continue;
            }
        }
        if (face_mask) {''')


def reuse_clip_planes(source):
    # Preserve the frozen clipper's cyclic vertex order when a plane is already satisfied.
    old="""static ViewStatus precise_plane(const ViewPrepared *view,const ClipPolygon *input,unsigned plane,ClipPolygon *output)
{
    unsigned i,j;ViewStatus status;output->count=0;
    const ClipVertex *a = &input->vertices[0];
    int64_t first_distance = clip_distance(view, a, plane);
    int64_t da = first_distance;
    for(i=0;i<input->count;i++) {
        unsigned next = i + 1 == input->count ? 0 : i + 1;
        const ClipVertex *b = &input->vertices[next];
        int64_t db = next ? clip_distance(view, b, plane) : first_distance;"""
    new="""static unsigned next_clip_vertex(const ClipPolygon *polygon, unsigned index)
{
    return index + 1 == polygon->count ? 0 : index + 1;
}

static ViewStatus precise_plane(const ViewPrepared *view,const ClipPolygon *input,unsigned plane,ClipPolygon *output,
                                unsigned start,const int64_t distances[VIEW_POLYGON_CAPACITY])
{
    unsigned i,j;ViewStatus status;output->count=0;
    const ClipVertex *a = &input->vertices[start];
    int64_t da = distances[start];
    for(i=0;i<input->count;i++) {
        start = next_clip_vertex(input, start);
        const ClipVertex *b = &input->vertices[start];
        int64_t db = distances[start];"""
    source = replace_once(source,old,new)
    old="""    for(plane=0;plane<6;plane++) {
        status=precise_plane(view,input,plane,output);if(status!=VIEW_OK)return status;
        if(output->count<3){out->count=0;return VIEW_EMPTY;}
        ClipPolygon *swap = input;
        input = output;
        output = swap;
    }
    result.count=0;
    for(i=0;i<input->count;i++) {
        ViewVertex v;int32_t values[7];int64_t x,y;
        for(j=0;j<7;j++){int64_t value=rounded_shift(input->vertices[i].values[j],8);if(value<INT32_MIN || value>INT32_MAX)return VIEW_RANGE;values[j]=(int32_t)value;}"""
    new="""    unsigned start = 0;
    for(plane=0;plane<6;plane++) {
        int64_t distances[VIEW_POLYGON_CAPACITY];
        unsigned outside = 0;
        for (i = 0; i < input->count; ++i) {
            distances[i] = clip_distance(view, &input->vertices[i], plane);
            outside += distances[i] < 0;
        }
        /* Each pass starts with the next vertex. Preserve that order for the
           fan triangulator even when the plane needs no intersection. The
           first pass still handles any duplicate input vertices. */
        if (plane && !outside) {
            start = next_clip_vertex(input, start);
            continue;
        }
        if (outside == input->count) {out->count=0; return VIEW_EMPTY;}
        status=precise_plane(view,input,plane,output,start,distances);if(status!=VIEW_OK)return status;
        if(output->count<3){out->count=0;return VIEW_EMPTY;}
        ClipPolygon *swap = input;
        input = output;
        output = swap;
        start = 0;
    }
    result.count=0;
    for(i=0;i<input->count;i++,start=next_clip_vertex(input,start)) {
        ViewVertex v;int32_t values[7];int64_t x,y;
        for(j=0;j<7;j++){int64_t value=rounded_shift(input->vertices[start].values[j],8);if(value<INT32_MIN || value>INT32_MAX)return VIEW_RANGE;values[j]=(int32_t)value;}"""
    return replace_once(source,old,new)

def reuse_project_outcodes(source):
    # Only the classified single-band path can reuse the existing inside proof.
    source = replace_once(source,'                                 GameRenderProjectionCache *cache)\n{\n    if (!valid(view)',
                   '                                 GameRenderProjectionCache *cache, int known_inside)\n{\n    if (!valid(view)')
    source = replace_once(source,'        if (game_render_outcode(view, vertex))','        if (!known_inside && game_render_outcode(view, vertex))')
    for a,b in (('nearest_z, out, 0);','nearest_z, out, 0, 0);'),
                ('min, &projected[j], cache);','min, &projected[j], cache, 0);'),
                ('nearest, &triangle.vertices[i], cache);','nearest, &triangle.vertices[i], cache, 1);')):
        source = replace_once(source,a,b)
    return source



ORDERING_INCLUDE = '#define GAME_RENDER_ORDERING_INTERNAL\n#include "ordering.h"'


def split_geometry_projection(source):
    first = source.index('static ViewStatus project_vertex(')
    geometry = source.index('    GameRenderProjection *entry = 0;', first)
    attributes = source.index('    result.raster.u = vertex->attributes[0];', geometry)
    prefix = source[first:geometry]
    body = replace_once(source[geometry:attributes], '    ViewProjectedVertex result;\n', '')
    body = body.replace('result.raster.', 'out->')
    return source[:first] + '''static ViewStatus project_geometry(const ViewPrepared *view, const ViewVertex *vertex,
                                   RasterVertex *out, GameRenderProjectionCache *cache,
                                   int known_inside)
{
''' + body + '''    return VIEW_OK;
}

/* World callers already classified all vertices and prepared the view. */
ViewStatus game_render_project_geometry(const ViewPrepared *view, const ViewVertex vertices[3],
                                       RasterVertex out[3], GameRenderProjectionCache *cache,
                                       int32_t *nearest)
{
    int32_t near = vertices[0].z, far = near;
    for (unsigned i = 1; i < 3; ++i) {
        if (vertices[i].z < near) near = vertices[i].z;
        if (vertices[i].z > far) far = vertices[i].z;
    }
    if (far > (int64_t)near * 512) return VIEW_EMPTY;
    for (unsigned i = 0; i < 3; ++i) {
        ViewStatus status = project_geometry(view, &vertices[i], &out[i], cache, 1);
        if (status != VIEW_OK) return status;
    }
    *nearest = near;
    return VIEW_OK;
}

''' + prefix + '''    ViewProjectedVertex result;
    ViewStatus status = project_geometry(view, vertex, &result.raster, cache, known_inside);
    if (status != VIEW_OK) return status;
''' + source[attributes:]


def reject_before_texture_scene(source):
    source = replace_once(source, '#include "scene.h"', '#include "scene.h"\n#include "divide.h"')
    first = source.index('static int cached_triangle(')
    last = source.index('\n}\n', first) + 3
    source = source[:first] + '''ViewStatus game_render_project_geometry(const ViewPrepared *view, const ViewVertex vertices[3],
                                       RasterVertex out[3], GameRenderProjectionCache *cache,
                                       int32_t *nearest);
''' + source[last:]
    first = source.index('        if (!any) {\n            RasterVertex screen[3];')
    last = source.index('        flat=(uint8_t)word(raw+12);', first)
    source = source[:first] + '''        RasterVertex screen[3];
        int32_t nearest = 0;
        if (!any) {
            status = game_render_project_geometry(&view, vertices, screen, &projection_cache, &nearest);
            if (status != VIEW_OK && status != VIEW_EMPTY) return 0x100u + status;
            if (nearest && game_render_cached_depth_covered(&surface, screen)) {
                progress(hooks);
                continue;
            }
        }
''' + source[last:]
    first = source.index('        for (j = 0; j < 3; ++j) {\n            const uint8_t *v = source_vertices[j];')
    last = source.index('        stats->projected+=count;', first)
    clipped = source[first:last]
    source = source[:first] + '''        if (nearest) {
            count = 1;
            for (j = 0; j < 3; ++j) {
                screen[j].u = chart && j == 1 ? (int32_t)texture.width * 65536 : 0;
                screen[j].v = chart && j == 2 ? (int32_t)texture.height * 65536 : 0;
                screen[j].q = chart && vertices[j].z != nearest ?
                    (int32_t)divide_positive((int64_t)nearest * 1048576, vertices[j].z) : 1048576;
            }
        } else {
''' + ''.join('    ' + line for line in clipped.splitlines(keepends=True)) + '''        }
''' + source[last:]
    return replace_once(source, '''            RasterVertex triangle[3];RasterStatus result;
            for(k=0;k<3;k++){triangle[k]=projected[j].vertices[k].raster;if(!chart)triangle[k].u=triangle[k].v=0;}
''', '''            RasterVertex projected_raster[3];
            const RasterVertex *triangle = screen;
            RasterStatus result;
            if (!nearest) {
                for (k = 0; k < 3; ++k) {
                    projected_raster[k] = projected[j].vertices[k].raster;
                    if (!chart) projected_raster[k].u = projected_raster[k].v = 0;
                }
                triangle = projected_raster;
            }
''')


def reject_subpixel_raster(source):
    first = source.index('int game_render_cached_depth_covered(')
    body = replace_once(
        source[first:],
        '    x0 = floor16(x0); x1 = ceil16(x1);\n    y0 = floor16(y0); y1 = ceil16(y1);',
        '    /* Tight inclusive pixel-center bounds matching raster_triangle. */\n'
        '    x0 = floor16(x0 + 7); x1 = floor16(x1 + 8);\n'
        '    y0 = floor16(y0 + 7); y1 = floor16(y1 + 8);',
    )
    return source[:first] + body


def batch_world_hooks(source):
    source = replace_once(source, '    GameNearCursor cursor;', '''    /* The BVH still services every visited node. Only coalesce the
       per-face callback, which often repeats several times per triangle. */
    unsigned face_service = 0;
    GameNearCursor cursor;''')
    first = source.index('    for (i = ordered ? game_bvh_near_face')
    last = source.index('    return ordered && cursor.failed', first)
    body = source[first:last]
    body = body.replace('                progress(hooks);\n                continue;', '                continue;')
    body = body.replace('            progress(hooks);\n            continue;', '            continue;')
    body = body.replace('stats->empty++;progress(hooks);continue;', 'stats->empty++;continue;')
    body = replace_once(body, '        stats->source_triangles++;', '''        if (!(face_service++ & 7u)) progress(hooks);
        stats->source_triangles++;''')
    body = replace_once(body, '        stats->raster_ticks+=now(clock)-started;\n        progress(hooks);',
                        '        stats->raster_ticks+=now(clock)-started;')
    return source[:first] + body + source[last:]


def batch_raster_hooks(source):
    start = source.index('    progress(hooks);\n    area=edge(')
    source = source[:start] + source[start:].replace('    progress(hooks);\n    area=edge(', '    area=edge(', 1)
    return replace_once(source, '    progress(hooks);\n    RasterEdgeWalk walk[3];', '    RasterEdgeWalk walk[3];')


def near_first_bvh(source):
    source = replace_once(source, '#include "bvh.h"', '#include "bvh.h"\n' + ORDERING_INCLUDE)
    return source + '\n#include "near_bvh.h"\n'


def near_first_scene(source):
    source = replace_once(source, '#include "scene.h"', '#include "scene.h"\n' + ORDERING_INCLUDE)
    source = replace_once(source, '    if(bvh) {\n        WorldCullStats cull',
                          """    GameNearCursor cursor;
    /* Fast tests the frustum and completed depth in one traversal. */
    int ordered = game_raster_owners && game_bvh_near_begin(&cursor, bvh, &view);
    if (bvh && !ordered) {
        WorldCullStats cull""")
    source = replace_once(source, 'const uint8_t *face_mask = bvh ?', 'const uint8_t *face_mask = bvh && !ordered ?')
    source = replace_once(source, '    for(i=0;i<s->triangles;i++) {', """    for (i = ordered ? game_bvh_near_face(&cursor, bvh, &view, &surface, hooks) : 0;
         i < s->triangles;
         i = ordered ? game_bvh_near_face(&cursor, bvh, &view, &surface, hooks) : i + 1) {""")
    source = replace_once(source, '        for(j=0;j<count;j++) {', """        /* Earlier source faces win depth ties. Fans of each face stay in source order. */
        if (game_raster_owners) game_raster_face = (uint16_t)i;
        for(j=0;j<count;j++) {""")
    if '    unsigned group_offset = word(s->data + 60);' in source:
        source = replace_once(source, '        if (group_offset &&', '        if (!game_raster_owners && group_offset &&')
    source = replace_once(source, '    progress(hooks);\n    return 0;\n}', '    progress(hooks);\n    return ordered && cursor.failed ? 5 : 0;\n}')
    return source + """
int game_render_world(const WorldScene *scene, const ViewCamera *camera,
                      unsigned width, unsigned height, uint8_t *color, uint16_t *depth,
                      const RasterHooks *hooks, const WorldTextures *textures,
                      unsigned mode, const WorldBvh *bvh, uint16_t *owners, unsigned owner_count)
{
    if (owners && (!width || !height || height > owner_count / width ||
                   !scene || scene->triangles > UINT16_MAX)) return 1;
    game_raster_owners = owners;
    int result = world_render(scene, camera, width, height, color, depth, 0, hooks, 0, textures, mode, bvh);
    game_raster_owners = 0;
    return result;
}
"""


def near_first_raster(source):
    source = replace_once(source, '#include "raster.h"', '#include "raster.h"\n' + ORDERING_INCLUDE + """

uint16_t *game_raster_owners;
uint16_t game_raster_face;
uint8_t game_raster_fast_mode;
uint8_t game_render_lod_bias;
int32_t game_render_pvs_cluster = -1;

void game_render_set_fast_mode(int fast)
{
    game_raster_fast_mode = fast ? 1u : 0u;
}

void game_render_set_lod_bias(int bias)
{
    game_render_lod_bias = bias <= 0 ? 0u : (bias >= 3 ? 3u : (uint8_t)bias);
}

void game_render_set_pvs_cluster(int32_t cluster)
{
    game_render_pvs_cluster = cluster;
}

static int fragment_passes(const RasterSurface *surface, const uint16_t *depth, uint16_t sample)
{
    return sample < *depth || (sample == *depth &&
           game_raster_face < game_raster_owners[depth - surface->depth]);
}

static void write_owned_depth(const RasterSurface *surface, uint16_t *depth, uint16_t sample)
{
    *depth = sample;
    game_raster_owners[depth - surface->depth] = game_raster_face;
}
""")
    for name, parameters in (
        ('flat_span', 's, offset, count, z, dz, color, stats'),
        ('texture_span', 's, offset, count, u, v, du, dv, z, dz, texture, stats'),
        ('clamp_span', 's, offset, count, u, v, du, dv, z, dz, texture, stats'),
    ):
        start = source.index('static void ' + name + '(')
        end = source.index('\n}', start) + 2
        span = source[start:end]
        ordered_span = span.replace('void ' + name, 'void ordered_' + name)
        ordered_span = ordered_span.replace('sample<*depth', 'fragment_passes(s, depth, sample)')
        ordered_span = ordered_span.replace('*depth=sample;', 'write_owned_depth(s, depth, sample);')
        source = source[:start] + ordered_span + '\n' + source[start:]
        source = replace_once(source, span, span.replace('\n{\n', f'''\n{{
    if (game_raster_owners) {{
        ordered_{name}({parameters});
        return;
    }}
''', 1))
    source = replace_once(source, '    if(raster_surface_valid(s)!=RASTER_OK) return RASTER_INVALID;\n    for(y=s->clip_y0;',
                          """    if(raster_surface_valid(s)!=RASTER_OK) return RASTER_INVALID;
    if (game_raster_owners) {
        uintptr_t color_address = (uintptr_t)s->color;
        uintptr_t depth_address = (uintptr_t)s->depth;
        int full_surface = !s->clip_x0 && !s->clip_y0 && s->clip_x1 == s->width &&
                           s->clip_y1 == s->height && s->stride == s->width &&
                           s->capacity_pixels == (uint32_t)s->width * s->height;
        /* Clearing disjoint depth to UINT16_MAX invalidates the owners.
           Every valid sample is closer, and the first writer records its owner. */
        if (!full_surface || (color_address <= depth_address ?
            depth_address - color_address < s->capacity_pixels :
            color_address - depth_address < s->capacity_pixels * sizeof *s->depth)) {
            for (unsigned i = 0; i < s->capacity_pixels; ++i) game_raster_owners[i] = UINT16_MAX;
        }
    }
    for(y=s->clip_y0;""")
    source = replace_once(source, '    unsigned threshold = nearest > slack ? nearest - slack : 0;',
                          """    unsigned threshold = nearest > slack ? nearest - slack : 0;
    if (game_raster_owners) {
        if (threshold <= 1) return 0;
        --threshold;
    }""")
    # Keep the geometric 16-pixel UV interval and omit only its rejected prefix.
    source = replace_once(source, '                if(sample_depth(value[3])>=s->depth[offset]) {',
                          '                if(!game_raster_owners && sample_depth(value[3])>=s->depth[offset]) {')
    block = """                length=count<16 ? count : 16;
                if (value[2]<=0) {if(stats)stats->rejected++;return RASTER_RANGE;}
"""
    source = replace_once(source, block, '')
    before = ('                /* The window stays leased' if '/* The window stays leased' in source
              else '                pu=(int32_t)(divide_positive')
    source = replace_once(source, before, """                length = count < 16 ? count : 16;
                int32_t q_end = (int32_t)((int64_t)value[2] + (int64_t)step[2] * (length - 1));
                if (value[2] <= 0 || q_end <= 0) {
                    if (stats) stats->rejected++;
                    return RASTER_RANGE;
                }
                unsigned skip = 0;
                int32_t z = value[3];
                if (game_raster_owners) {
                    while (!fragment_passes(s, s->depth + offset + skip, sample_depth(z))) {
                        if (++skip == length) break;
                        z += step[3];
                    }
                    span.rejected += skip;
                    if (skip == length) goto advance_block;
                }
""" + before)
    source = replace_once(source, """                    int32_t q_end=(int32_t)((int64_t)value[2]+(int64_t)step[2]*(length-1));
                    if (q_end<=0) {if(stats)stats->rejected++;return RASTER_RANGE;}
""", '')
    return replace_once(source, """                sampled_span(s,offset,length,pu,pv,du,dv,value[3],step[3],texture,&span);
                offset+=length;count-=length;""", """                if (skip) {
                    pu = (int32_t)((int64_t)pu + (int64_t)du * skip);
                    pv = (int32_t)((int64_t)pv + (int64_t)dv * skip);
                }
                sampled_span(s, offset + skip, length - skip, pu, pv, du, dv, z, step[3], texture, &span);
advance_block:
                offset+=length;count-=length;""")


def full_span_divisor(source):
    return replace_once(source, """                    du=(eu-pu)/(int32_t)(length-1);
                    dv=(ev-pv)/(int32_t)(length-1);""", """                    if (length == 16) {
                        /* Let the compiler use a constant divisor for full blocks. */
                        du = (eu - pu) / 15;
                        dv = (ev - pv) / 15;
                    } else {
                        du=(eu-pu)/(int32_t)(length-1);
                        dv=(ev-pv)/(int32_t)(length-1);
                    }""")



def packed_clear(source):
    return replace_once(source, '''        unsigned row=y*s->stride;
        for(x=s->clip_x0;x<s->clip_x1;x++) {s->color[row+x]=color;s->depth[row+x]=65535;}
        progress(hooks);''', '''        unsigned first = y * s->stride + s->clip_x0;
        unsigned count = s->clip_x1 - s->clip_x0;
        uint8_t *pixels = s->color + first;
        uint16_t *depth = s->depth + first;
#if defined(__GNUC__)
        uintptr_t pixels_address = (uintptr_t)pixels, depth_address = (uintptr_t)depth;
        if (!((pixels_address | depth_address) & 3u) &&
            (pixels_address <= depth_address ? depth_address - pixels_address >= count :
             pixels_address - depth_address >= 2u * count)) {
            const uint32_t colors = UINT32_C(0x01010101) * color, far_depth = UINT32_MAX;
            for (; count >= 4; count -= 4, pixels += 4, depth += 4) {
                __builtin_memcpy(__builtin_assume_aligned(pixels, 4), &colors, sizeof colors);
                __builtin_memcpy(__builtin_assume_aligned(depth, 4), &far_depth, sizeof far_depth);
                __builtin_memcpy(__builtin_assume_aligned(depth + 2, 4), &far_depth, sizeof far_depth);
            }
        }
#endif
        for (x = 0; x < count; ++x) { pixels[x] = color; depth[x] = UINT16_MAX; }
        progress(hooks);''')


def multiply_expand4(source):
    return replace_once(source,
                        '            uint32_t packed=(uint32_t)input[x]*0x01010101u;',
                        '''            uint32_t packed;
#if defined(__sh__) && defined(__GNUC__)
            /* Use the SH-2 multiplier for the repeated color byte. */
            __asm__("mul.l %1,%2\\n\\tsts macl,%0"
                    : "=r"(packed) : "r"((uint32_t)input[x]), "r"(UINT32_C(0x01010101))
                    : "macl");
#else
            packed = (uint32_t)input[x] * UINT32_C(0x01010101);
#endif''')


def depth_tiles_scene(source):
    source = replace_once(source, '    if (bvh && !ordered) {', '''    if (ordered) {
        cursor.use_depth_tiles = render_depth_tiles_eligible(&surface);
        if (cursor.use_depth_tiles) render_depth_tiles_reset(&cursor.depth_tiles);
    }
    if (bvh && !ordered) {''')
    return '#define GAME_RENDER_DEPTH_TILES 1\n' + source


def compact_view_code(source):
    for signature in ('static ViewStatus clip_plane(', 'static ViewStatus project_polygon(',
                      'ViewStatus view_prepare('):
        replacement = signature.replace('ViewStatus', 'RENDER_VIEW_SIZE ViewStatus', 1)
        source = replace_once(source, '\n' + signature, '\n' + replacement)
    return '''#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
#define RENDER_VIEW_SIZE __attribute__((optimize("Os")))
#else
#define RENDER_VIEW_SIZE
#endif

''' + source


def _ensure_raster_recip(source):
    if '#include "recip_lut.h"' not in source:
        source = replace_once(source, '#include "raster.h"',
                              '#define GAME_RENDER_RECIP_LUT 1\n#define GAME_RENDER_RECIP_PROVIDER 1\n#include "recip_lut.h"\n#include "raster.h"')
    elif '#define GAME_RENDER_RECIP_PROVIDER' not in source:
        source = '#define GAME_RENDER_RECIP_PROVIDER 1\n' + source
    return source


def _fix_wide_valid_div(source):
    old = 'int64_t a=(value[i]+g[i].dx*used)*65536/q0,b=(value[i]+g[i].dx*(used+length-1))*65536/q1;'
    if old in source:
        source = replace_once(
            source, old,
            'int64_t a=game_render_div_i64_u32((value[i]+g[i].dx*used)*65536,(uint32_t)q0),'
            'b=game_render_div_i64_u32((value[i]+g[i].dx*(used+length-1))*65536,(uint32_t)q1);',
        )
    return source


def fast_gradient_raster(source):
    source = _ensure_raster_recip(source)
    source = '#define GAME_RENDER_GRADIENT_RECIP 1\n' + source
    return _fix_wide_valid_div(source)


def fast_gradient_view(source):
    source = replace_once(
        source, '#include "view.h"',
        '#define GAME_RENDER_RECIP_LUT 1\n#define GAME_RENDER_RECIP_EXTERN 1\n#include "recip_lut.h"\n#include "view.h"',
    )
    # Replace fraction_q30 and fraction_q32 with zero-division reciprocal implementations.
    q30_start = source.index('static uint32_t fraction_q30(')
    q30_end = source.index('\n}\n', q30_start) + 3
    source = source[:q30_start] + '''static uint32_t fraction_q30(uint64_t numerator, uint64_t denominator)
{
    return game_render_fraction_q30(numerator, denominator);
}
''' + source[q30_end:]
    q32_start = source.index('static uint64_t fraction_q32(')
    q32_end = source.index('\n}\n', q32_start) + 3
    source = source[:q32_start] + '''static uint64_t fraction_q32(uint64_t numerator, uint64_t denominator)
{
    return game_render_fraction_q32(numerator, denominator);
}
''' + source[q32_end:]
    # Eliminate 64-bit divisions in view_prepare focal lengths.
    source = replace_once(
        source,
        'prepared.focal_x_q16=(uint32_t)(((uint64_t)viewport->width*8u*4294967296u+(uint32_t)frustum->tan_x/2)/(uint32_t)frustum->tan_x);',
        'prepared.focal_x_q16=(uint32_t)game_render_div_i64_u32((int64_t)((uint64_t)viewport->width*8u*4294967296u+(uint32_t)frustum->tan_x/2),(uint32_t)frustum->tan_x);',
    )
    source = replace_once(
        source,
        'prepared.focal_y_q16=(uint32_t)(((uint64_t)viewport->height*8u*4294967296u+(uint32_t)frustum->tan_y/2)/(uint32_t)frustum->tan_y);',
        'prepared.focal_y_q16=(uint32_t)game_render_div_i64_u32((int64_t)((uint64_t)viewport->height*8u*4294967296u+(uint32_t)frustum->tan_y/2),(uint32_t)frustum->tan_y);',
    )
    # Eliminate complement 64-bit division in project_geometry / project_vertex if exact-fractions was applied.
    old_comp = '''            uint64_t remainder = denominator - numerator;
            uint32_t fraction;
            if (!remainder) fraction = 1u << 30;
            else if (remainder <= (UINT64_MAX >> 30)) {
                uint64_t complement = ((remainder << 30) - 1) / denominator + 1;
                fraction = (1u << 30) - (uint32_t)complement;
            } else fraction = fraction_q30(numerator, denominator);'''
    if old_comp in source:
        source = replace_once(source, old_comp, '            uint32_t fraction = fraction_q30(numerator, denominator);')
    old_comp_unindented = old_comp.replace('            ', '        ')
    if old_comp_unindented in source:
        source = replace_once(source, old_comp_unindented, '        uint32_t fraction = fraction_q30(numerator, denominator);')
    # Compute one reciprocal inv_z per projected vertex for rx, ry, and quantized depth.
    for rx_old, ry_old in (
        ('int64_t rx = divide_positive((int64_t)vertex->x * 1048576, vertex->z);',
         'int64_t ry = divide_positive((int64_t)vertex->y * 1048576, vertex->z);'),
        ('int64_t rx = (int64_t)vertex->x * 1048576 / vertex->z;',
         'int64_t ry = (int64_t)vertex->y * 1048576 / vertex->z;'),
    ):
        pair = rx_old + '\n        ' + ry_old
        if pair in source:
            source = replace_once(
                source, pair,
                'GameRenderRecip32 inv_z = game_render_recip32((uint32_t)vertex->z);\n'
                '        int64_t rx = game_render_recip32_div((int64_t)vertex->x * 1048576, inv_z);\n'
                '        int64_t ry = game_render_recip32_div((int64_t)vertex->y * 1048576, inv_z);',
            )
            if 'game_render_quantized_depth(cache->depth_bias, vertex->z,' in source:
                source = replace_once(
                    source,
                    'game_render_quantized_depth(cache->depth_bias, vertex->z,',
                    'game_render_quantized_depth_recip(cache->depth_bias, inv_z,',
                )
            break
    for q_old in (
        'divide_positive((int64_t)nearest_z * 1048576, vertex->z)',
        '(uint64_t)(uint32_t)nearest_z * 1048576u / (uint32_t)vertex->z',
    ):
        if q_old in source:
            source = replace_once(
                source, q_old,
                'game_render_div_i64_u32((int64_t)nearest_z * 1048576, (uint32_t)vertex->z)',
            )
            break
    return source


def fast_gradient_scene(source):
    source = replace_once(
        source, '#include "scene.h"',
        '#define GAME_RENDER_RECIP_LUT 1\n#define GAME_RENDER_RECIP_EXTERN 1\n#include "recip_lut.h"\n#include "scene.h"',
    )
    for var in ('nearest', 'cached_near'):
        old = f'divide_positive((int64_t){var} * 1048576, vertices[j].z)'
        if old in source:
            source = replace_once(source, old, f'game_render_div_i64_u32((int64_t){var} * 1048576, (uint32_t)vertices[j].z)')
    return source


def fast_gradient_bvh(source):
    return '#define GAME_RENDER_RECIP_LUT 1\n#define GAME_RENDER_RECIP_EXTERN 1\n' + source


def fast_span_div_raster(source):
    source = _ensure_raster_recip(source)
    source = _fix_wide_valid_div(source)
    # Replace du/dv span division (for all span lengths 1..16) with 16-entry LUT.
    old_full = """                    if (length == 16) {
                        /* Let the compiler use a constant divisor for full blocks. */
                        du = (eu - pu) / 15;
                        dv = (ev - pv) / 15;
                    } else {
                        du=(eu-pu)/(int32_t)(length-1);
                        dv=(ev-pv)/(int32_t)(length-1);
                    }"""
    old_plain = """                    du=(eu-pu)/(int32_t)(length-1);
                    dv=(ev-pv)/(int32_t)(length-1);"""
    new_span = """                    du = game_render_div_span(eu - pu, length - 1);
                    dv = game_render_div_span(ev - pv, length - 1);"""
    if old_full in source:
        source = replace_once(source, old_full, new_span)
    else:
        source = replace_once(source, old_plain, new_span)
    # Replace pu/pv and eu/ev divisions with one reciprocal per span endpoint.
    for pu_old, pv_old, eu_old, ev_old in (
        ('                pu=(int32_t)(divide_positive((int64_t)value[0]*65536,value[2]));',
         '                pv=(int32_t)(divide_positive((int64_t)value[1]*65536,value[2]));',
         '                    int32_t eu=(int32_t)(divide_positive(((int64_t)value[0]+(int64_t)step[0]*(length-1))*65536,q_end));',
         '                    int32_t ev=(int32_t)(divide_positive(((int64_t)value[1]+(int64_t)step[1]*(length-1))*65536,q_end));'),
        ('                pu=(int32_t)((int64_t)value[0]*65536/value[2]);',
         '                pv=(int32_t)((int64_t)value[1]*65536/value[2]);',
         '                    int32_t eu=(int32_t)(((int64_t)value[0]+(int64_t)step[0]*(length-1))*65536/q_end);',
         '                    int32_t ev=(int32_t)(((int64_t)value[1]+(int64_t)step[1]*(length-1))*65536/q_end);'),
    ):
        if pu_old + '\n' + pv_old in source:
            source = replace_once(
                source, pu_old + '\n' + pv_old,
                '                GameRenderRecip32 inv_q0 = game_render_recip32((uint32_t)value[2]);\n'
                '                pu = (int32_t)game_render_recip32_div((int64_t)value[0] * 65536, inv_q0);\n'
                '                pv = (int32_t)game_render_recip32_div((int64_t)value[1] * 65536, inv_q0);',
            )
            source = replace_once(
                source, eu_old + '\n' + ev_old,
                '                    GameRenderRecip32 inv_q1 = game_render_recip32((uint32_t)q_end);\n'
                '                    int32_t eu = (int32_t)game_render_recip32_div(((int64_t)value[0] + (int64_t)step[0] * (length - 1)) * 65536, inv_q1);\n'
                '                    int32_t ev = (int32_t)game_render_recip32_div(((int64_t)value[1] + (int64_t)step[1] * (length - 1)) * 65536, inv_q1);',
            )
            break
    # Eliminate software 32-bit division in edge_walk floor_divide if edge-walk is enabled.
    old_walk = '''static int32_t floor_divide(int32_t numerator, int32_t denominator, uint32_t *remainder)
{
    int32_t quotient = numerator / denominator;
    int32_t rest = numerator - quotient * denominator;
    if (rest < 0) { --quotient; rest += denominator; }
    *remainder = (uint32_t)rest;
    return quotient;
}

static RasterEdgeWalk edge_walk(int32_t value, int32_t dx, int32_t dy)
{
    if (!dx) return (RasterEdgeWalk){.limit = value, .step = dy};
    int left = dx > 0;
    int32_t divisor = left ? dx : -dx;
    /* Each biased edge tests value + dx*x >= 0. Walk the exact first
       included sample or the first excluded sample in the next row. */
    int32_t numerator = left ? -value + divisor - 1 : value;
    RasterEdgeWalk walk = {.divisor = (uint32_t)divisor, .left = left};
    walk.limit = floor_divide(numerator, divisor, &walk.remainder) + !left;
    walk.step = floor_divide(left ? -dy : dy, divisor, &walk.remainder_step);
    return walk;
}'''
    if old_walk in source:
        new_walk = '''static int32_t floor_divide_recip(int32_t numerator, GameRenderRecip32 inv, uint32_t *remainder)
{
    int32_t quotient = (int32_t)game_render_recip32_div(numerator, inv);
    int32_t rest = numerator - quotient * (int32_t)inv.denominator;
    if (rest < 0) { --quotient; rest += (int32_t)inv.denominator; }
    *remainder = (uint32_t)rest;
    return quotient;
}

static RasterEdgeWalk edge_walk(int32_t value, int32_t dx, int32_t dy)
{
    if (!dx) return (RasterEdgeWalk){.limit = value, .step = dy};
    int left = dx > 0;
    int32_t divisor = left ? dx : -dx;
    GameRenderRecip32 inv = game_render_recip32((uint32_t)divisor);
    int32_t numerator = left ? -value + divisor - 1 : value;
    RasterEdgeWalk walk = {.divisor = (uint32_t)divisor, .left = left};
    walk.limit = floor_divide_recip(numerator, inv, &walk.remainder) + !left;
    walk.step = floor_divide_recip(left ? -dy : dy, inv, &walk.remainder_step);
    return walk;
}'''
        source = replace_once(source, old_walk, new_walk)
    return source


def guard_band_clip_view(source):
    # Support guard-band projection [-4096, +4096] (known_inside == 2) while keeping
    # strict viewport bounds for clipped/standard calls (known_inside == 0 or 1).
    source = replace_once(
        source,
        '''    if (entry && entry->z == vertex->z && entry->x == vertex->x && entry->y == vertex->y) {
        out->x = entry->screen_x;
        out->y = entry->screen_y;
        out->depth = entry->depth;
    } else {
        if (!known_inside && game_render_outcode(view, vertex)) return VIEW_RANGE;''',
        '''    if (entry && entry->z == vertex->z && entry->x == vertex->x && entry->y == vertex->y &&
        (known_inside == 2 ? (entry->screen_x >= -4096 && entry->screen_x <= 4096 &&
                              entry->screen_y >= -4096 && entry->screen_y <= 4096) :
         (known_inside || (entry->screen_x >= view->viewport.x * 16 &&
                           entry->screen_x <= (view->viewport.x + view->viewport.width) * 16 &&
                           entry->screen_y >= view->viewport.y * 16 &&
                           entry->screen_y <= (view->viewport.y + view->viewport.height) * 16)))) {
        out->x = entry->screen_x;
        out->y = entry->screen_y;
        out->depth = entry->depth;
    } else {
        if (known_inside == 2) {
            if (vertex->z < view->frustum.near_z || vertex->z > view->frustum.far_z) return VIEW_RANGE;
            int64_t max_x = ((int64_t)vertex->z * view->frustum.tan_x) >> 13;
            int64_t max_y = ((int64_t)vertex->z * view->frustum.tan_y) >> 13;
            if (vertex->x < -max_x || vertex->x > max_x || vertex->y < -max_y || vertex->y > max_y)
                return VIEW_RANGE;
        } else if (!known_inside && game_render_outcode(view, vertex)) return VIEW_RANGE;''',
    )
    source = replace_once(
        source,
        '''        if (sx < view->viewport.x * 16 || sx > (view->viewport.x + view->viewport.width) * 16 ||
            sy < view->viewport.y * 16 || sy > (view->viewport.y + view->viewport.height) * 16) return VIEW_RANGE;''',
        '''        if (known_inside == 2) {
            if (sx < -4096 || sx > 4096 || sy < -4096 || sy > 4096) return VIEW_RANGE;
        } else if (sx < view->viewport.x * 16 || sx > (view->viewport.x + view->viewport.width) * 16 ||
            sy < view->viewport.y * 16 || sy > (view->viewport.y + view->viewport.height) * 16) return VIEW_RANGE;''',
    )
    source = replace_once(
        source,
        '''            entry->screen_x = (uint16_t)sx;
            entry->screen_y = (uint16_t)sy;''',
        '''            entry->screen_x = (int16_t)sx;
            entry->screen_y = (int16_t)sy;''',
    )
    # In game_render_project_geometry, accept guard-band triangles directly and signal
    # VIEW_EMPTY if any vertex exits [-4096, +4096] so the caller falls back to clipping.
    source = replace_once(
        source,
        '''    for (unsigned i = 0; i < 3; ++i) {
        ViewStatus status = project_geometry(view, &vertices[i], &out[i], cache, 1);
        if (status != VIEW_OK) return status;
    }''',
        '''    for (unsigned i = 0; i < 3; ++i) {
        ViewStatus status = project_geometry(view, &vertices[i], &out[i], cache, 2);
        if (status == VIEW_RANGE) return VIEW_EMPTY;
        if (status != VIEW_OK) return status;
    }''',
    )
    # Also try guard-band bypass in game_render_project_classified when near/far planes are clear.
    source = replace_once(
        source,
        '''    if (!any) {
        int32_t nearest = vertices[0].z, farthest = nearest;
        for (unsigned i = 1; i < 3; ++i) {
            if (vertices[i].z < nearest) nearest = vertices[i].z;
            if (vertices[i].z > farthest) farthest = vertices[i].z;
        }
        /* Inside the frustum and one depth band. Preserve the polygon path's
           projection and commit only after every vertex succeeds. */
        if (farthest <= (int64_t)nearest * 512) {
            ViewProjectedTriangle triangle;
            for (unsigned i = 0; i < 3; ++i) {
                ViewStatus status = project_vertex(view, &vertices[i], nearest, &triangle.vertices[i], cache, 1);
                if (status != VIEW_OK) return status;
            }
            if (!capacity) return VIEW_CAPACITY;
            *out = triangle;
            *count = 1;
            return VIEW_OK;
        }
    }''',
        '''    if (!(any & 3u)) {
        int32_t nearest = vertices[0].z, farthest = nearest;
        for (unsigned i = 1; i < 3; ++i) {
            if (vertices[i].z < nearest) nearest = vertices[i].z;
            if (vertices[i].z > farthest) farthest = vertices[i].z;
        }
        if (farthest <= (int64_t)nearest * 512) {
            ViewProjectedTriangle triangle;
            int mode = any ? 2 : 1;
            int ok = 1;
            for (unsigned i = 0; i < 3; ++i) {
                ViewStatus status = project_vertex(view, &vertices[i], nearest, &triangle.vertices[i], cache, mode);
                if (status == VIEW_RANGE && any) { ok = 0; break; }
                if (status != VIEW_OK) return status;
            }
            if (ok) {
                if (!capacity) return VIEW_CAPACITY;
                *out = triangle;
                *count = 1;
                return VIEW_OK;
            }
        }
    }''',
    )
    # Skip unviolated near/far planes in clip_triangle when any bit 0/1 is clear.
    if '    unsigned start = 0;\n    for(plane=0;plane<6;plane++) {' in source:
        source = replace_once(
            source,
            '    unsigned start = 0;\n    for(plane=0;plane<6;plane++) {',
            '    unsigned start = 0;\n    for(plane=0;plane<6;plane++) {\n'
            '        if (plane < 2 && !(any & (1u << plane))) continue;',
        )
    return source


def guard_band_clip_scene(source):
    return replace_once(
        source,
        '        if (!any) {\n            status = game_render_project_geometry(',
        '        if (!(any & 3u)) {\n            status = game_render_project_geometry(',
    )


def backface_cull_raster(source):
    return replace_once(
        source,
        '    if(area<0) {swap=v[1];v[1]=v[2];v[2]=swap;area=-area;}',
        '''    if (area < 0) {
        if (mode != RASTER_FLAT && texture && !(texture->masked & RASTER_TEXTURE_MASK_ZERO))
            return RASTER_OK;
        swap = v[1]; v[1] = v[2]; v[2] = swap; area = -area;
    }''',
    )


def backface_cull_scene(source):
    if '        if (nearest) {\n            count = 1;' in source:
        source = replace_once(
            source,
            '        if (nearest) {\n            count = 1;',
            '''        if (nearest) {
            if (chart && !(texture.masked & RASTER_TEXTURE_MASK_ZERO)) {
                int32_t bf_area = (screen[1].x - screen[0].x) * (screen[2].y - screen[0].y) -
                                  (screen[1].y - screen[0].y) * (screen[2].x - screen[0].x);
                if (bf_area <= 0) continue;
            }
            count = 1;''',
        )
    return source


def near_first_high_scene(source):
    # Allow front-to-back BVH traversal even when owners == NULL (high detail 160x112).
    source = replace_once(
        source,
        '    int ordered = game_raster_owners && game_bvh_near_begin(&cursor, bvh, &view);',
        '    int ordered = game_bvh_near_begin(&cursor, bvh, &view);',
    )
    if '        if (!game_raster_owners && group_offset &&' in source:
        source = replace_once(
            source,
            '        if (!game_raster_owners && group_offset &&',
            '        if (!ordered && group_offset &&',
        )
    # Add clip_y0..clip_y1 band support and optional reentrant scratch storage.
    source = replace_once(
        source,
        'static ViewProjectedTriangle projected[VIEW_TRIANGLE_CAPACITY];',
        '''static ViewProjectedTriangle projected[VIEW_TRIANGLE_CAPACITY];

typedef struct {
    GameRenderVertex vertex_cache[GAME_RENDER_VERTEX_CACHE_SLOTS];
    GameRenderProjectionCache projection_cache;
    ViewProjectedTriangle projected[VIEW_TRIANGLE_CAPACITY];
} GameRenderBandScratch;''',
    )
    source = replace_once(
        source,
        'int world_render(const WorldScene *s,const ViewCamera *snapshot,unsigned width,unsigned height,uint8_t *color,uint16_t *depth,\n'
        '                 WorldStats *stats,const RasterHooks *hooks,const WorldClock *clock,const WorldTextures *textures,unsigned mode,const WorldBvh *bvh)\n{',
        '''static int world_render_band_core(const WorldScene *s, const ViewCamera *snapshot,
                                  unsigned width, unsigned height, unsigned clip_y0, unsigned clip_y1,
                                  uint8_t *color, uint16_t *depth, WorldStats *stats,
                                  const RasterHooks *hooks, const WorldClock *clock,
                                  const WorldTextures *textures, unsigned mode, const WorldBvh *bvh,
                                  GameRenderBandScratch *scratch)
{
    GameRenderVertex *vcache = scratch ? scratch->vertex_cache : vertex_cache;
    GameRenderProjectionCache *pcache = scratch ? &scratch->projection_cache : &projection_cache;
    ViewProjectedTriangle *proj_buf = scratch ? scratch->projected : projected;
    if (clip_y0 >= clip_y1 || clip_y1 > height) return 1;''',
    )
    source = replace_once(
        source,
        'RasterSurface surface={color,depth,(uint16_t)width,(uint16_t)height,(uint16_t)width,0,0,(uint16_t)width,(uint16_t)height,width*height};',
        'RasterSurface surface={color,depth,(uint16_t)width,(uint16_t)height,(uint16_t)width,0,(uint16_t)clip_y0,(uint16_t)width,(uint16_t)clip_y1,width*height};',
    )
    # Route vertex_cache, projection_cache, and projected inside world_render_band_core through local pointers.
    core_start = source.index('static int world_render_band_core(')
    core_end = source.index('\nint game_render_world(', core_start)
    core = source[core_start:core_end]
    # Preserve the 3 pointer initializers at the top of core
    init_end = core.index('    if (clip_y0 >= clip_y1')
    core_head, core_body = core[:init_end], core[init_end:]
    core_body = core_body.replace('vertex_cache[i]', 'vcache[i]')
    core_body = core_body.replace('game_render_vertex_slot(vertex_cache,', 'game_render_vertex_slot(vcache,')
    core_body = core_body.replace('projection_cache.entries[i]', 'pcache->entries[i]')
    core_body = core_body.replace('projection_cache.depth_bias', 'pcache->depth_bias')
    core_body = core_body.replace('&projection_cache', 'pcache')
    core_body = core_body.replace(',projected,', ',proj_buf,')
    core_body = core_body.replace('projected[j]', 'proj_buf[j]')
    source = source[:core_start] + core_head + core_body + '''

int world_render(const WorldScene *s, const ViewCamera *snapshot, unsigned width, unsigned height,
                 uint8_t *color, uint16_t *depth, WorldStats *stats, const RasterHooks *hooks,
                 const WorldClock *clock, const WorldTextures *textures, unsigned mode, const WorldBvh *bvh)
{
    return world_render_band_core(s, snapshot, width, height, 0, height, color, depth,
                                  stats, hooks, clock, textures, mode, bvh, 0);
}

unsigned game_render_scratch_bytes(void)
{
    return (unsigned)sizeof(GameRenderBandScratch);
}

int game_render_world_band_scratch(const WorldScene *scene, const ViewCamera *camera,
                                   unsigned width, unsigned height, unsigned clip_y0, unsigned clip_y1,
                                   uint8_t *color, uint16_t *depth,
                                   const RasterHooks *hooks, const WorldTextures *textures,
                                   unsigned mode, const WorldBvh *bvh, uint16_t *owners, unsigned owner_count,
                                   void *scratch, unsigned scratch_bytes)
{
    if (owners && (!width || !height || height > owner_count / width ||
                   !scene || scene->triangles > UINT16_MAX)) return 1;
    if (scratch && (scratch_bytes < sizeof(GameRenderBandScratch) || ((uintptr_t)scratch & 3u)))
        return 1;
    if (owners) {
        game_raster_owners = owners;
        int result = world_render_band_core(scene, camera, width, height, clip_y0, clip_y1,
                                            color, depth, 0, hooks, 0, textures, mode, bvh,
                                            (GameRenderBandScratch *)scratch);
        game_raster_owners = 0;
        return result;
    }
    return world_render_band_core(scene, camera, width, height, clip_y0, clip_y1,
                                  color, depth, 0, hooks, 0, textures, mode, bvh,
                                  (GameRenderBandScratch *)scratch);
}

int game_render_world_band(const WorldScene *scene, const ViewCamera *camera,
                           unsigned width, unsigned height, unsigned clip_y0, unsigned clip_y1,
                           uint8_t *color, uint16_t *depth,
                           const RasterHooks *hooks, const WorldTextures *textures,
                           unsigned mode, const WorldBvh *bvh, uint16_t *owners, unsigned owner_count)
{
    return game_render_world_band_scratch(scene, camera, width, height, clip_y0, clip_y1,
                                          color, depth, hooks, textures, mode, bvh,
                                          owners, owner_count, 0, 0);
}

int game_render_world(const WorldScene *scene, const ViewCamera *camera,
                      unsigned width, unsigned height, uint8_t *color, uint16_t *depth,
                      const RasterHooks *hooks, const WorldTextures *textures,
                      unsigned mode, const WorldBvh *bvh, uint16_t *owners, unsigned owner_count)
{
    return game_render_world_band(scene, camera, width, height, 0, height,
                                  color, depth, hooks, textures, mode, bvh, owners, owner_count);
}
'''
    return source


def stack_bvh_open(source):
    # Keep BVH open validation bitmaps on the Master stack during map load so
    # node_seen (1024 B) is removed from .bss and selected (2663 B) is GC'd
    # when world_bvh_select is unreferenced.
    source = replace_once(source, 'static uint8_t node_seen[(WORLD_BVH_NODE_COUNT+7)/8];\n', '')
    open_start = source.index('int world_bvh_open(')
    open_end = source.index('int world_bvh_select(', open_start)
    body = source[open_start:open_end]
    body = replace_once(
        body,
        'int world_bvh_open(',
        '#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)\n'
        '__attribute__((optimize("Os")))\n'
        '#endif\n'
        'int world_bvh_open(',
    )
    body = replace_once(
        body,
        '    for(i=0;i<sizeof(selected);i++)selected[i]=0;\n    for(i=0;i<sizeof(node_seen);i++)node_seen[i]=0;',
        '''    uint8_t seen_faces[(WORLD_TRIANGLE_COUNT + 7) / 8];
    uint8_t seen_nodes[(WORLD_BVH_NODE_COUNT + 7) / 8];
    for (i = 0; i < sizeof(seen_faces); i++) seen_faces[i] = 0;
    for (i = 0; i < sizeof(seen_nodes); i++) seen_nodes[i] = 0;''',
    )
    body = body.replace('node_seen[', 'seen_nodes[')
    body = body.replace('selected[', 'seen_faces[')
    return source[:open_start] + body + source[open_end:]


def fast_geometry_view(source):
    source = replace_once(source, '#include "view.h"', '#include "view.h"\n#include "vertex_cache.h"')
    source = '''#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
#define RENDER_VIEW_COLD __attribute__((noinline, optimize("Os")))
#define RENDER_VIEW_HOT __attribute__((optimize("O2", "no-thread-jumps")))
#define RENDER_VIEW_HOT_NOINLINE __attribute__((noinline, optimize("O2", "no-thread-jumps")))
#elif defined(__GNUC__)
#define RENDER_VIEW_COLD __attribute__((noinline))
#define RENDER_VIEW_HOT
#define RENDER_VIEW_HOT_NOINLINE __attribute__((noinline))
#else
#define RENDER_VIEW_COLD
#define RENDER_VIEW_HOT
#define RENDER_VIEW_HOT_NOINLINE
#endif
''' + source
    for old_sig, new_sig in (
        ('ViewStatus view_prepare(', 'RENDER_VIEW_COLD ViewStatus view_prepare('),
        ('static int64_t distance(', 'static RENDER_VIEW_COLD int64_t distance('),
        ('static ViewStatus intersection(', 'static RENDER_VIEW_COLD ViewStatus intersection('),
        ('static ViewStatus clip_plane(', 'static RENDER_VIEW_COLD ViewStatus clip_plane('),
        ('static int64_t clip_lerp(', 'static RENDER_VIEW_COLD int64_t clip_lerp('),
        ('static int64_t clip_distance(', 'static RENDER_VIEW_COLD int64_t clip_distance('),
        ('static int clip_compare(', 'static RENDER_VIEW_COLD int clip_compare('),
        ('static ViewStatus precise_plane(', 'static RENDER_VIEW_COLD ViewStatus precise_plane('),
        ('static ViewStatus clip_triangle(', 'static RENDER_VIEW_COLD ViewStatus clip_triangle('),
        ('static ViewStatus project_polygon(', 'static RENDER_VIEW_COLD ViewStatus project_polygon('),
        ('static uint64_t fraction_q32(', 'static RENDER_VIEW_COLD uint64_t fraction_q32('),
        ('static uint32_t fraction_q30(', 'static RENDER_VIEW_COLD uint32_t fraction_q30('),
    ):
        source = replace_once(source, old_sig, new_sig)
    source = replace_once(
        source,
        'static int64_t rounded_shift(int64_t n,unsigned bits)\n'
        '{int64_t half=(int64_t)1<<(bits-1);return n<0 ? -(((-n)+half)/((int64_t)1<<bits)) : (n+half)/((int64_t)1<<bits);}',
        '''static int64_t rounded_shift(int64_t n, unsigned bits)
{
    int64_t half = INT64_C(1) << (bits - 1);
    return n < 0 ? -(((-n) + half) >> bits) : (n + half) >> bits;
}

static inline int32_t fast_shift30_i32(int64_t n)
{
    uint64_t u = (uint64_t)n + (UINT32_C(1) << 29);
    return (int32_t)(((uint32_t)(u >> 32) << 2) | ((uint32_t)u >> 30));
}

static const uint16_t view_round_half[16] = {
    0u, 1u, 2u, 4u, 8u, 16u, 32u, 64u, 128u, 256u, 512u, 1024u, 2048u, 4096u, 8192u, 16384u
};

static inline uint32_t view_recip16_lut(uint32_t z, unsigned *lz_out)
{
    uint32_t z_norm = 0;
    unsigned lz = game_render_norm32(z, &z_norm);
    unsigned k = (z_norm >> 23) & 255u;
    uint32_t y0 = game_render_recip256[k];
    uint32_t y1 = k < 255u ? game_render_recip256[k + 1u] : 32768u;
    uint32_t frac = (z_norm >> 15) & 255u;
    *lz_out = lz;
    return y0 - (((y0 - y1) * frac) >> 8);
}''',
    )
    source = replace_once(source, 'unsigned game_render_outcode(', 'RENDER_VIEW_COLD unsigned game_render_outcode(')
    old_tf = '''ViewStatus view_transform(const ViewPrepared *view,const ViewVertex *world,ViewVertex *out)
{
    ViewVertex result;int64_t delta[3],value;unsigned row,i;int32_t coordinates[3];
    if(!valid(view) || !world || !out)return VIEW_INVALID;
    delta[0]=(int64_t)world->x-view->camera.position[0];delta[1]=(int64_t)world->y-view->camera.position[1];delta[2]=(int64_t)world->z-view->camera.position[2];
    for(row=0;row<3;row++) {
        value=0;for(i=0;i<3;i++)value+=delta[i]*view->camera.basis[row*3+i];
        value=rounded_shift(value,30);if(value<INT32_MIN || value>INT32_MAX)return VIEW_RANGE;
        coordinates[row]=(int32_t)value;
    }
    result.x=coordinates[0];result.y=coordinates[1];result.z=coordinates[2];
    for(i=0;i<4;i++)result.attributes[i]=world->attributes[i];
    *out=result;return VIEW_OK;
}'''
    new_tf = '''static RENDER_VIEW_COLD ViewStatus transform_xyz_slow(const ViewPrepared *view, int32_t wx, int32_t wy, int32_t wz, int32_t out[3])
{
    int64_t d0 = (int64_t)wx - view->camera.position[0];
    int64_t d1 = (int64_t)wy - view->camera.position[1];
    int64_t d2 = (int64_t)wz - view->camera.position[2];
    const int32_t *b = view->camera.basis;
    for (unsigned row = 0; row < 3; ++row, b += 3) {
        int64_t value = d0 * b[0] + d1 * b[1] + d2 * b[2];
        value = rounded_shift(value, 30);
        if (value < INT32_MIN || value > INT32_MAX) return VIEW_RANGE;
        out[row] = (int32_t)value;
    }
    return VIEW_OK;
}

RENDER_VIEW_COLD ViewStatus game_render_transform_xyz(const ViewPrepared *view, int32_t wx, int32_t wy, int32_t wz, int32_t out[3])
{
    int32_t px = view->camera.position[0], py = view->camera.position[1], pz = view->camera.position[2];
    uint32_t ux = (uint32_t)wx - (uint32_t)px;
    uint32_t uy = (uint32_t)wy - (uint32_t)py;
    uint32_t uz = (uint32_t)wz - (uint32_t)pz;
    uint32_t ovf = (((uint32_t)wx ^ (uint32_t)px) & ((uint32_t)wx ^ ux)) |
                   (((uint32_t)wy ^ (uint32_t)py) & ((uint32_t)wy ^ uy)) |
                   (((uint32_t)wz ^ (uint32_t)pz) & ((uint32_t)wz ^ uz));
    if ((int32_t)ovf < 0 ||
        (((ux + UINT32_C(268435456)) |
          (uy + UINT32_C(268435456)) |
          (uz + UINT32_C(268435456))) >= UINT32_C(536870912))) {
        return transform_xyz_slow(view, wx, wy, wz, out);
    }
    int32_t dx = (int32_t)ux, dy = (int32_t)uy, dz = (int32_t)uz;
    const int32_t *b = view->camera.basis;
    out[0] = fast_shift30_i32((int64_t)dx * b[0] + (int64_t)dy * b[1] + (int64_t)dz * b[2]);
    out[1] = fast_shift30_i32((int64_t)dx * b[3] + (int64_t)dy * b[4] + (int64_t)dz * b[5]);
    out[2] = fast_shift30_i32((int64_t)dx * b[6] + (int64_t)dy * b[7] + (int64_t)dz * b[8]);
    return VIEW_OK;
}

RENDER_VIEW_COLD int game_render_transform_and_outcode(const ViewPrepared *view, int32_t xyz[3])
{
    int32_t wx = xyz[0], wy = xyz[1], wz = xyz[2];
    int32_t px = view->camera.position[0], py = view->camera.position[1], pz = view->camera.position[2];
    uint32_t ux = (uint32_t)wx - (uint32_t)px;
    uint32_t uy = (uint32_t)wy - (uint32_t)py;
    uint32_t uz = (uint32_t)wz - (uint32_t)pz;
    uint32_t ovf = (((uint32_t)wx ^ (uint32_t)px) & ((uint32_t)wx ^ ux)) |
                   (((uint32_t)wy ^ (uint32_t)py) & ((uint32_t)wy ^ uy)) |
                   (((uint32_t)wz ^ (uint32_t)pz) & ((uint32_t)wz ^ uz));
    int32_t cx, cy, cz;
    if ((int32_t)ovf < 0 ||
        (((ux + UINT32_C(268435456)) |
          (uy + UINT32_C(268435456)) |
          (uz + UINT32_C(268435456))) >= UINT32_C(536870912))) {
        if (transform_xyz_slow(view, wx, wy, wz, xyz) != VIEW_OK) return -1;
        cx = xyz[0]; cy = xyz[1]; cz = xyz[2];
    } else {
        int32_t dx = (int32_t)ux, dy = (int32_t)uy, dz = (int32_t)uz;
        const int32_t *b = view->camera.basis;
        cx = fast_shift30_i32((int64_t)dx * b[0] + (int64_t)dy * b[1] + (int64_t)dz * b[2]);
        cy = fast_shift30_i32((int64_t)dx * b[3] + (int64_t)dy * b[4] + (int64_t)dz * b[5]);
        cz = fast_shift30_i32((int64_t)dx * b[6] + (int64_t)dy * b[7] + (int64_t)dz * b[8]);
        xyz[0] = cx;
        xyz[1] = cy;
        xyz[2] = cz;
    }
    int64_t x = (int64_t)cx * 65536;
    int64_t y = (int64_t)cy * 65536;
    int64_t horizontal = (int64_t)cz * view->frustum.tan_x;
    int64_t vertical = (int64_t)cz * view->frustum.tan_y;
    unsigned code = 0;
    if (cz < view->frustum.near_z) code |= 1u;
    if (cz > view->frustum.far_z) code |= 2u;
    if (horizontal + x < 0) code |= 4u;
    if (horizontal - x < 0) code |= 8u;
    if (vertical + y < 0) code |= 16u;
    if (vertical - y < 0) code |= 32u;
    return (int)code;
}

ViewStatus view_transform(const ViewPrepared *view, const ViewVertex *world, ViewVertex *out)
{
    int32_t coordinates[3];
    if (!valid(view) || !world || !out) return VIEW_INVALID;
    ViewStatus status = transform_xyz_slow(view, world->x, world->y, world->z, coordinates);
    if (status != VIEW_OK) return status;
    ViewVertex result;
    result.x = coordinates[0];
    result.y = coordinates[1];
    result.z = coordinates[2];
    for (unsigned i = 0; i < 4; ++i) result.attributes[i] = world->attributes[i];
    *out = result;
    return VIEW_OK;
}'''
    source = replace_once(source, old_tf, new_tf)

    # Keep exact cold project_geometry_exact for uncached host calls (view_project_vertex/triangle)
    # and replace cached hot project_geometry with pure 16-bit interpolated recip256 LUT projection.
    pg_start = source.index('static ViewStatus project_geometry(')
    pg_end = source.index('\n/* World callers already classified all vertices and prepared the view. */', pg_start)
    source = source[:pg_start] + '''static RENDER_VIEW_COLD ViewStatus project_geometry_exact(const ViewPrepared *view, const ViewVertex *vertex,
                                                          RasterVertex *out, int known_inside)
{
    if (known_inside == 2) {
        if (vertex->z < view->frustum.near_z || vertex->z > view->frustum.far_z) return VIEW_RANGE;
        int64_t max_x = ((int64_t)vertex->z * view->frustum.tan_x) >> 13;
        int64_t max_y = ((int64_t)vertex->z * view->frustum.tan_y) >> 13;
        if (vertex->x < -max_x || vertex->x > max_x || vertex->y < -max_y || vertex->y > max_y)
            return VIEW_RANGE;
    } else if (!known_inside && game_render_outcode(view, vertex)) {
        return VIEW_RANGE;
    }
    GameRenderRecip32 inv_z = game_render_recip32((uint32_t)vertex->z);
    int64_t rx = game_render_recip32_div((int64_t)vertex->x * 1048576, inv_z);
    int64_t ry = game_render_recip32_div((int64_t)vertex->y * 1048576, inv_z);
    int64_t sx = view->viewport.x * 16 + view->viewport.width * 8 + rounded_shift(rx * view->focal_x_q16, 36);
    int64_t sy = view->viewport.y * 16 + view->viewport.height * 8 - rounded_shift(ry * view->focal_y_q16, 36);
    if (known_inside == 2) {
        if (sx < -4096 || sx > 4096 || sy < -4096 || sy > 4096) return VIEW_RANGE;
    } else if (sx < view->viewport.x * 16 || sx > (view->viewport.x + view->viewport.width) * 16 ||
        sy < view->viewport.y * 16 || sy > (view->viewport.y + view->viewport.height) * 16) {
        return VIEW_RANGE;
    }
    out->x = (int32_t)sx;
    out->y = (int32_t)sy;
    uint64_t numerator = (uint64_t)(uint32_t)view->frustum.far_z * (uint32_t)(vertex->z - view->frustum.near_z);
    uint64_t denominator = (uint64_t)(uint32_t)vertex->z * (uint32_t)(view->frustum.far_z - view->frustum.near_z);
    uint32_t fraction = fraction_q30(numerator, denominator);
    out->depth = (uint16_t)(((uint64_t)fraction * 65534u + (1u << 29)) >> 30);
    return VIEW_OK;
}

/* Shared guard-band projection body so game_render_xform_proj (-O2) and
   project_geometry_guard (-Os) execute identical math with zero call overhead. */
#define VIEW_PROJECT_GUARD_CORE(view_p, vx_, vy_, vz_, mx_p_, my_p_, check_guard_, sx_var_, sy_var_, z16_var_, fail_stmt_) \
    do {                                                                                                   \
        uint32_t ax_ = (vx_) < 0 ? 0u - (uint32_t)(vx_) : (uint32_t)(vx_);                                 \
        uint32_t ay_ = (vy_) < 0 ? 0u - (uint32_t)(vy_) : (uint32_t)(vy_);                                 \
        if (check_guard_) {                                                                                \
            uint32_t mx_hi_ = (uint32_t)((mx_p_) >> 32);                                                   \
            uint32_t my_hi_ = (uint32_t)((my_p_) >> 32);                                                   \
            if ((mx_hi_ < 4096u && ax_ > ((mx_hi_ << 19) | ((uint32_t)(mx_p_) >> 13))) ||                  \
                (my_hi_ < 4096u && ay_ > ((my_hi_ << 19) | ((uint32_t)(my_p_) >> 13)))) {                  \
                fail_stmt_;                                                                                \
            }                                                                                              \
        }                                                                                                  \
        unsigned lz_ = 0;                                                                                  \
        uint32_t r16_ = view_recip16_lut((uint32_t)(vz_), &lz_);                                           \
        uint64_t fx_p_ = (uint64_t)(view_p)->focal_x_q16 * r16_;                                           \
        uint64_t fy_p_ = (uint64_t)(view_p)->focal_y_q16 * r16_;                                           \
        uint32_t fx_inv_ = ((uint32_t)(fx_p_ >> 32) << 15) | ((uint32_t)fx_p_ >> 17);                      \
        uint32_t fy_inv_ = ((uint32_t)(fy_p_ >> 32) << 15) | ((uint32_t)fy_p_ >> 17);                      \
        uint64_t px_ = (uint64_t)ax_ * fx_inv_;                                                            \
        uint64_t py_ = (uint64_t)ay_ * fy_inv_;                                                            \
        uint32_t qx_, qy_;                                                                                 \
        unsigned sh_;                                                                                      \
        if (lz_ <= 14u) {                                                                                  \
            qx_ = (uint32_t)(px_ >> 32);                                                                   \
            qy_ = (uint32_t)(py_ >> 32);                                                                   \
            sh_ = 14u - lz_;                                                                               \
        } else {                                                                                           \
            qx_ = ((uint32_t)(px_ >> 32) << 16) | ((uint32_t)px_ >> 16);                                   \
            qy_ = ((uint32_t)(py_ >> 32) << 16) | ((uint32_t)py_ >> 16);                                   \
            sh_ = 30u - lz_;                                                                               \
        }                                                                                                  \
        uint32_t rh_ = view_round_half[sh_];                                                               \
        qx_ += rh_;                                                                                        \
        qy_ += rh_;                                                                                        \
        if (sh_ & 8u) { qx_ >>= 8; qy_ >>= 8; }                                                            \
        if (sh_ & 4u) { qx_ >>= 4; qy_ >>= 4; }                                                            \
        if (sh_ & 2u) { qx_ >>= 2; qy_ >>= 2; }                                                            \
        if (sh_ & 1u) { qx_ >>= 1; qy_ >>= 1; }                                                            \
        int32_t sx_ = (view_p)->viewport.x * 16 + (view_p)->viewport.width * 8 +                           \
                      ((vx_) < 0 ? -(int32_t)qx_ : (int32_t)qx_);                                          \
        int32_t sy_ = (view_p)->viewport.y * 16 + (view_p)->viewport.height * 8 -                          \
                      ((vy_) < 0 ? -(int32_t)qy_ : (int32_t)qy_);                                          \
        if (sx_ < -4096 || sx_ > 4096 || sy_ < -4096 || sy_ > 4096) {                                      \
            fail_stmt_;                                                                                    \
        }                                                                                                  \
        uint64_t d_num_ = (uint64_t)(uint32_t)(view_p)->frustum.far_z * (uint32_t)((vz_) - (view_p)->frustum.near_z); \
        uint64_t d_den_ = (uint64_t)(uint32_t)(vz_) * (uint32_t)((view_p)->frustum.far_z - (view_p)->frustum.near_z); \
        uint32_t d_frac_ = fraction_q30(d_num_, d_den_);                                                   \
        (sx_var_) = (int16_t)sx_;                                                                          \
        (sy_var_) = (int16_t)sy_;                                                                          \
        (z16_var_) = (uint16_t)(((uint64_t)d_frac_ * 65534u + (1u << 29)) >> 30);                          \
    } while (0)

typedef struct {
    const ViewPrepared *view;
    int32_t pos[3];
    int16_t bq14[9];
    uint16_t flags;
    int32_t near_z, far_z;
    int32_t tan_x_q12, tan_y_q12;
    int32_t cx_mid, cy_mid;
    uint32_t fx_q5, fy_q5;
    uint32_t max_rx, max_ry;
    uint32_t depth_base, depth_k2;
} GameRenderFastView;

RENDER_VIEW_COLD void game_render_fast_view_init(GameRenderFastView *fv, const ViewPrepared *view)
{
    fv->view = view;
    int32_t px = view->camera.position[0];
    int32_t py = view->camera.position[1];
    int32_t pz = view->camera.position[2];
    fv->pos[0] = px;
    fv->pos[1] = py;
    fv->pos[2] = pz;
    for (unsigned k = 0; k < 9u; ++k) {
        int32_t bk = view->camera.basis[k];
        fv->bq14[k] = (int16_t)((int32_t)(((uint32_t)bk + UINT32_C(0x80008000)) >> 16) - 32768);
    }
    fv->near_z = view->frustum.near_z;
    fv->far_z = view->frustum.far_z;
    fv->tan_x_q12 = (view->frustum.tan_x + 8) >> 4;
    fv->tan_y_q12 = (view->frustum.tan_y + 8) >> 4;
    fv->cx_mid = view->viewport.x * 16 + view->viewport.width * 8;
    fv->cy_mid = view->viewport.y * 16 + view->viewport.height * 8;
    fv->fx_q5 = (view->focal_x_q16 + 1024u) >> 11;
    fv->fy_q5 = (view->focal_y_q16 + 1024u) >> 11;
    fv->depth_base = 65534u;
    fv->depth_k2 = 0u;
    unsigned depth_ok = 0u;
    if (view->frustum.near_z > 0 && view->frustum.near_z <= 32767 &&
        view->frustum.far_z > view->frustum.near_z) {
        uint32_t near_u = (uint32_t)view->frustum.near_z;
        uint32_t denom = (uint32_t)(view->frustum.far_z - view->frustum.near_z);
        uint32_t b = (uint32_t)game_render_div_i64_u32(
            (int64_t)((uint64_t)65534u * near_u + (denom >> 1)), denom);
        uint64_t k2_rem = (uint64_t)131068u * near_u * near_u + (denom >> 1);
        uint64_t k2 = (uint64_t)131068u * near_u +
                      (uint64_t)game_render_div_i64_u32((int64_t)k2_rem, denom);
        if (k2 <= UINT32_C(0xffffbfff)) {
            fv->depth_base = 65534u + b;
            fv->depth_k2 = (uint32_t)k2;
            depth_ok = 2u;
        }
    }
    uint32_t pos_lim = UINT32_C(1) << 29;
    unsigned pos_ok = (((uint32_t)px + pos_lim) | ((uint32_t)py + pos_lim) | ((uint32_t)pz + pos_lim)) < (pos_lim << 1);
    fv->flags = (uint16_t)((view->frustum.tan_x <= 131072 && view->frustum.tan_y <= 131072 ? 1u : 0u) |
                           depth_ok |
                           (pos_ok ? 4u : 0u));
    uint32_t lim_x = fv->fx_q5 ? (UINT32_C(0xfff7ffff) / fv->fx_q5) : 0u;
    uint32_t lim_y = fv->fy_q5 ? (UINT32_C(0xfff7ffff) / fv->fy_q5) : 0u;
    uint32_t gx = (uint32_t)view->frustum.tan_x << 2;
    uint32_t gy = (uint32_t)view->frustum.tan_y << 2;
    gx = gx > 64u ? gx - 64u : 0u;
    gy = gy > 64u ? gy - 64u : 0u;
    fv->max_rx = lim_x < gx ? lim_x : gx;
    fv->max_ry = lim_y < gy ? lim_y : gy;
}

static RENDER_VIEW_COLD unsigned outcode_xyz_exact(const ViewPrepared *view, int32_t cx, int32_t cy, int32_t cz)
{
    ViewVertex vv = {cx, cy, cz, {0, 0, 0, 0}};
    return game_render_outcode(view, &vv);
}

static RENDER_VIEW_COLD int project_guard_raw(const ViewPrepared *view,
                                              const int32_t xyz[3],
                                              int16_t out_sxy[2], uint16_t *z16_out)
{
    int32_t vx = xyz[0], vy = xyz[1], vz = xyz[2];
    if (vz < view->frustum.near_z || vz > view->frustum.far_z) return 0;
    uint64_t mx_p = (uint64_t)(uint32_t)vz * (uint32_t)view->frustum.tan_x;
    uint64_t my_p = (uint64_t)(uint32_t)vz * (uint32_t)view->frustum.tan_y;
    int16_t sx = 0, sy = 0;
    uint16_t z16 = 0;
    VIEW_PROJECT_GUARD_CORE(view, vx, vy, vz, mx_p, my_p, 1, sx, sy, z16, return 0);
    out_sxy[0] = sx;
    out_sxy[1] = sy;
    *z16_out = z16;
    return 1;
}

RENDER_VIEW_HOT_NOINLINE int game_render_proj_slot(const GameRenderFastView *fv, GameRenderVertex *slot)
{
    int32_t vx = slot->x, vy = slot->y, vz = slot->z;
    if (vz < fv->near_z || vz > fv->far_z) return 0;
    if ((fv->flags & 3u) == 3u) {
        uint32_t ax = vx < 0 ? 0u - (uint32_t)vx : (uint32_t)vx;
        uint32_t ay = vy < 0 ? 0u - (uint32_t)vy : (uint32_t)vy;
        unsigned lz = 0;
        uint32_t r16 = view_recip16_lut((uint32_t)vz, &lz);
        if (lz <= 16u || ((ax | ay) < 65535u)) {
            uint32_t rx, ry, np;
            uint64_t np64 = (uint64_t)fv->depth_k2 * r16;
            unsigned sh;
            if (lz <= 16u) {
                uint64_t px64 = (uint64_t)ax * r16;
                uint64_t py64 = (uint64_t)ay * r16;
                rx = ((uint32_t)(px64 >> 32) << 16) | ((uint32_t)px64 >> 16);
                ry = ((uint32_t)(py64 >> 32) << 16) | ((uint32_t)py64 >> 16);
                np = (uint32_t)(np64 >> 32);
                sh = 16u - lz;
            } else {
                rx = ax * r16;
                ry = ay * r16;
                np = ((uint32_t)(np64 >> 32) << 16) | ((uint32_t)np64 >> 16);
                sh = 32u - lz;
            }
            uint32_t rh = view_round_half[sh];
            rx += rh;
            ry += rh;
            np += rh;
            if (sh & 8u) { rx >>= 8; ry >>= 8; np >>= 8; }
            if (sh & 4u) { rx >>= 4; ry >>= 4; np >>= 4; }
            if (sh & 2u) { rx >>= 2; ry >>= 2; np >>= 2; }
            if (sh & 1u) { rx >>= 1; ry >>= 1; np >>= 1; }
            if (rx <= fv->max_rx && ry <= fv->max_ry) {
                uint32_t qx = (rx * fv->fx_q5 + 524288u) >> 20;
                uint32_t qy = (ry * fv->fy_q5 + 524288u) >> 20;
                int32_t sx = fv->cx_mid + (vx < 0 ? -(int32_t)qx : (int32_t)qx);
                int32_t sy = fv->cy_mid - (vy < 0 ? -(int32_t)qy : (int32_t)qy);
                if (sx < -4096 || sx > 4096 || sy < -4096 || sy > 4096) return 0;
                slot->sx = (int16_t)sx;
                slot->sy = (int16_t)sy;
                uint32_t d = np >= fv->depth_base ? 0u : (fv->depth_base - np);
                slot->depth = d > 65534u ? 65534u : (uint16_t)d;
                slot->key |= 64u;
                return 1;
            }
            if (rx > ((uint32_t)fv->tan_x_q12 << 6) + 64u ||
                ry > ((uint32_t)fv->tan_y_q12 << 6) + 64u) {
                return 0;
            }
        }
    }
    int16_t sxy[2];
    if (!project_guard_raw(fv->view, slot->pos, sxy, &slot->depth)) return 0;
    slot->sx = sxy[0];
    slot->sy = sxy[1];
    slot->key |= 64u;
    return 1;
}

RENDER_VIEW_HOT ViewStatus game_render_xform_proj_fast(const GameRenderFastView *fv,
                                                       const int32_t world_xyz[3],
                                                       GameRenderVertex *slot,
                                                       uint32_t tag_shifted)
{
    int32_t wx = world_xyz[0], wy = world_xyz[1], wz = world_xyz[2];
    uint32_t ux = (uint32_t)wx - (uint32_t)fv->pos[0];
    uint32_t uy = (uint32_t)wy - (uint32_t)fv->pos[1];
    uint32_t uz = (uint32_t)wz - (uint32_t)fv->pos[2];
    uint32_t ax = (int32_t)ux < 0 ? ~ux : ux;
    uint32_t ay = (int32_t)uy < 0 ? ~uy : uy;
    uint32_t az = (int32_t)uz < 0 ? ~uz : uz;
    uint32_t m_hi = (ax | ay | az) >> 16;
    if (!(fv->flags & 4u) || (m_hi - 1u) >= 255u) {
        ViewStatus st = transform_xyz_slow(fv->view, wx, wy, wz, slot->pos);
        if (st != VIEW_OK) return st;
        unsigned code = outcode_xyz_exact(fv->view, slot->x, slot->y, slot->z);
        slot->key = tag_shifted | code;
        if (!code) game_render_proj_slot(fv, slot);
        return VIEW_OK;
    }
    int32_t d0, d1, d2;
    int far_tier = (m_hi >= 16u);
    if (far_tier) {
        d0 = (int32_t)(((ux + UINT32_C(0x80000080)) >> 8) - UINT32_C(0x00800000));
        d1 = (int32_t)(((uy + UINT32_C(0x80000080)) >> 8) - UINT32_C(0x00800000));
        d2 = (int32_t)(((uz + UINT32_C(0x80000080)) >> 8) - UINT32_C(0x00800000));
    } else {
        d0 = (int32_t)(((ux + UINT32_C(0x80000008)) >> 4) - UINT32_C(0x08000000));
        d1 = (int32_t)(((uy + UINT32_C(0x80000008)) >> 4) - UINT32_C(0x08000000));
        d2 = (int32_t)(((uz + UINT32_C(0x80000008)) >> 4) - UINT32_C(0x08000000));
    }
    const int16_t *b = fv->bq14;
    int32_t cx_raw = d0 * (int32_t)b[0] + d1 * (int32_t)b[1] + d2 * (int32_t)b[2];
    int32_t cy_raw = d0 * (int32_t)b[3] + d1 * (int32_t)b[4] + d2 * (int32_t)b[5];
    int32_t cz_raw = d0 * (int32_t)b[6] + d1 * (int32_t)b[7] + d2 * (int32_t)b[8];
    uint32_t cx_u = ((uint32_t)cx_raw + UINT32_C(0x80000020)) >> 6;
    uint32_t cy_u = ((uint32_t)cy_raw + UINT32_C(0x80000020)) >> 6;
    uint32_t cz_u = ((uint32_t)cz_raw + UINT32_C(0x80000020)) >> 6;
    int32_t bias = 33554432;
    if (!far_tier) {
        cx_u = (cx_u + 8u) >> 4;
        cy_u = (cy_u + 8u) >> 4;
        cz_u = (cz_u + 8u) >> 4;
        bias = 2097152;
    }
    int32_t cx = (int32_t)cx_u - bias;
    int32_t cy = (int32_t)cy_u - bias;
    int32_t cz = (int32_t)cz_u - bias;
    slot->x = cx;
    slot->y = cy;
    slot->z = cz;
    unsigned code = 0u;
    if (cz < fv->near_z) code |= 1u;
    if (cz > fv->far_z) code |= 2u;
    if (fv->flags & 1u) {
        int32_t cz_q8 = (int32_t)(((uint32_t)cz + UINT32_C(0x80000080)) >> 8) - 8388608;
        int32_t h20 = cz_q8 * fv->tan_x_q12;
        int32_t v20 = cz_q8 * fv->tan_y_q12;
        int32_t x20 = (int32_t)((uint32_t)cx << 4);
        int32_t y20 = (int32_t)((uint32_t)cy << 4);
        int32_t sl = h20 + x20;
        int32_t sr = h20 - x20;
        int32_t sb = v20 + y20;
        int32_t st = v20 - y20;
        if (((uint32_t)(sl + 65536) < 131072u) || ((uint32_t)(sr + 65536) < 131072u) ||
            ((uint32_t)(sb + 65536) < 131072u) || ((uint32_t)(st + 65536) < 131072u)) {
            code = outcode_xyz_exact(fv->view, cx, cy, cz);
        } else {
            code |= (((uint32_t)sl >> 31) << 2) |
                    (((uint32_t)sr >> 31) << 3) |
                    (((uint32_t)sb >> 31) << 4) |
                    (((uint32_t)st >> 31) << 5);
        }
    } else {
        code = outcode_xyz_exact(fv->view, cx, cy, cz);
    }
    slot->key = tag_shifted | code;
    if (!code) game_render_proj_slot(fv, slot);
    return VIEW_OK;
}

RENDER_VIEW_COLD ViewStatus game_render_xform_proj(const ViewPrepared *view, const int32_t world_xyz[3],
                                                   GameRenderVertex *slot, uint32_t tag_shifted)
{
    GameRenderFastView fv;
    game_render_fast_view_init(&fv, view);
    ViewStatus st = game_render_xform_proj_fast(&fv, world_xyz, slot, tag_shifted);
    if (st == VIEW_OK && !(slot->key & 67u)) game_render_proj_slot(&fv, slot);
    return st;
}

static RENDER_VIEW_COLD ViewStatus project_geometry_guard(const ViewPrepared *view, const ViewVertex *vertex,
                                                          RasterVertex *out, GameRenderProjectionCache *cache)
{
    GameRenderProjection *entry = &cache->entries[game_render_projection_index(vertex)];
    int32_t vx = vertex->x;
    int32_t vy = vertex->y;
    int32_t vz = vertex->z;
    if (entry->z == vz && entry->x == vx && entry->y == vy &&
        entry->screen_x >= -4096 && entry->screen_x <= 4096 &&
        entry->screen_y >= -4096 && entry->screen_y <= 4096) {
        out->x = entry->screen_x;
        out->y = entry->screen_y;
        out->depth = entry->depth;
        return VIEW_OK;
    }
    int32_t xyz[3] = {vx, vy, vz};
    int16_t sxy[2];
    uint16_t z16 = 0;
    if (!project_guard_raw(view, xyz, sxy, &z16)) return VIEW_RANGE;
    out->x = sxy[0];
    out->y = sxy[1];
    out->depth = z16;
    entry->x = vx;
    entry->y = vy;
    entry->z = vz;
    entry->screen_x = sxy[0];
    entry->screen_y = sxy[1];
    entry->depth = z16;
    return VIEW_OK;
}

static RENDER_VIEW_COLD ViewStatus project_geometry(const ViewPrepared *view, const ViewVertex *vertex,
                                                    RasterVertex *out, GameRenderProjectionCache *cache,
                                                    int known_inside)
{
    if (!cache) return project_geometry_exact(view, vertex, out, known_inside);
    if (known_inside == 2) return project_geometry_guard(view, vertex, out, cache);
    if (!known_inside && game_render_outcode(view, vertex)) return VIEW_RANGE;
    ViewStatus status = project_geometry_guard(view, vertex, out, cache);
    if (status != VIEW_OK) return status;
    int vp_x0 = view->viewport.x * 16;
    int vp_y0 = view->viewport.y * 16;
    int vp_x1 = vp_x0 + view->viewport.width * 16;
    int vp_y1 = vp_y0 + view->viewport.height * 16;
    if (out->x < vp_x0) out->x = vp_x0; else if (out->x > vp_x1) out->x = vp_x1;
    if (out->y < vp_y0) out->y = vp_y0; else if (out->y > vp_y1) out->y = vp_y1;
    return VIEW_OK;
}''' + source[pg_end:]

    old_proj_geom = '''/* World callers already classified all vertices and prepared the view. */
ViewStatus game_render_project_geometry(const ViewPrepared *view, const ViewVertex vertices[3],
                                       RasterVertex out[3], GameRenderProjectionCache *cache,
                                       int32_t *nearest)
{
    int32_t near = vertices[0].z, far = near;
    for (unsigned i = 1; i < 3; ++i) {
        if (vertices[i].z < near) near = vertices[i].z;
        if (vertices[i].z > far) far = vertices[i].z;
    }
    if (far > (int64_t)near * 512) return VIEW_EMPTY;
    for (unsigned i = 0; i < 3; ++i) {
        ViewStatus status = project_geometry(view, &vertices[i], &out[i], cache, 2);
        if (status == VIEW_RANGE) return VIEW_EMPTY;
        if (status != VIEW_OK) return status;
    }
    *nearest = near;
    return VIEW_OK;
}'''
    new_proj_geom = '''/* World callers already classified all vertices and prepared the view. */
RENDER_VIEW_COLD ViewStatus game_render_project_geometry(const ViewPrepared *view, const ViewVertex vertices[3],
                                       RasterVertex out[3], GameRenderProjectionCache *cache,
                                       int32_t *nearest)
{
    int32_t near = vertices[0].z, far = near;
    for (unsigned i = 1; i < 3; ++i) {
        if (vertices[i].z < near) near = vertices[i].z;
        if (vertices[i].z > far) far = vertices[i].z;
    }
    if (far > (int64_t)near * 512) return VIEW_EMPTY;
    for (unsigned i = 0; i < 3; ++i) {
        ViewStatus status = cache ? project_geometry_guard(view, &vertices[i], &out[i], cache)
                                  : project_geometry_exact(view, &vertices[i], &out[i], 2);
        if (status == VIEW_RANGE) return VIEW_EMPTY;
        if (status != VIEW_OK) return status;
    }
    *nearest = near;
    return VIEW_OK;
}'''
    source = replace_once(source, old_proj_geom, new_proj_geom)

    old_proj_vert = '''static ViewStatus project_vertex(const ViewPrepared *view, const ViewVertex *vertex,
                                 int32_t nearest_z, ViewProjectedVertex *out,
                                 GameRenderProjectionCache *cache, int known_inside)
{
    if (!valid(view) || !vertex || !out) return VIEW_INVALID;
    if (nearest_z < view->frustum.near_z || nearest_z > vertex->z) return VIEW_RANGE;
    uint32_t q = nearest_z == vertex->z ? 1048576u :
        (uint32_t)(game_render_div_i64_u32((int64_t)nearest_z * 1048576, (uint32_t)vertex->z));
    if (q < 1024u) return VIEW_RANGE;

    ViewProjectedVertex result;
    ViewStatus status = project_geometry(view, vertex, &result.raster, cache, known_inside);
    if (status != VIEW_OK) return status;
    result.raster.u = vertex->attributes[0];
    result.raster.v = vertex->attributes[1];
    result.raster.q = (int32_t)q;
    for (unsigned i = 0; i < 4; i++) result.attributes[i] = vertex->attributes[i];
    *out = result;
    return VIEW_OK;
}'''
    new_proj_vert = '''static RENDER_VIEW_COLD ViewStatus project_raster_vertex(const ViewPrepared *view, const ViewVertex *vertex,
                                        int32_t nearest_z, RasterVertex *out,
                                        GameRenderProjectionCache *cache, int known_inside)
{
    if (!valid(view) || !vertex || !out) return VIEW_INVALID;
    if (nearest_z < view->frustum.near_z || nearest_z > vertex->z) return VIEW_RANGE;
    RasterVertex result;
    ViewStatus status = project_geometry(view, vertex, &result, cache, known_inside);
    if (status != VIEW_OK) return status;
    uint32_t q;
    if (nearest_z == vertex->z) {
        q = 1048576u;
    } else if (cache) {
        unsigned lz = 0;
        uint32_t r16 = view_recip16_lut((uint32_t)vertex->z, &lz);
        uint32_t near_s = (uint32_t)nearest_z;
        if (lz & 16u) near_s <<= 16;
        if (lz & 8u)  near_s <<= 8;
        if (lz & 4u)  near_s <<= 4;
        if (lz & 2u)  near_s <<= 2;
        if (lz & 1u)  near_s <<= 1;
        uint64_t qp = (uint64_t)near_s * r16;
        q = ((uint32_t)(qp >> 32) << 5) | ((uint32_t)qp >> 27);
        if (q > 1048576u) q = 1048576u;
    } else {
        q = (uint32_t)game_render_div_i64_u32((int64_t)nearest_z * 1048576, (uint32_t)vertex->z);
    }
    if (q < 1024u) return VIEW_RANGE;
    result.u = vertex->attributes[0];
    result.v = vertex->attributes[1];
    result.q = (int32_t)q;
    *out = result;
    return VIEW_OK;
}

static ViewStatus project_vertex(const ViewPrepared *view, const ViewVertex *vertex,
                                 int32_t nearest_z, ViewProjectedVertex *out,
                                 GameRenderProjectionCache *cache, int known_inside)
{
    if (!out) return VIEW_INVALID;
    ViewProjectedVertex result;
    ViewStatus status = project_raster_vertex(view, vertex, nearest_z, &result.raster, cache, known_inside);
    if (status != VIEW_OK) return status;
    for (unsigned i = 0; i < 4; i++) result.attributes[i] = vertex->attributes[i];
    *out = result;
    return VIEW_OK;
}'''
    source = replace_once(source, old_proj_vert, new_proj_vert)

    # Support exact plane-mask skipping in clip_triangle for raster-only clipping while
    # preserving exact view_clip_triangle / project_polygon behavior for host tests.
    source = replace_once(
        source,
        'static RENDER_VIEW_COLD ViewStatus clip_triangle(const ViewPrepared *view, const ViewVertex vertices[3], ViewPolygon *out,\n'
        '                                unsigned any, unsigned common)',
        'static RENDER_VIEW_COLD ViewStatus clip_triangle(const ViewPrepared *view, const ViewVertex vertices[3], ViewPolygon *out,\n'
        '                                unsigned any, unsigned common, int skip_clear_planes)',
    )
    source = replace_once(
        source,
        'return clip_triangle(view, vertices, out, any, common);',
        'return clip_triangle(view, vertices, out, any, common, 0);',
    )
    source = replace_once(
        source,
        'status=clip_triangle(view,vertices,&remaining,any,0);',
        'status=clip_triangle(view,vertices,&remaining,any,0,0);',
    )
    if '    for(plane=0;plane<6;plane++) {\n        if (plane < 2 && !(any & (1u << plane))) continue;' in source:
        source = replace_once(
            source,
            '    for(plane=0;plane<6;plane++) {\n'
            '        if (plane < 2 && !(any & (1u << plane))) continue;',
            '    unsigned plane_mask = skip_clear_planes ? any : (any | 60u);\n'
            '    for(plane=0;plane<6;plane++,plane_mask>>=1) {\n'
            '        if (!(plane_mask & 1u)) continue;',
        )
    else:
        source = replace_once(
            source,
            '    for(plane=0;plane<6;plane++) {',
            '    unsigned plane_mask = skip_clear_planes ? any : 63u;\n'
            '    for(plane=0;plane<6;plane++,plane_mask>>=1) {\n'
            '        if (!(plane_mask & 1u)) continue;',
        )
    source = replace_once(
        source,
        '        v.x=values[0];v.y=values[1];v.z=values[2];for(j=0;j<4;j++)v.attributes[j]=values[j+3];',
        '        v.x=values[0];v.y=values[1];v.z=values[2];for(j=0;j<4;j++)v.attributes[j]=values[j+3];\n'
        '        if (skip_clear_planes) {\n'
        '            if (v.z < view->frustum.near_z) v.z = view->frustum.near_z;\n'
        '            else if (v.z > view->frustum.far_z) v.z = view->frustum.far_z;\n'
        '        }',
    )

    # Append compact raster-only clipped polygon path (72 B/tri vs 120 B/tri, smaller stack).
    return source + '''
static RENDER_VIEW_COLD ViewStatus project_polygon_raster(const ViewPrepared *view, const ViewVertex vertices[3],
                                         GameRenderRasterTriangle *out, uint32_t capacity, uint32_t *count,
                                         GameRenderProjectionCache *cache, unsigned any)
{
    ViewPolygon remaining, front, back;
    enum { DEPTH_BANDS = 3 };
    RasterVertex bands[DEPTH_BANDS][VIEW_POLYGON_CAPACITY];
    uint8_t band_counts[DEPTH_BANDS] = {0};
    uint32_t used = 0;
    unsigned band, i, j;
    ViewStatus status = clip_triangle(view, vertices, &remaining, any, 0, 1);
    if (status == VIEW_EMPTY) { *count = 0; return status; }
    if (status != VIEW_OK) return status;
    for (band = 0; band < DEPTH_BANDS; ++band) {
        int32_t min = remaining.vertices[0].z, max = min;
        int64_t boundary;
        int split;
        for (i = 1; i < remaining.count; ++i) {
            if (remaining.vertices[i].z < min) min = remaining.vertices[i].z;
            if (remaining.vertices[i].z > max) max = remaining.vertices[i].z;
        }
        boundary = (int64_t)min * 512;
        split = max > boundary;
        if (band == DEPTH_BANDS - 1 && split) return VIEW_RANGE;
        if (split) {
            status = clip_plane(view, &remaining, 6, (int32_t)boundary, &front);
            if (status != VIEW_OK) return status;
            status = clip_plane(view, &remaining, 7, (int32_t)boundary, &back);
            if (status != VIEW_OK) return status;
        } else commit_polygon(&front, &remaining);
        if (front.count >= 3) {
            RasterVertex *projected = bands[band];
            for (j = 0; j < front.count; ++j) {
                status = project_raster_vertex(view, &front.vertices[j], min, &projected[j], cache, 1);
                if (status != VIEW_OK) return status;
            }
            used += front.count - 2;
            if (used > VIEW_TRIANGLE_CAPACITY) return VIEW_CAPACITY;
            band_counts[band] = (uint8_t)front.count;
        }
        if (!split) break;
        commit_polygon(&remaining, &back);
    }
    if (used > capacity) return VIEW_CAPACITY;
    uint32_t output = 0;
    for (band = 0; band < DEPTH_BANDS; ++band) {
        const RasterVertex *projected = bands[band];
        for (i = 1; i + 1 < band_counts[band]; ++i) {
            out[output].vertices[0] = projected[0];
            out[output].vertices[1] = projected[i];
            out[output].vertices[2] = projected[i + 1];
            ++output;
        }
    }
    *count = used;
    return used ? VIEW_OK : VIEW_EMPTY;
}

RENDER_VIEW_COLD ViewStatus game_render_project_classified_raster(const ViewPrepared *view, const ViewVertex vertices[3],
                                                 GameRenderRasterTriangle *out, uint32_t capacity,
                                                 uint32_t *count, GameRenderProjectionCache *cache,
                                                 unsigned any)
{
    if (!(any & 3u)) {
        int32_t nearest = vertices[0].z, farthest = nearest;
        for (unsigned i = 1; i < 3; ++i) {
            if (vertices[i].z < nearest) nearest = vertices[i].z;
            if (vertices[i].z > farthest) farthest = vertices[i].z;
        }
        if (farthest <= (int64_t)nearest * 512) {
            GameRenderRasterTriangle triangle;
            int mode = any ? 2 : 1;
            int ok = 1;
            for (unsigned i = 0; i < 3; ++i) {
                ViewStatus status = project_raster_vertex(view, &vertices[i], nearest, &triangle.vertices[i], cache, mode);
                if (status == VIEW_RANGE && any) { ok = 0; break; }
                if (status != VIEW_OK) return status;
            }
            if (ok) {
                if (!capacity) return VIEW_CAPACITY;
                *out = triangle;
                *count = 1;
                return VIEW_OK;
            }
        }
    }
    return project_polygon_raster(view, vertices, out, capacity, count, cache, any);
}
'''


def fast_raster_loop(source):
    # Keep cold/rare helpers out of raster_triangle_core so the hot loop fits in
    # the 4 KiB SH-2 L1 cache, specialize clamp_span & flat_span for zero-stats
    # gameplay, skip duplicate depth pretests, batch scanline hooks, and enable
    # Fast detail mode (affine gentle-depth + 32-px perspective subspans).
    source = '''#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
#define RENDER_RASTER_NOINLINE __attribute__((noinline))
#define RENDER_RASTER_HOT __attribute__((noinline, optimize("O2")))
#define RENDER_RASTER_HOT_COMPACT __attribute__((noinline, optimize("O2", "no-thread-jumps")))
#define RENDER_RASTER_COLD __attribute__((noinline, optimize("Os")))
#elif defined(__GNUC__)
#define RENDER_RASTER_NOINLINE __attribute__((noinline))
#define RENDER_RASTER_HOT __attribute__((noinline))
#define RENDER_RASTER_HOT_COMPACT __attribute__((noinline))
#define RENDER_RASTER_COLD __attribute__((noinline))
#else
#define RENDER_RASTER_NOINLINE
#define RENDER_RASTER_HOT
#define RENDER_RASTER_HOT_COMPACT
#define RENDER_RASTER_COLD
#endif
''' + source

    source = replace_once(source, 'static void ordered_flat_span(', 'static RENDER_RASTER_COLD void ordered_flat_span(')
    source = replace_once(source, 'static void ordered_texture_span(', 'static RENDER_RASTER_COLD void ordered_texture_span(')
    source = replace_once(source, 'static void texture_span(', 'static RENDER_RASTER_COLD void texture_span(')
    source = replace_once(source, 'static void ordered_clamp_span(', 'static RENDER_RASTER_COLD void ordered_clamp_span(')
    source = replace_once(source, 'static RasterEdgeWalk edge_walk(', 'static RENDER_RASTER_COLD RasterEdgeWalk edge_walk(')
    source = replace_once(source, 'static int fully_depth_covered(', 'static RENDER_RASTER_COLD int fully_depth_covered(')
    source = replace_once(source, 'static int gradient(', 'static RENDER_RASTER_COLD int gradient(')
    source = replace_once(source, 'static int wide_valid(', '''static RENDER_RASTER_COLD unsigned ordered_skip_prefix(const RasterSurface *s, unsigned offset,
                                                       unsigned length, int32_t *z_io, int32_t dz)
{
    unsigned skip = 0;
    int32_t z = *z_io;
    while (!fragment_passes(s, s->depth + offset + skip, sample_depth(z))) {
        if (++skip == length) break;
        z += dz;
    }
    *z_io = z;
    return skip;
}

static RENDER_RASTER_COLD int wide_valid(''')

    # Guard stats writes inside ordered_*_span in case stats == NULL.
    source = source.replace(
        '    stats->written+=written;stats->rejected+=rejected;stats->masked+=masked;',
        '    if(stats){stats->written+=written;stats->rejected+=rejected;stats->masked+=masked;}',
    )
    source = source.replace(
        '    stats->written+=written;stats->rejected+=rejected;',
        '    if(stats){stats->written+=written;stats->rejected+=rejected;}',
    )

    # Replace flat_span with hot -O2 zero-stats path + cold stats helper.
    flat_start = source.index('static void flat_span(')
    flat_end = source.index('\nstatic RENDER_RASTER_COLD void ordered_texture_span(', flat_start)
    source = source[:flat_start] + '''static RENDER_RASTER_COLD void flat_span_stats(RasterSurface *s, unsigned offset, unsigned count,
                                               int32_t z, int32_t dz, uint8_t color, SpanStats *stats)
{
    uint8_t *out = s->color + offset;
    uint16_t *depth = s->depth + offset;
    uint32_t written = 0, rejected = 0;
    if (!dz) {
        uint16_t sample = sample_depth(z);
        while (count--) {
            if (sample < *depth) { *out = color; *depth = sample; written++; } else rejected++;
            out++; depth++;
        }
    } else {
        while (count--) {
            uint16_t sample = sample_depth(z);
            if (sample < *depth) { *out = color; *depth = sample; written++; } else rejected++;
            out++; depth++; z += dz;
        }
    }
    stats->written += written; stats->rejected += rejected;
}

static RENDER_RASTER_COLD void flat_span(RasterSurface *s, unsigned offset, unsigned count,
                                        int32_t z, int32_t dz, uint8_t color, SpanStats *stats)
{
    if (!count) return;
    if (game_raster_owners) {
        ordered_flat_span(s, offset, count, z, dz, color, stats);
        return;
    }
    if (stats) {
        flat_span_stats(s, offset, count, z, dz, color, stats);
        return;
    }
    uint8_t *out = s->color + offset;
    uint16_t *depth = s->depth + offset;
    if (!dz) {
        uint16_t sample = sample_depth(z);
        do {
            if (sample < *depth) { *out = color; *depth = sample; }
            ++out; ++depth;
        } while (--count);
        return;
    }
    int unclamped = 0;
    if ((uint32_t)z <= UINT32_C(16776704)) {
        uint32_t steps = count - 1u;
        uint32_t z_lim = steps <= 64u ? UINT32_C(0x00fffe00) : UINT32_C(0x00040000);
        if (!steps || (((uint32_t)dz + z_lim) <= (z_lim << 1) &&
                       (uint32_t)(z + dz * (int32_t)steps) <= UINT32_C(16776704))) {
            unclamped = 1;
        }
    }
    if (unclamped) {
        do {
            uint16_t sample = (uint16_t)((uint32_t)z >> 8);
            if (sample < *depth) { *out = color; *depth = sample; }
            ++out; ++depth; z += dz;
        } while (--count);
    } else {
        do {
            uint16_t sample = sample_depth(z);
            if (sample < *depth) { *out = color; *depth = sample; }
            ++out; ++depth; z += dz;
        } while (--count);
    }
}''' + source[flat_end:]

    # Replace clamp_span with hot -O2 16x16 specialization (zero variable shifts, zero stack spills)
    # plus a cold generic fallback for non-16x16 or stats-enabled callers.
    clamp_start = source.index('static void clamp_span(')
    clamp_end = source.index('\nstatic void sampled_span(', clamp_start)
    source = source[:clamp_start] + '''static inline unsigned pow2_shift(unsigned width)
{
    unsigned shift = 0;
    if (width >= 16u) { shift += 4u; width >>= 4; }
    if (width >= 4u) { shift += 2u; width >>= 2; }
    if (width >= 2u) { shift += 1u; }
    return shift;
}

static RENDER_RASTER_COLD void clamp_span_generic(RasterSurface *s, unsigned offset, unsigned count,
                                                  int32_t u, int32_t v, int32_t du, int32_t dv,
                                                  int32_t z, int32_t dz, const RasterTexture *texture,
                                                  SpanStats *stats)
{
    uint8_t *out = s->color + offset;
    uint16_t *depth = s->depth + offset;
    const uint8_t *texels = texture->pixels;
    unsigned width = texture->width, height = texture->height;
    unsigned row_shift = pow2_shift(width);
    uint32_t written = 0, rejected = 0, masked = 0;
    while (count--) {
        uint16_t sample = sample_depth(z);
        if (sample < *depth) {
            unsigned x = (uint32_t)u >> 16, y = (uint32_t)v >> 16;
            if (x >= width) x = u < 0 ? 0u : width - 1u;
            if (y >= height) y = v < 0 ? 0u : height - 1u;
            uint8_t color = texels[(y << row_shift) + x];
            if ((texture->masked & RASTER_TEXTURE_MASK_ZERO) && !color) masked++;
            else { *out = color; *depth = sample; written++; }
        } else rejected++;
        out++; depth++; u += du; v += dv; z += dz;
    }
    if (stats) { stats->written += written; stats->rejected += rejected; stats->masked += masked; }
}

static RENDER_RASTER_HOT_COMPACT void fast_span_16_opaque_asm(
    uint8_t *out, uint16_t *depth, uint32_t cnt, const int32_t params[6], const uint8_t *texels)
{
    int32_t su = params[0], sv = params[1] << 4, sz = params[2];
    int32_t du = params[3], dv = params[4] << 4, dz = params[5];
#if defined(__sh__) && defined(__GNUC__)
    uint32_t t0, t1;
    __asm__ volatile(
        "1:\\n\\t"
        "mov    %[z], %[t0]\\n\\t"
        "mov.w  @%[depth], %[t1]\\n\\t"
        "shlr8  %[t0]\\n\\t"
        "extu.w %[t1], %[t1]\\n\\t"
        "cmp/hs %[t1], %[t0]\\n\\t"
        "bt.s   2f\\n\\t"
        "add    %[dz], %[z]\\n\\t"
        "mov    %[v], r0\\n\\t"
        "shlr16 r0\\n\\t"
        "and    #0xf0, r0\\n\\t"
        "mov    %[u], %[t1]\\n\\t"
        "shlr16 %[t1]\\n\\t"
        "add    %[t1], r0\\n\\t"
        "mov.b  @(r0, %[tex]), %[t1]\\n\\t"
        "mov.w  %[t0], @%[depth]\\n\\t"
        "mov.b  %[t1], @%[out]\\n\\t"
        "2:\\n\\t"
        "add    #1, %[out]\\n\\t"
        "add    #2, %[depth]\\n\\t"
        "add    %[du], %[u]\\n\\t"
        "dt     %[cnt]\\n\\t"
        "bf.s   1b\\n\\t"
        "add    %[dv], %[v]\\n\\t"
        : [out] "+r"(out), [depth] "+r"(depth), [cnt] "+r"(cnt),
          [u] "+r"(su), [v] "+r"(sv), [z] "+r"(sz),
          [t0] "=&r"(t0), [t1] "=&r"(t1)
        : [tex] "r"(texels), [du] "r"(du), [dv] "r"(dv), [dz] "r"(dz)
        : "r0", "t", "memory"
    );
#else
    do {
        uint16_t sample = (uint16_t)((uint32_t)sz >> 8);
        if (sample < *depth) {
            *out = texels[(((uint32_t)sv >> 16) & 0xf0u) + ((uint32_t)su >> 16)];
            *depth = sample;
        }
        ++out; ++depth; su += du; sv += dv; sz += dz;
    } while (--cnt);
#endif
}

static RENDER_RASTER_COLD void clamp_span(RasterSurface *s, unsigned offset, unsigned count,
                                         int32_t u, int32_t v, int32_t du, int32_t dv,
                                         int32_t z, int32_t dz, const RasterTexture *texture,
                                         SpanStats *stats)
{
    if (!count) return;
    if (game_raster_owners) {
        ordered_clamp_span(s, offset, count, u, v, du, dv, z, dz, texture, stats);
        return;
    }
    if (stats || texture->width != 16u || texture->height != 16u) {
        clamp_span_generic(s, offset, count, u, v, du, dv, z, dz, texture, stats);
        return;
    }
    uint8_t *out = s->color + offset;
    uint16_t *depth = s->depth + offset;
    const uint8_t *texels = texture->pixels;
    int unclamped = 0;
    if ((uint32_t)u < (16u << 16) && (uint32_t)v < (16u << 16) && (uint32_t)z <= UINT32_C(16776704)) {
        uint32_t steps = count - 1u;
        if (!steps) {
            unclamped = 1;
        } else if (((uint32_t)du + UINT32_C(0x000fffff)) <= UINT32_C(0x001ffffe) &&
                   ((uint32_t)dv + UINT32_C(0x000fffff)) <= UINT32_C(0x001ffffe)) {
            uint32_t z_lim = steps <= 64u ? UINT32_C(0x00fffe00) : UINT32_C(0x00040000);
            if (((uint32_t)dz + z_lim) <= (z_lim << 1)) {
                int32_t s_steps = (int32_t)steps;
                int32_t u_end = u + du * s_steps;
                int32_t v_end = v + dv * s_steps;
                int32_t z_end = z + dz * s_steps;
                if ((uint32_t)u_end < (16u << 16) && (uint32_t)v_end < (16u << 16) &&
                    (uint32_t)z_end <= UINT32_C(16776704)) {
                    unclamped = 1;
                }
            }
        }
    }
    if (!(texture->masked & RASTER_TEXTURE_MASK_ZERO)) {
        if (unclamped) {
            int32_t params[6] = {u, v, z, du, dv, dz};
            fast_span_16_opaque_asm(out, depth, count, params, texels);
            return;
        }
        do {
            uint16_t sample = sample_depth(z);
            if (sample < *depth) {
                unsigned x = (uint32_t)u >> 16, y = (uint32_t)v >> 16;
                if (x >= 16u) x = u < 0 ? 0u : 15u;
                if (y >= 16u) y = v < 0 ? 0u : 15u;
                *out = texels[(y << 4) + x];
                *depth = sample;
            }
            ++out; ++depth; u += du; v += dv; z += dz;
        } while (--count);
        return;
    }
    if (unclamped) {
#if defined(__sh__) && defined(__GNUC__)
        int32_t sv = v << 4, sdv = dv << 4;
        uint32_t t0, t1;
        __asm__ volatile(
            "1:\\n\\t"
            "mov    %[z], %[t0]\\n\\t"
            "mov.w  @%[depth], %[t1]\\n\\t"
            "shlr8  %[t0]\\n\\t"
            "extu.w %[t1], %[t1]\\n\\t"
            "cmp/hs %[t1], %[t0]\\n\\t"
            "bt.s   2f\\n\\t"
            "add    %[dz], %[z]\\n\\t"
            "mov    %[v], r0\\n\\t"
            "shlr16 r0\\n\\t"
            "and    #0xf0, r0\\n\\t"
            "mov    %[u], %[t1]\\n\\t"
            "shlr16 %[t1]\\n\\t"
            "add    %[t1], r0\\n\\t"
            "mov.b  @(r0, %[tex]), %[t1]\\n\\t"
            "tst    %[t1], %[t1]\\n\\t"
            "bt     2f\\n\\t"
            "mov.w  %[t0], @%[depth]\\n\\t"
            "mov.b  %[t1], @%[out]\\n\\t"
            "2:\\n\\t"
            "add    #1, %[out]\\n\\t"
            "add    #2, %[depth]\\n\\t"
            "add    %[du], %[u]\\n\\t"
            "dt     %[cnt]\\n\\t"
            "bf.s   1b\\n\\t"
            "add    %[dv], %[v]\\n\\t"
            : [out] "+r"(out), [depth] "+r"(depth), [cnt] "+r"(count),
              [u] "+r"(u), [v] "+r"(sv), [z] "+r"(z),
              [t0] "=&r"(t0), [t1] "=&r"(t1)
            : [tex] "r"(texels), [du] "r"(du), [dv] "r"(sdv), [dz] "r"(dz)
            : "r0", "t", "memory"
        );
#else
        do {
            uint16_t sample = (uint16_t)((uint32_t)z >> 8);
            if (sample < *depth) {
                uint8_t color = texels[(((uint32_t)v >> 12) & 0xf0u) + ((uint32_t)u >> 16)];
                if (color) { *out = color; *depth = sample; }
            }
            ++out; ++depth; u += du; v += dv; z += dz;
        } while (--count);
#endif
        return;
    }
    do {
        uint16_t sample = sample_depth(z);
        if (sample < *depth) {
            unsigned x = (uint32_t)u >> 16, y = (uint32_t)v >> 16;
            if (x >= 16u) x = u < 0 ? 0u : 15u;
            if (y >= 16u) y = v < 0 ? 0u : 15u;
            uint8_t color = texels[(y << 4) + x];
            if (color) { *out = color; *depth = sample; }
        }
        ++out; ++depth; u += du; v += dv; z += dz;
    } while (--count);
}''' + source[clamp_end:]

    # Update wide_valid to respect Fast mode 32-pixel span step.
    source = replace_once(
        source,
        '''            if(mode==RASTER_PERSPECTIVE_16)for(used=0;used<count;used+=16) {
                unsigned length=count-used<16 ? count-used : 16;''',
        '''            unsigned span_step = game_raster_fast_mode ? 32u : 16u;
            if(mode==RASTER_PERSPECTIVE_16)for(used=0;used<count;used+=span_step) {
                unsigned length=count-used<span_step ? count-used : span_step;''',
    )

    banked = 'const GameBankChart *chart,' in source
    if banked:
        source = replace_once(
            source,
            '''static RasterStatus raster_triangle_core(RasterSurface *s, const RasterVertex input[3], unsigned mode,
                                         uint8_t flat_color, const RasterTexture *texture,
                                         const GameBankChart *chart, RasterStats *stats,
                                         const RasterHooks *hooks)''',
            '''static RENDER_RASTER_COLD RasterStatus raster_triangle_core(RasterSurface *s, const RasterVertex input[3], unsigned mode,
                                         uint8_t flat_color, const RasterTexture *texture,
                                         const GameBankChart *chart, RasterStats *stats,
                                         const RasterHooks *hooks, int skip_pretest)''',
        )
    else:
        source = replace_once(
            source,
            '''RasterStatus raster_triangle(RasterSurface *s,const RasterVertex input[3],unsigned mode,
                            uint8_t flat_color,const RasterTexture *texture,RasterStats *stats,
                            const RasterHooks *hooks)''',
            '''static RENDER_RASTER_COLD RasterStatus raster_triangle_core(RasterSurface *s, const RasterVertex input[3], unsigned mode,
                                         uint8_t flat_color, const RasterTexture *texture,
                                         RasterStats *stats, const RasterHooks *hooks, int skip_pretest)''',
        )

    # Skip duplicate depth pretest when caller already ran game_render_cached_depth_covered,
    # and promote gentle-depth triangles (max_z <= 1.5*min_z <=> min_q >= 699051) to affine in Fast mode.
    source = replace_once(
        source,
        '    for(i=0;i<3;i++) {\n        v[i]=input[i];',
        '#if defined(__GNUC__) && !defined(__clang__)\n#pragma GCC unroll 1\n#endif\n    for(i=0;i<3;i++) {\n        v[i]=input[i];',
    )
    source = replace_once(
        source,
        '    for(i=0;i<3;i++) {\n        const RasterVertex *b=&v[(i+1)%3];',
        '#if defined(__GNUC__) && !defined(__clang__)\n#pragma GCC unroll 1\n#endif\n    for(i=0;i<3;i++) {\n        const RasterVertex *b=&v[(i+1)%3];',
    )
    source = replace_once(
        source,
        '    if (mode != RASTER_FLAT) {\n        for (i = 0; i < 3; ++i) {',
        '    if (mode != RASTER_FLAT) {\n#if defined(__GNUC__) && !defined(__clang__)\n#pragma GCC unroll 1\n#endif\n        for (i = 0; i < 3; ++i) {',
    )
    source = replace_once(
        source,
        '    if (fully_depth_covered(s, v, x0, y0, x1, y1)) return RASTER_OK;',
        '''    if (!skip_pretest && fully_depth_covered(s, v, x0, y0, x1, y1)) return RASTER_OK;
    if (mode == RASTER_PERSPECTIVE_16 && game_raster_fast_mode &&
        v[0].q >= 699051 && v[1].q >= 699051 && v[2].q >= 699051) {
        mode = RASTER_AFFINE;
    }''',
    )

    # Hoist game_raster_owners test outside the scanline loop.
    source = replace_once(
        source,
        '    RasterEdgeWalk walk[3];',
        '    const int has_owners = game_raster_owners != 0;\n    RasterEdgeWalk walk[3];',
    )
    source = replace_once(
        source,
        'if(!game_raster_owners && sample_depth(value[3])>=s->depth[offset]) {',
        'if(!has_owners && sample_depth(value[3])>=s->depth[offset]) {',
    )

    # Pass stats ? &span : 0 to flat_span and sampled_span, support deferred bank binding
    # in RASTER_AFFINE (for Fast mode), and use 32-pixel perspective subspans in Fast mode.
    if banked:
        affine_call = '''        else if (mode == RASTER_AFFINE) {
            if (count) {
                if (chart && !texture->pixels) {
                    bound = *texture;
                    bound.pixels = world_banked_texture_pixels(chart);
                    if (!bound.pixels) return RASTER_INVALID;
                    texture = &bound;
                }
                sampled_span(s, offset, count, value[0], value[1], step[0], step[1], value[3], step[3], texture, stats ? &span : 0);
            }
        }'''
    else:
        affine_call = '''        else if (mode == RASTER_AFFINE) {
            if (count) sampled_span(s, offset, count, value[0], value[1], step[0], step[1], value[3], step[3], texture, stats ? &span : 0);
        }'''

    source = replace_once(
        source,
        '        if(mode==RASTER_FLAT)flat_span(s,offset,count,value[3],step[3],flat_color,&span);\n'
        '        else if(mode==RASTER_AFFINE)sampled_span(s,offset,count,value[0],value[1],step[0],step[1],value[3],step[3],texture,&span);',
        '        if (mode == RASTER_FLAT) flat_span(s, offset, count, value[3], step[3], flat_color, stats ? &span : 0);\n'
        + affine_call,
    )
    source = replace_once(
        source,
        '''                if (game_raster_owners) {
                    while (!fragment_passes(s, s->depth + offset + skip, sample_depth(z))) {
                        if (++skip == length) break;
                        z += step[3];
                    }
                    span.rejected += skip;
                    if (skip == length) goto advance_block;
                }''',
        '''                if (has_owners) {
                    skip = ordered_skip_prefix(s, offset, length, &z, step[3]);
                    if (stats) span.rejected += skip;
                    if (skip == length) goto advance_block;
                }''',
    )
    source = replace_once(
        source,
        '                length = count < 16 ? count : 16;',
        '                unsigned span_step = game_raster_fast_mode ? 32u : 16u;\n'
        '                length = count < span_step ? count : span_step;',
    )
    source = replace_once(
        source,
        'sampled_span(s, offset + skip, length - skip, pu, pv, du, dv, z, step[3], texture, &span);',
        'sampled_span(s, offset + skip, length - skip, pu, pv, du, dv, z, step[3], texture, stats ? &span : 0);',
    )
    source = replace_once(
        source,
        '        rejected+=span.rejected;masked+=span.masked;written+=span.written;\n'
        '        for(i=0;i<3;i++)e[i]+=ey[i];\n'
        '        for(i=0;i<a;i++)g[i].start+=g[i].dy;\n'
        '        g[3].start+=g[3].dy;progress(hooks);',
        '        if (stats) { rejected += span.rejected; masked += span.masked; written += span.written; }\n'
        '        for (i = 0; i < 3; i++) e[i] += ey[i];\n'
        '        for (i = 0; i < a; i++) g[i].start += g[i].dy;\n'
        '        g[3].start += g[3].dy;\n'
        '        if (!((unsigned)(y - y0) & 7u)) progress(hooks);',
    )

    fast_dda_block = '''
typedef struct {
    int32_t x;
    int32_t dx;
} FastEdge;

typedef struct {
    int32_t start;
    int32_t dx;
    int32_t dy;
} FastGrad;

typedef struct {
    int32_t dx10, dy10, dx20, dy20;
    int32_t ox_q4, oy_q4;
    uint32_t span_w, span_h;
    GameRenderRecip32 inv_area;
} FastGradCtx;

typedef struct {
    const RasterVertex *vt, *vm, *vb;
    int y_start, y_mid, y_end;
    int x_base, x_end;
    int mid_right;
    int z_unclamped;
    FastGrad gz;
} FastTriBase;

typedef struct {
    FastGrad u, v;
} FastUvGrad;

static inline int fast_floor16(int32_t n)
{
    return (int)((uint32_t)(n + 16384) >> 4) - 1024;
}

static inline uint32_t fast_lsr32_15(uint32_t v, unsigned s)
{
    if (s & 8u) v >>= 8;
    if (s & 4u) v >>= 4;
    if (s & 2u) v >>= 2;
    if (s & 1u) v >>= 1;
    return v;
}

static inline int32_t fast_shr32_15(int32_t v, unsigned s)
{
    int neg = v < 0;
    uint32_t mag = fast_lsr32_15(neg ? 0u - (uint32_t)v : (uint32_t)v, s);
    return neg ? -(int32_t)mag : (int32_t)mag;
}

static inline int32_t fast_mul_shr16(int32_t a, int32_t b)
{
    int64_t p = (int64_t)a * b;
    uint32_t hi = (uint32_t)(p >> 32);
    uint32_t lo = (uint32_t)p;
    return (int32_t)((hi << 16) | (lo >> 16));
}

static inline int32_t fast_mul_shr24(int32_t a, int32_t b)
{
    int64_t p = (int64_t)a * b;
    uint32_t hi = (uint32_t)(p >> 32);
    uint32_t lo = (uint32_t)p;
    return (int32_t)((hi << 8) | (lo >> 24));
}

static const uint32_t fast_span_recip_32_63[32] = {
    UINT32_C(0x08000000), UINT32_C(0x07c1f07d), UINT32_C(0x07878788), UINT32_C(0x07507508),
    UINT32_C(0x071c71c8), UINT32_C(0x06eb3e46), UINT32_C(0x06bca1b0), UINT32_C(0x06906907),
    UINT32_C(0x06666667), UINT32_C(0x063e7064), UINT32_C(0x06186187), UINT32_C(0x05f417d1),
    UINT32_C(0x05d1745e), UINT32_C(0x05b05b06), UINT32_C(0x0590b217), UINT32_C(0x0572620b),
    UINT32_C(0x05555556), UINT32_C(0x0539782a), UINT32_C(0x051eb852), UINT32_C(0x05050506),
    UINT32_C(0x04ec4ec5), UINT32_C(0x04d4873f), UINT32_C(0x04bda130), UINT32_C(0x04a7904b),
    UINT32_C(0x04924925), UINT32_C(0x047dc120), UINT32_C(0x0469ee59), UINT32_C(0x0456c798),
    UINT32_C(0x04444445), UINT32_C(0x04325c54), UINT32_C(0x04210843), UINT32_C(0x04104105),
};

static RENDER_RASTER_HOT_COMPACT int32_t fast_div_span_inline(int32_t delta, unsigned d)
{
    if (d <= 1u) return delta;
    int neg = delta < 0;
    uint32_t mag = neg ? 0u - (uint32_t)delta : (uint32_t)delta;
    uint32_t q;
    if (d < 64u && mag < UINT32_C(0x06000000)) {
        uint32_t r = d < 32u ? game_render_span_recip_q32[d] : fast_span_recip_32_63[d - 32u];
        q = (uint32_t)(((uint64_t)mag * r) >> 32);
    } else {
        return game_render_div_span(delta, d);
    }
    return neg ? -(int32_t)q : (int32_t)q;
}

static RENDER_RASTER_HOT int32_t fast_grad_div(int64_t num, const GameRenderRecip32 *inv, int *ok)
{
    int neg = num < 0;
    uint64_t mag = neg ? 0u - (uint64_t)num : (uint64_t)num;
    uint32_t mag_hi = (uint32_t)(mag >> 32);
    uint32_t mag_lo = (uint32_t)mag;
    uint32_t lim_hi = inv->denominator >> 5;
    uint32_t lim_lo = inv->denominator << 27;
    if (mag_hi > lim_hi || (mag_hi == lim_hi && mag_lo >= lim_lo)) {
        *ok = 0;
        return 0;
    }
    uint32_t sh_hi, sh_lo;
    game_render_shl64_parts(mag, inv->shift, &sh_hi, &sh_lo);
    uint64_t hi = (uint64_t)sh_hi * inv->reciprocal;
    uint64_t lo = (uint64_t)sh_lo * inv->reciprocal;
    uint64_t sum = hi + (uint32_t)(lo >> 32);
    uint32_t q = ((uint32_t)(sum >> 32) << 2) | ((uint32_t)sum >> 30);
    return neg ? -(int32_t)q : (int32_t)q;
}

static RENDER_RASTER_COLD int fast_grad_check_wide(int32_t st, int32_t gx, int32_t gy,
                                                   uint32_t span_w, uint32_t span_h)
{
    int64_t dw = (int64_t)gx * (int32_t)span_w;
    int64_t dh = (int64_t)gy * (int32_t)span_h;
    int64_t c1 = (int64_t)st + dw;
    int64_t c2 = (int64_t)st + dh;
    int64_t c3 = c1 + dh;
    return !(dw < INT32_MIN || dw > INT32_MAX ||
             dh < INT32_MIN || dh > INT32_MAX ||
             c1 < INT32_MIN || c1 > INT32_MAX ||
             c2 < INT32_MIN || c2 > INT32_MAX ||
             c3 < INT32_MIN || c3 > INT32_MAX);
}

static inline int fast_grad_finish(FastGrad *g, int32_t a0, int32_t gx, int32_t gy,
                                   int32_t ox_q4, int32_t oy_q4,
                                   uint32_t span_w, uint32_t span_h)
{
    int64_t off = (int64_t)gx * ox_q4 + (int64_t)gy * oy_q4;
    uint32_t off_hi = (uint32_t)(off >> 32);
    if (off_hi + 4u >= 8u) return 0;
    int32_t delta = (int32_t)((off_hi << 28) | ((uint32_t)off >> 4));
    int32_t st;
    if (a0) {
        int64_t st64 = (int64_t)a0 + delta;
        if (st64 < INT32_MIN || st64 > INT32_MAX) return 0;
        st = (int32_t)st64;
    } else {
        st = delta;
    }
    uint32_t abs_gx = gx < 0 ? 0u - (uint32_t)gx : (uint32_t)gx;
    uint32_t abs_gy = gy < 0 ? 0u - (uint32_t)gy : (uint32_t)gy;
    /* raster_surface_valid guarantees span_w <= 320 and span_h <= 224, so
       |st| <= 2^29 and |gx|,|gy| < 2^21 guarantee |st| + |gx|*w + |gy|*h < 2^31. */
    if ((abs_gx | abs_gy) >= UINT32_C(2097152) ||
        ((uint32_t)st + UINT32_C(536870912)) > UINT32_C(1073741824)) {
        if (!fast_grad_check_wide(st, gx, gy, span_w, span_h)) return 0;
    }
    g->start = st;
    g->dx = gx;
    g->dy = gy;
    return 1;
}

static RENDER_RASTER_HOT_COMPACT int fast_grad_init(FastGrad *g, const FastGradCtx *c,
                                                    int32_t a0, int32_t a1, int32_t a2)
{
    if (a0 == a1 && a0 == a2) {
        g->start = a0;
        g->dx = 0;
        g->dy = 0;
        return 1;
    }
    int32_t da1 = a1 - a0;
    int32_t da2 = a2 - a0;
    int64_t nx = ((int64_t)da1 * c->dy20 - (int64_t)da2 * c->dy10) * 16;
    int64_t ny = ((int64_t)c->dx10 * da2 - (int64_t)c->dx20 * da1) * 16;
    int ok = 1;
    int32_t gx = fast_grad_div(nx, &c->inv_area, &ok);
    int32_t gy = fast_grad_div(ny, &c->inv_area, &ok);
    if (!ok) return 0;
    return fast_grad_finish(g, a0, gx, gy, c->ox_q4, c->oy_q4, c->span_w, c->span_h);
}

static RENDER_RASTER_COLD int32_t fast_mul_r30_z_small(int32_t num, int32_t r30, unsigned ls, int *ok)
{
    int64_t p = (int64_t)num * r30;
    int32_t hi = (int32_t)(p >> 32);
    uint32_t lo = (uint32_t)p;
    if (ls & 8u) {
        if ((uint32_t)(hi + 8388608) >= 16777216u) { *ok = 0; return 0; }
        hi = (int32_t)(((uint32_t)hi << 8) | (lo >> 24));
        lo <<= 8;
    }
    if (ls & 4u) {
        if ((uint32_t)(hi + 134217728) >= 268435456u) { *ok = 0; return 0; }
        hi = (int32_t)(((uint32_t)hi << 4) | (lo >> 28));
        lo <<= 4;
    }
    if (ls & 2u) {
        if ((uint32_t)(hi + 536870912) >= 1073741824u) { *ok = 0; return 0; }
        hi = (int32_t)(((uint32_t)hi << 2) | (lo >> 30));
        lo <<= 2;
    }
    if (ls & 1u) {
        if ((uint32_t)(hi + 1073741824) >= 2147483648u) { *ok = 0; return 0; }
        hi = (int32_t)(((uint32_t)hi << 1) | (lo >> 31));
    }
    return hi;
}

static RENDER_RASTER_HOT_COMPACT int fast_z_grad(FastTriBase *b, const FastGradCtx *c,
                                                 uint32_t d0, uint32_t d1_d2)
{
    uint32_t d1 = d1_d2 >> 16;
    uint32_t d2 = d1_d2 & 0xffffu;
    if (d0 == d1 && d0 == d2) {
        b->gz.start = (int32_t)(d0 << 8);
        b->gz.dx = 0;
        b->gz.dy = 0;
        b->z_unclamped = (d0 <= 65534u);
        return 1;
    }
    int32_t dz10 = (int32_t)d1 - (int32_t)d0;
    int32_t dz20 = (int32_t)d2 - (int32_t)d0;
    int32_t nzx = dz10 * c->dy20 - dz20 * c->dy10;
    int32_t nzy = c->dx10 * dz20 - c->dx20 * dz10;
    int32_t r30 = (int32_t)c->inv_area.reciprocal;
    unsigned lz = c->inv_area.shift;
    int32_t gx, gy;
    if (lz <= 18u) {
        unsigned rs = 18u - lz;
        gx = fast_shr32_15((int32_t)(((int64_t)nzx * r30) >> 32), rs);
        gy = fast_shr32_15((int32_t)(((int64_t)nzy * r30) >> 32), rs);
    } else {
        int ok = 1;
        unsigned ls = lz - 18u;
        gx = fast_mul_r30_z_small(nzx, r30, ls, &ok);
        gy = fast_mul_r30_z_small(nzy, r30, ls, &ok);
        if (!ok) return 0;
    }
    if (!fast_grad_finish(&b->gz, (int32_t)(d0 << 8), gx, gy, c->ox_q4, c->oy_q4, c->span_w, c->span_h))
        return 0;
    int32_t zw = gx * (int32_t)(c->span_w - 1u);
    int32_t zh = gy * (int32_t)(c->span_h - 1u);
    int32_t st = b->gz.start;
    int32_t z10 = st + zw;
    int32_t z01 = st + zh;
    int32_t z11 = z10 + zh;
    b->z_unclamped = ((uint32_t)st  <= UINT32_C(16776704) &&
                      (uint32_t)z10 <= UINT32_C(16776704) &&
                      (uint32_t)z01 <= UINT32_C(16776704) &&
                      (uint32_t)z11 <= UINT32_C(16776704));
    return 1;
}

static RENDER_RASTER_HOT_COMPACT int fast_unit_uv_grads(FastUvGrad *uv, const FastGradCtx *c)
{
    int32_t dx10 = c->dx10, dy10 = c->dy10, dx20 = c->dx20, dy20 = c->dy20;
    int32_t r30 = (int32_t)c->inv_area.reciprocal;
    unsigned lz = c->inv_area.shift;
    int32_t ux, uy, vx, vy;
    if (lz <= 14u) {
        int32_t inv = (int32_t)fast_lsr32_15((uint32_t)r30, 14u - lz);
        ux = (int32_t)(((int64_t)( dy20 * 256) * inv) >> 32);
        uy = (int32_t)(((int64_t)(-dx20 * 256) * inv) >> 32);
        vx = (int32_t)(((int64_t)(-dy10 * 256) * inv) >> 32);
        vy = (int32_t)(((int64_t)( dx10 * 256) * inv) >> 32);
    } else if (lz <= 22u) {
        int32_t inv = (int32_t)fast_lsr32_15((uint32_t)r30, 22u - lz);
        ux = (int32_t)(((int64_t)( dy20 * 65536) * inv) >> 32);
        uy = (int32_t)(((int64_t)(-dx20 * 65536) * inv) >> 32);
        vx = (int32_t)(((int64_t)(-dy10 * 65536) * inv) >> 32);
        vy = (int32_t)(((int64_t)( dx10 * 65536) * inv) >> 32);
    } else {
        int32_t inv = (int32_t)fast_lsr32_15((uint32_t)r30, 30u - lz);
        int64_t pux = (int64_t) dy20 * inv;
        int64_t puy = (int64_t)-dx20 * inv;
        int64_t pvx = (int64_t)-dy10 * inv;
        int64_t pvy = (int64_t) dx10 * inv;
        int32_t hux = (int32_t)(pux >> 32), huy = (int32_t)(puy >> 32);
        int32_t hvx = (int32_t)(pvx >> 32), hvy = (int32_t)(pvy >> 32);
        if (((uint32_t)(hux + 128) | (uint32_t)(huy + 128) |
             (uint32_t)(hvx + 128) | (uint32_t)(hvy + 128)) >= 256u)
            return 0;
        ux = (int32_t)(((uint32_t)hux << 24) | ((uint32_t)pux >> 8));
        uy = (int32_t)(((uint32_t)huy << 24) | ((uint32_t)puy >> 8));
        vx = (int32_t)(((uint32_t)hvx << 24) | ((uint32_t)pvx >> 8));
        vy = (int32_t)(((uint32_t)hvy << 24) | ((uint32_t)pvy >> 8));
    }
    return fast_grad_finish(&uv->u, 0, ux, uy, c->ox_q4, c->oy_q4, c->span_w, c->span_h) &&
           fast_grad_finish(&uv->v, 0, vx, vy, c->ox_q4, c->oy_q4, c->span_w, c->span_h);
}

static RENDER_RASTER_HOT_COMPACT void fast_init_edge(const RasterVertex *a, const RasterVertex *b,
                                                     int y0, FastEdge *out)
{
    int32_t dx = b->x - a->x;
    int32_t dy = b->y - a->y;
    int32_t step = game_render_edge_step(dx, (uint32_t)dy);
    if (dx < 0) {
        int32_t target = dx * 65536;
        while (step * dy > target) --step;
    }
    int32_t dy0 = y0 * 16 + 8 - a->y;
    out->x = (a->x - 8) * 4096 + 65535 + ((step * dy0) >> 4);
    out->dx = step;
}

static RENDER_RASTER_COLD void fast_persp_uv_cold(int32_t uq, int32_t vq, int32_t q,
                                                  int32_t *pu, int32_t *pv)
{
    GameRenderRecip32 inv = game_render_recip32((uint32_t)q);
    *pu = (int32_t)game_render_recip32_div((int64_t)uq * 65536, inv);
    *pv = (int32_t)game_render_recip32_div((int64_t)vq * 65536, inv);
}

static RENDER_RASTER_HOT void fast_persp_uv(int32_t uq, int32_t vq, int32_t q, int32_t *pu, int32_t *pv)
{
    int32_t u, v;
    if ((uint32_t)(q - 512) < (UINT32_C(1) << 24) - 512u) {
        uint32_t q_norm = 0;
        unsigned lz = game_render_norm32((uint32_t)q, &q_norm);
        unsigned k = (q_norm >> 23) & 255u;
        uint32_t y0 = game_render_recip256[k];
        uint32_t y1 = k < 255u ? game_render_recip256[k + 1u] : 32768u;
        uint32_t frac = (q_norm >> 15) & 255u;
        uint32_t inv_q = y0 - (((y0 - y1) * frac) >> 8);
        unsigned sh = lz - 7u;
        if (sh & 8u) inv_q <<= 8;
        if (sh & 4u) inv_q <<= 4;
        if (sh & 2u) inv_q <<= 2;
        if (sh & 1u) inv_q <<= 1;
        u = fast_mul_shr24(uq, (int32_t)inv_q);
        v = fast_mul_shr24(vq, (int32_t)inv_q);
    } else {
        fast_persp_uv_cold(uq, vq, q, &u, &v);
    }
    const uint32_t lim = 16u << 16;
    if ((uint32_t)u >= lim) u = u < 0 ? 0 : (int32_t)(lim - 1u);
    if ((uint32_t)v >= lim) v = v < 0 ? 0 : (int32_t)(lim - 1u);
    *pu = u;
    *pv = v;
}

static inline int32_t fast_div_step(int32_t v, unsigned span_step)
{
    int neg = v < 0;
    uint32_t mag = (neg ? 0u - (uint32_t)v : (uint32_t)v) >> 4;
    if (span_step >= 32u) mag >>= 1;
    if (span_step == 64u) mag >>= 1;
    return neg ? -(int32_t)mag : (int32_t)mag;
}

static RENDER_RASTER_HOT_COMPACT RasterStatus fast_persp_span(
    RasterSurface *s, unsigned offset, unsigned count,
    int32_t uq, int32_t vq, int32_t q,
    int32_t duq, int32_t dvq, int32_t dq,
    int32_t z, int32_t dz, const RasterTexture *texture, int z_unclamped)
{
    const unsigned base_step = s->width <= 80u ? 64u : (game_raster_fast_mode ? 32u : 16u);
    const uint32_t abs_dq_px = dq < 0 ? 0u - (uint32_t)dq : (uint32_t)dq;
    const int fast_opaque = !(texture->masked & RASTER_TEXTURE_MASK_ZERO);
    int have_start = 0;
    int have_prev_step = 0;
    int32_t pu0 = 0, pv0 = 0;
    int32_t prev_du = 0, prev_dv = 0;
    while (count) {
        if (z_unclamped) {
            if ((uint16_t)((uint32_t)z >> 8) >= s->depth[offset]) {
                do {
                    ++offset; --count;
                    uq += duq; vq += dvq; q += dq; z += dz;
                } while (count && (uint16_t)((uint32_t)z >> 8) >= s->depth[offset]);
                if (!count) break;
                have_start = 0;
                have_prev_step = 0;
            }
        } else if (sample_depth(z) >= s->depth[offset]) {
            do {
                ++offset; --count;
                uq += duq; vq += dvq; q += dq; z += dz;
            } while (count && sample_depth(z) >= s->depth[offset]);
            if (!count) break;
            have_start = 0;
            have_prev_step = 0;
        }
        int32_t q_cur = q < 1024 ? 1024 : q;
        if (!have_start) {
            fast_persp_uv(uq, vq, q_cur, &pu0, &pv0);
            have_start = 1;
        }
        /* Adaptive lossless perspective subspan: use 64/32 px when |dq/q| across the
           subspan is <= 25% (sub-texel exact on 16x16 charts; exact 16 px on steep walls). */
        unsigned span_step = base_step;
        if (span_step < 64u) {
            uint32_t q_lim = (uint32_t)q_cur >> 2;
            if ((abs_dq_px << 6) <= q_lim) span_step = 64u;
            else if (span_step < 32u && (abs_dq_px << 5) <= q_lim) span_step = 32u;
        }
        unsigned seg_len;
        int32_t du = 0, dv = 0;
        int32_t pu1 = pu0, pv1 = pv0;
        int32_t uq1 = uq, vq1 = vq, q1 = q;
        int last_seg = 0;
        int used_prev_step = 0;
        if (count > span_step) {
            seg_len = span_step;
            int32_t sstep = (int32_t)span_step;
            uq1 = uq + duq * sstep;
            vq1 = vq + dvq * sstep;
            q1  = q  + dq  * sstep;
            fast_persp_uv(uq1, vq1, q1 < 1024 ? 1024 : q1, &pu1, &pv1);
            du = fast_div_step(pu1 - pu0, span_step);
            dv = fast_div_step(pv1 - pv0, span_step);
            prev_du = du;
            prev_dv = dv;
            have_prev_step = 1;
        } else {
            seg_len = count;
            last_seg = 1;
            if (count > 1u) {
                int32_t steps = (int32_t)(count - 1u);
                int32_t dq_span = dq * steps;
                q1 = q + dq_span;
                int32_t q1_safe = q1 < 1024 ? 1024 : q1;
                uint32_t abs_dq = dq_span < 0 ? 0u - (uint32_t)dq_span : (uint32_t)dq_span;
                if (have_prev_step && count <= 4u && q > 0 && abs_dq <= ((uint32_t)q >> 3)) {
                    du = prev_du;
                    dv = prev_dv;
                    used_prev_step = 1;
                } else {
                    fast_persp_uv(uq + duq * steps, vq + dvq * steps, q1_safe, &pu1, &pv1);
                    du = fast_div_span_inline(pu1 - pu0, count - 1u);
                    dv = fast_div_span_inline(pv1 - pv0, count - 1u);
                }
            }
        }
        int asm_ok = 0;
        if (fast_opaque) {
            int32_t s_steps = (int32_t)(seg_len - 1u);
            if (z_unclamped ||
                (((uint32_t)z | (uint32_t)(z + dz * s_steps)) < (65535u << 8))) {
                if (!used_prev_step ||
                    (((uint32_t)(pu0 + du * s_steps) | (uint32_t)(pv0 + dv * s_steps)) < (16u << 16))) {
                    asm_ok = 1;
                }
            }
        }
        if (asm_ok) {
            int32_t params[6] = {pu0, pv0, z, du, dv, dz};
            fast_span_16_opaque_asm(s->color + offset, s->depth + offset, seg_len, params, texture->pixels);
        } else {
            clamp_span(s, offset, seg_len, pu0, pv0, du, dv, z, dz, texture, 0);
        }
        if (last_seg) break;
        offset += seg_len;
        count -= seg_len;
        uq = uq1;
        vq = vq1;
        q = q1;
        z += dz * (int32_t)seg_len;
        pu0 = pu1;
        pv0 = pv1;
    }
    return RASTER_OK;
}

static RENDER_RASTER_HOT int fast_persp_grads(const FastGradCtx *gctx,
                                              const RasterVertex *p0, const RasterVertex *p1, const RasterVertex *p2,
                                              int is_unit_chart,
                                              FastGrad *gu, FastGrad *gv, FastGrad *gq)
{
    int32_t u0, u1, u2, v0, v1, v2;
    if (is_unit_chart) {
        u0 = 0; u1 = p1->q * 16; u2 = 0;
        v0 = 0; v1 = 0; v2 = p2->q * 16;
    } else {
        u0 = fast_mul_shr16(p0->u, p0->q);
        u1 = fast_mul_shr16(p1->u, p1->q);
        u2 = fast_mul_shr16(p2->u, p2->q);
        v0 = fast_mul_shr16(p0->v, p0->q);
        v1 = fast_mul_shr16(p1->v, p1->q);
        v2 = fast_mul_shr16(p2->v, p2->q);
    }
    if (!fast_grad_init(gu, gctx, u0, u1, u2) ||
        !fast_grad_init(gv, gctx, v0, v1, v2) ||
        !fast_grad_init(gq, gctx, p0->q, p1->q, p2->q))
        return 0;
    int32_t min_q = p0->q;
    if (p1->q < min_q) min_q = p1->q;
    if (p2->q < min_q) min_q = p2->q;
    int32_t q_lim = min_q <= 65536 ? (min_q * 64) : 4194304;
    if (gq->dx < -q_lim || gq->dx > q_lim || gq->dy < -q_lim || gq->dy > q_lim)
        return 0;
    return 1;
}

static RENDER_RASTER_HOT_COMPACT int raster_fast_flat_loop(
    RasterSurface *s, const FastTriBase *b, uint8_t flat_color, const RasterHooks *hooks)
{
    FastEdge long_e, short_e;
    int y_start = b->y_start, y_mid = b->y_mid, y_end = b->y_end;
    int x_base = b->x_base, x_end = b->x_end;
    int mid_right = b->mid_right;
    fast_init_edge(b->vt, b->vb, y_start, &long_e);
    int y_switch = -1;
    if (y_start < y_mid) {
        fast_init_edge(b->vt, b->vm, y_start, &short_e);
        if (y_mid < y_end) y_switch = y_mid;
    } else {
        fast_init_edge(b->vm, b->vb, y_start, &short_e);
    }
    int32_t xl, dxl, xr, dxr;
    if (mid_right) {
        xl = long_e.x; dxl = long_e.dx;
        xr = short_e.x; dxr = short_e.dx;
    } else {
        xl = short_e.x; dxl = short_e.dx;
        xr = long_e.x; dxr = long_e.dx;
    }
    int prev_left = x_base;
    int32_t gz_row = b->gz.start, gz_dx = b->gz.dx, gz_dy = b->gz.dy;
    const int z_unclamped = b->z_unclamped;
    unsigned row_off = (unsigned)y_start * s->stride;
    for (int y = y_start; y < y_end; ++y, row_off += s->stride) {
        if (y == y_switch) {
            fast_init_edge(b->vm, b->vb, y, &short_e);
            if (mid_right) { xr = short_e.x; dxr = short_e.dx; }
            else           { xl = short_e.x; dxl = short_e.dx; }
        }
        int left = xl >> 16;
        int right = xr >> 16;
        xl += dxl;
        xr += dxr;
        if (left < x_base) left = x_base;
        if (right > x_end) right = x_end;
        if (left < right) {
            unsigned count = (unsigned)(right - left);
            unsigned offset = row_off + (unsigned)left;
            int step_x = left - prev_left;
            if (step_x) {
                if (step_x == 1) gz_row += gz_dx;
                else if (step_x == -1) gz_row -= gz_dx;
                else gz_row += gz_dx * step_x;
                prev_left = left;
            }
            int32_t z = gz_row;
            if (z_unclamped) {
                uint8_t *out = s->color + offset;
                uint16_t *depth = s->depth + offset;
                uint32_t cnt = count;
                int32_t zv = z;
#if defined(__sh__) && defined(__GNUC__)
                uint32_t t0, t1;
                __asm__ volatile(
                    "1:\\n\\t"
                    "mov    %[z], %[t0]\\n\\t"
                    "mov.w  @%[depth], %[t1]\\n\\t"
                    "shlr8  %[t0]\\n\\t"
                    "extu.w %[t1], %[t1]\\n\\t"
                    "cmp/hs %[t1], %[t0]\\n\\t"
                    "bt.s   2f\\n\\t"
                    "add    %[dz], %[z]\\n\\t"
                    "mov.w  %[t0], @%[depth]\\n\\t"
                    "mov.b  %[col], @%[out]\\n\\t"
                    "2:\\n\\t"
                    "add    #1, %[out]\\n\\t"
                    "dt     %[cnt]\\n\\t"
                    "bf.s   1b\\n\\t"
                    "add    #2, %[depth]\\n\\t"
                    : [out] "+r"(out), [depth] "+r"(depth), [cnt] "+r"(cnt),
                      [z] "+r"(zv), [t0] "=&r"(t0), [t1] "=&r"(t1)
                    : [col] "r"((uint32_t)flat_color), [dz] "r"(gz_dx)
                    : "t", "memory"
                );
#else
                do {
                    uint16_t sample = (uint16_t)((uint32_t)zv >> 8);
                    if (sample < *depth) { *out = flat_color; *depth = sample; }
                    ++out; ++depth; zv += gz_dx;
                } while (--cnt);
#endif
            } else {
                flat_span(s, offset, count, z, gz_dx, flat_color, 0);
            }
        }
        gz_row += gz_dy;
        if (y > y_start && !((unsigned)(y - y_start) & 15u)) progress(hooks);
    }
    return RASTER_OK;
}

static RENDER_RASTER_HOT_COMPACT int raster_fast_affine_loop(
    RasterSurface *s, const FastTriBase *b, const FastUvGrad *uv,
    const RasterTexture *texture, const RasterHooks *hooks)
{
    FastEdge long_e, short_e;
    int y_start = b->y_start, y_mid = b->y_mid, y_end = b->y_end;
    int x_base = b->x_base, x_end = b->x_end;
    int mid_right = b->mid_right;
    fast_init_edge(b->vt, b->vb, y_start, &long_e);
    int y_switch = -1;
    if (y_start < y_mid) {
        fast_init_edge(b->vt, b->vm, y_start, &short_e);
        if (y_mid < y_end) y_switch = y_mid;
    } else {
        fast_init_edge(b->vm, b->vb, y_start, &short_e);
    }
    int32_t xl, dxl, xr, dxr;
    if (mid_right) {
        xl = long_e.x; dxl = long_e.dx;
        xr = short_e.x; dxr = short_e.dx;
    } else {
        xl = short_e.x; dxl = short_e.dx;
        xr = long_e.x; dxr = long_e.dx;
    }
    int prev_left = x_base;
    int32_t gz_row = b->gz.start, gz_dx = b->gz.dx, gz_dy = b->gz.dy;
    int32_t gu_row = uv->u.start, gu_dx = uv->u.dx, gu_dy = uv->u.dy;
    int32_t gv_row = uv->v.start, gv_dx = uv->v.dx, gv_dy = uv->v.dy;
    const int fast_opaque = b->z_unclamped && !(texture->masked & RASTER_TEXTURE_MASK_ZERO);
    const uint8_t *texels = texture->pixels;
    unsigned row_off = (unsigned)y_start * s->stride;
    for (int y = y_start; y < y_end; ++y, row_off += s->stride) {
        if (y == y_switch) {
            fast_init_edge(b->vm, b->vb, y, &short_e);
            if (mid_right) { xr = short_e.x; dxr = short_e.dx; }
            else           { xl = short_e.x; dxl = short_e.dx; }
        }
        int left = xl >> 16;
        int right = xr >> 16;
        xl += dxl;
        xr += dxr;
        if (left < x_base) left = x_base;
        if (right > x_end) right = x_end;
        if (left < right) {
            unsigned count = (unsigned)(right - left);
            unsigned offset = row_off + (unsigned)left;
            int step_x = left - prev_left;
            if (step_x) {
                if (step_x == 1) {
                    gz_row += gz_dx;
                    gu_row += gu_dx;
                    gv_row += gv_dx;
                } else if (step_x == -1) {
                    gz_row -= gz_dx;
                    gu_row -= gu_dx;
                    gv_row -= gv_dx;
                } else {
                    gz_row += gz_dx * step_x;
                    gu_row += gu_dx * step_x;
                    gv_row += gv_dx * step_x;
                }
                prev_left = left;
            }
            int32_t z0 = gz_row;
            int32_t u0 = gu_row;
            int32_t v0 = gv_row;
            if (fast_opaque) {
                if (count == 1u) {
                    if (((uint32_t)u0 | (uint32_t)v0) < (16u << 16)) {
                        uint16_t sample = (uint16_t)((uint32_t)z0 >> 8);
                        if (sample < s->depth[offset]) {
                            s->color[offset] = texels[(((uint32_t)v0 >> 12) & 0xf0u) + ((uint32_t)u0 >> 16)];
                            s->depth[offset] = sample;
                        }
                        goto affine_next_row;
                    }
                } else {
                    int32_t u_end, v_end;
                    if (count == 2u) {
                        u_end = u0 + gu_dx;
                        v_end = v0 + gv_dx;
                    } else {
                        int32_t steps = (int32_t)(count - 1u);
                        u_end = u0 + gu_dx * steps;
                        v_end = v0 + gv_dx * steps;
                    }
                    if (((uint32_t)u0 | (uint32_t)u_end | (uint32_t)v0 | (uint32_t)v_end) < (16u << 16)) {
                        uint8_t *out = s->color + offset;
                        uint16_t *depth = s->depth + offset;
                        uint32_t cnt = count;
#if defined(__sh__) && defined(__GNUC__)
                        int32_t sv0 = v0 << 4, sdv = gv_dx << 4;
                        uint32_t t0, t1;
                        __asm__ volatile(
                            "1:\\n\\t"
                            "mov    %[z], %[t0]\\n\\t"
                            "mov.w  @%[depth], %[t1]\\n\\t"
                            "shlr8  %[t0]\\n\\t"
                            "extu.w %[t1], %[t1]\\n\\t"
                            "cmp/hs %[t1], %[t0]\\n\\t"
                            "bt.s   2f\\n\\t"
                            "add    %[dz], %[z]\\n\\t"
                            "mov    %[v], r0\\n\\t"
                            "shlr16 r0\\n\\t"
                            "and    #0xf0, r0\\n\\t"
                            "mov    %[u], %[t1]\\n\\t"
                            "shlr16 %[t1]\\n\\t"
                            "add    %[t1], r0\\n\\t"
                            "mov.b  @(r0, %[tex]), %[t1]\\n\\t"
                            "mov.w  %[t0], @%[depth]\\n\\t"
                            "mov.b  %[t1], @%[out]\\n\\t"
                            "2:\\n\\t"
                            "add    #1, %[out]\\n\\t"
                            "add    #2, %[depth]\\n\\t"
                            "add    %[du], %[u]\\n\\t"
                            "dt     %[cnt]\\n\\t"
                            "bf.s   1b\\n\\t"
                            "add    %[dv], %[v]\\n\\t"
                            : [out] "+r"(out), [depth] "+r"(depth), [cnt] "+r"(cnt),
                              [u] "+r"(u0), [v] "+r"(sv0), [z] "+r"(z0),
                              [t0] "=&r"(t0), [t1] "=&r"(t1)
                            : [tex] "r"(texels), [du] "r"(gu_dx), [dv] "r"(sdv), [dz] "r"(gz_dx)
                            : "r0", "t", "memory"
                        );
#else
                        do {
                            uint16_t sample = (uint16_t)((uint32_t)z0 >> 8);
                            if (sample < *depth) {
                                *out = texels[(((uint32_t)v0 >> 12) & 0xf0u) + ((uint32_t)u0 >> 16)];
                                *depth = sample;
                            }
                            ++out; ++depth; u0 += gu_dx; v0 += gv_dx; z0 += gz_dx;
                        } while (--cnt);
#endif
                        goto affine_next_row;
                    }
                }
            }
            clamp_span(s, offset, count, u0, v0, gu_dx, gv_dx, z0, gz_dx, texture, 0);
        }
affine_next_row:
        gz_row += gz_dy;
        gu_row += gu_dy;
        gv_row += gv_dy;
        if (y > y_start && !((unsigned)(y - y_start) & 15u)) progress(hooks);
    }
    return RASTER_OK;
}

static RENDER_RASTER_HOT_COMPACT int raster_fast_persp_loop(
    RasterSurface *s, const FastTriBase *b, const FastUvGrad *uv, const FastGrad *gq_in,
    const RasterTexture *texture, const RasterHooks *hooks)
{
    FastEdge long_e, short_e;
    int y_start = b->y_start, y_mid = b->y_mid, y_end = b->y_end;
    int x_base = b->x_base, x_end = b->x_end;
    int mid_right = b->mid_right;
    fast_init_edge(b->vt, b->vb, y_start, &long_e);
    int y_switch = -1;
    if (y_start < y_mid) {
        fast_init_edge(b->vt, b->vm, y_start, &short_e);
        if (y_mid < y_end) y_switch = y_mid;
    } else {
        fast_init_edge(b->vm, b->vb, y_start, &short_e);
    }
    int32_t xl, dxl, xr, dxr;
    if (mid_right) {
        xl = long_e.x; dxl = long_e.dx;
        xr = short_e.x; dxr = short_e.dx;
    } else {
        xl = short_e.x; dxl = short_e.dx;
        xr = long_e.x; dxr = long_e.dx;
    }
    int prev_left = x_base;
    FastGrad gz = b->gz, gu = uv->u, gv = uv->v, gq = *gq_in;
    unsigned row_off = (unsigned)y_start * s->stride;
    for (int y = y_start; y < y_end; ++y, row_off += s->stride) {
        if (y == y_switch) {
            fast_init_edge(b->vm, b->vb, y, &short_e);
            if (mid_right) { xr = short_e.x; dxr = short_e.dx; }
            else           { xl = short_e.x; dxl = short_e.dx; }
        }
        int left = xl >> 16;
        int right = xr >> 16;
        xl += dxl;
        xr += dxr;
        if (left < x_base) left = x_base;
        if (right > x_end) right = x_end;
        if (left < right) {
            unsigned count = (unsigned)(right - left);
            unsigned offset = row_off + (unsigned)left;
            int step_x = left - prev_left;
            if (step_x) {
                if (step_x == 1) {
                    gz.start += gz.dx; gu.start += gu.dx; gv.start += gv.dx; gq.start += gq.dx;
                } else if (step_x == -1) {
                    gz.start -= gz.dx; gu.start -= gu.dx; gv.start -= gv.dx; gq.start -= gq.dx;
                } else {
                    gz.start += gz.dx * step_x; gu.start += gu.dx * step_x;
                    gv.start += gv.dx * step_x; gq.start += gq.dx * step_x;
                }
                prev_left = left;
            }
            RasterStatus ps = fast_persp_span(
                s, offset, count,
                gu.start, gv.start, gq.start,
                gu.dx, gv.dx, gq.dx,
                gz.start, gz.dx, texture, b->z_unclamped);
            if (ps != RASTER_OK) return (int)ps;
        }
        gz.start += gz.dy;
        gu.start += gu.dy;
        gv.start += gv.dy;
        gq.start += gq.dy;
        if (y > y_start && !((unsigned)(y - y_start) & 15u)) progress(hooks);
    }
    return RASTER_OK;
}

static RENDER_RASTER_HOT_COMPACT void raster_micro_tri(
    RasterSurface *s, const RasterVertex *p0, const RasterVertex *p1, const RasterVertex *p2,
    int bx0, int by0, int bw, int bh, uint8_t col_val)
{
    int32_t dx10 = p1->x - p0->x, dy10 = p1->y - p0->y;
    int32_t dx20 = p2->x - p0->x, dy20 = p2->y - p0->y;
    int32_t sx0 = bx0 * 16 + 8;
    int32_t sy0 = by0 * 16 + 8;
    int32_t e0 = edge(p0, p1, sx0, sy0) - (top_left(p0, p1) ? 0 : 1);
    int32_t e1 = edge(p1, p2, sx0, sy0) - (top_left(p1, p2) ? 0 : 1);
    int32_t e2 = edge(p2, p0, sx0, sy0) - (top_left(p2, p0) ? 0 : 1);
    int32_t ex0 = -dy10 * 16, ey0 = dx10 * 16;
    int32_t ex1 = -(p2->y - p1->y) * 16, ey1 = (p2->x - p1->x) * 16;
    int32_t ex2 = dy20 * 16, ey2 = -dx20 * 16;
    uint16_t z_val = (uint16_t)((((uint32_t)p0->depth + p1->depth + p2->depth) * 21845u + 65535u) >> 16);
    unsigned row = (unsigned)by0 * s->stride + (unsigned)bx0;
    uint8_t *col_row = s->color + row;
    uint16_t *dep_row = s->depth + row;
    unsigned stride = s->stride;
#if defined(__GNUC__) && !defined(__clang__)
#pragma GCC unroll 1
#endif
    for (int py = 0; py < bh; ++py, col_row += stride, dep_row += stride) {
        int32_t c0 = e0, c1 = e1, c2 = e2;
#if defined(__GNUC__) && !defined(__clang__)
#pragma GCC unroll 1
#endif
        for (int px = 0; px < bw; ++px) {
            if ((c0 | c1 | c2) >= 0 && z_val < dep_row[px]) {
                col_row[px] = col_val;
                dep_row[px] = z_val;
            }
            c0 += ex0;
            c1 += ex1;
            c2 += ex2;
        }
        e0 += ey0;
        e1 += ey1;
        e2 += ey2;
    }
}

static inline int raster_fast_tri(RasterSurface *s, const RasterVertex input[3],
                                  unsigned mode, uint8_t flat_color,
                                  const RasterTexture *texture, const RasterHooks *hooks)
{
    if (raster_surface_valid(s) != RASTER_OK) return -1;
    if (mode != RASTER_FLAT && ((texture->masked & ~3u) || texture->capacity_pixels < 256u))
        return -1;

    int32_t min_x = input[0].x, max_x = min_x;
    int32_t min_y = input[0].y, max_y = min_y;
    int32_t min_q = 1048576;
#if defined(__GNUC__) && !defined(__clang__)
#pragma GCC unroll 1
#endif
    for (unsigned i = 0; i < 3u; ++i) {
        const RasterVertex *vi = &input[i];
        int32_t vx = vi->x, vy = vi->y;
        if ((((uint32_t)vx + 4096u) | ((uint32_t)vy + 4096u)) > 8192u) return -1;
        if (vi->depth == 65535u) return RASTER_RANGE;
        if (vx < min_x) min_x = vx; else if (vx > max_x) max_x = vx;
        if (vy < min_y) min_y = vy; else if (vy > max_y) max_y = vy;
        if (mode != RASTER_FLAT) {
            if ((((uint32_t)vi->u + 1048576u) | ((uint32_t)vi->v + 1048576u)) > 3145728u)
                return -1;
            if (mode == RASTER_PERSPECTIVE_16) {
                int32_t q = vi->q;
                if (((uint32_t)q - 1024u) > (1048576u - 1024u)) return RASTER_RANGE;
                if (q < min_q) min_q = q;
            }
        }
    }

    int cx0 = s->clip_x0;
    int cx1 = s->clip_x1;
    int bx0 = fast_floor16(min_x + 7);
    int bx1 = fast_floor16(max_x + 8);
    if (bx0 < cx0) bx0 = cx0;
    if (bx1 > cx1) bx1 = cx1;
    if (bx0 >= bx1) return RASTER_OK;
    int by0 = fast_floor16(min_y + 7);
    int by1 = fast_floor16(max_y + 8);
    if (by0 < s->clip_y0) by0 = s->clip_y0;
    if (by1 > s->clip_y1) by1 = s->clip_y1;
    if (by0 >= by1) return RASTER_OK;

    const RasterVertex *p0 = &input[0], *p1 = &input[1], *p2 = &input[2];
    int32_t dx10 = p1->x - p0->x;
    int32_t dy10 = p1->y - p0->y;
    int32_t dx20 = p2->x - p0->x;
    int32_t dy20 = p2->y - p0->y;
    int32_t area = dx10 * dy20 - dy10 * dx20;
    if (!area) return RASTER_DEGENERATE;
    if (area < 0) {
        if (mode != RASTER_FLAT && !(texture->masked & RASTER_TEXTURE_MASK_ZERO))
            return RASTER_OK;
        const RasterVertex *sw = p1; p1 = p2; p2 = sw;
        int32_t td = dx10; dx10 = dx20; dx20 = td;
        td = dy10; dy10 = dy20; dy20 = td;
        area = -area;
    }

    int bw = bx1 - bx0;
    int bh = by1 - by0;
    unsigned flat_d_span = 0xffffu;
    if (mode == RASTER_FLAT) {
        uint16_t d0 = p0->depth, d1 = p1->depth, d2 = p2->depth;
        uint16_t min_d = d0 < d1 ? d0 : d1;
        uint16_t max_d = d0 > d1 ? d0 : d1;
        if (d2 < min_d) min_d = d2;
        if (d2 > max_d) max_d = d2;
        flat_d_span = (unsigned)(max_d - min_d);
    }
    if ((bw <= 2 && bh <= 2 &&
         (mode == RASTER_FLAT || (texture && !(texture->masked & RASTER_TEXTURE_MASK_ZERO)))) ||
        (mode == RASTER_FLAT && bw <= 5 && bh <= 5 && flat_d_span <= 48u)) {
        uint8_t col_val = (mode == RASTER_FLAT) ? flat_color : texture->pixels[136];
        raster_micro_tri(s, p0, p1, p2, bx0, by0, bw, bh, col_val);
        return RASTER_OK;
    }

    if (mode == RASTER_PERSPECTIVE_16 && game_raster_fast_mode && min_q >= 699051)
        mode = RASTER_AFFINE;

    if (mode == RASTER_PERSPECTIVE_16 ? (area < 16) : (area < 4)) return -1;

    const RasterVertex *vt = p0, *vm = p1, *vb = p2;
    int mid_right = 1;
    if (vm->y < vt->y) { const RasterVertex *tmp = vt; vt = vm; vm = tmp; mid_right ^= 1; }
    if (vb->y < vm->y) { const RasterVertex *tmp = vm; vm = vb; vb = tmp; mid_right ^= 1; }
    if (vm->y < vt->y) { const RasterVertex *tmp = vt; vt = vm; vm = tmp; mid_right ^= 1; }

    int y_top = fast_floor16(vt->y + 7);
    int y_mid = fast_floor16(vm->y + 7);
    int y_bot = fast_floor16(vb->y + 7);
    int y_start = y_top < s->clip_y0 ? s->clip_y0 : y_top;
    int y_end = y_bot > s->clip_y1 ? s->clip_y1 : y_bot;
    if (y_start >= y_end) return RASTER_OK;

    FastTriBase base;
    base.vt = vt; base.vm = vm; base.vb = vb;
    base.y_start = y_start; base.y_mid = y_mid; base.y_end = y_end;
    base.x_base = bx0; base.x_end = bx1;
    base.mid_right = mid_right;

    if (mode == RASTER_FLAT && flat_d_span <= 1u) {
        base.gz.start = (int32_t)((uint32_t)p0->depth << 8);
        base.gz.dx = 0;
        base.gz.dy = 0;
        base.z_unclamped = 1;
        goto draw_flat;
    }

    uint32_t a_norm = 0;
    unsigned lz = game_render_norm32((uint32_t)area, &a_norm);
    int32_t r30 = (int32_t)game_render_recip_norm30_fast(a_norm);

    FastGradCtx gctx;
    gctx.dx10 = dx10; gctx.dy10 = dy10; gctx.dx20 = dx20; gctx.dy20 = dy20;
    gctx.ox_q4 = bx0 * 16 + 8 - p0->x;
    gctx.oy_q4 = y_start * 16 + 8 - p0->y;
    gctx.span_w = (uint32_t)(bx1 - bx0);
    gctx.span_h = (uint32_t)(y_end - y_start);
    gctx.inv_area.denominator = (uint32_t)area;
    gctx.inv_area.reciprocal = (uint32_t)r30;
    gctx.inv_area.shift = lz;

    if (!fast_z_grad(&base, &gctx, p0->depth, ((uint32_t)p1->depth << 16) | p2->depth))
        return -1;

    if (mode == RASTER_FLAT) {
draw_flat:
        return raster_fast_flat_loop(s, &base, flat_color, hooks);
    }

    int is_unit_chart = (p0->u == 0 && p0->v == 0 &&
                         p1->u == (16 << 16) && p1->v == 0 &&
                         p2->u == 0 && p2->v == (16 << 16));
    FastUvGrad uv;
    if (mode == RASTER_AFFINE) {
        if (is_unit_chart) {
            if (!fast_unit_uv_grads(&uv, &gctx))
                return -1;
        } else {
            if (!fast_grad_init(&uv.u, &gctx, p0->u, p1->u, p2->u) ||
                !fast_grad_init(&uv.v, &gctx, p0->v, p1->v, p2->v))
                return -1;
        }
        return raster_fast_affine_loop(s, &base, &uv, texture, hooks);
    }

    FastGrad gq;
    if (!fast_persp_grads(&gctx, p0, p1, p2, is_unit_chart, &uv.u, &uv.v, &gq))
        return -1;
    return raster_fast_persp_loop(s, &base, &uv, &gq, texture, hooks);
}
'''

    if banked:
        source = replace_once(
            source,
            '''RasterStatus raster_triangle(RasterSurface *surface, const RasterVertex vertices[3],
                             unsigned mode, uint8_t flat_color, const RasterTexture *texture,
                             RasterStats *stats, const RasterHooks *hooks)
{
    return raster_triangle_core(surface, vertices, mode, flat_color, texture, 0, stats, hooks);
}

RasterStatus raster_banked_triangle(RasterSurface *surface, const RasterVertex vertices[3],
                                    const RasterTexture *texture, const GameBankChart *chart,
                                    RasterStats *stats, const RasterHooks *hooks)
{
    return raster_triangle_core(surface, vertices, RASTER_PERSPECTIVE_16, 0, texture, chart, stats, hooks);
}''',
            fast_dda_block + '''
RasterStatus raster_triangle(RasterSurface *surface, const RasterVertex vertices[3],
                             unsigned mode, uint8_t flat_color, const RasterTexture *texture,
                             RasterStats *stats, const RasterHooks *hooks)
{
    return raster_triangle_core(surface, vertices, mode, flat_color, texture, 0, stats, hooks, 0);
}

RENDER_RASTER_HOT_COMPACT RasterStatus game_raster_triangle_pretested(RasterSurface *surface, const RasterVertex vertices[3],
                                            unsigned mode, uint8_t flat_color, const RasterTexture *texture,
                                            RasterStats *stats, const RasterHooks *hooks)
{
    if (!game_raster_owners && !stats && surface && vertices &&
        (mode == RASTER_FLAT ||
         (mode <= RASTER_PERSPECTIVE_16 && texture && texture->pixels &&
          texture->width == 16u && texture->height == 16u &&
          (texture->masked & RASTER_TEXTURE_CLAMP)))) {
        int fast_res = raster_fast_tri(surface, vertices, mode, flat_color, texture, hooks);
        if (fast_res >= 0) return (RasterStatus)fast_res;
    }
    return raster_triangle_core(surface, vertices, mode, flat_color, texture, 0, stats, hooks, 1);
}

RasterStatus raster_banked_triangle(RasterSurface *surface, const RasterVertex vertices[3],
                                    const RasterTexture *texture, const GameBankChart *chart,
                                    RasterStats *stats, const RasterHooks *hooks)
{
    return raster_triangle_core(surface, vertices, RASTER_PERSPECTIVE_16, 0, texture, chart, stats, hooks, 0);
}

RENDER_RASTER_COLD RasterStatus game_raster_banked_pretested(RasterSurface *surface, const RasterVertex vertices[3],
                                          unsigned mode, const RasterTexture *texture, const GameBankChart *chart,
                                          RasterStats *stats, const RasterHooks *hooks)
{
    return raster_triangle_core(surface, vertices, mode, 0, texture, chart, stats, hooks, 1);
}''',
        )
    else:
        source = replace_once(
            source,
            '\nint game_render_cached_depth_covered(',
            fast_dda_block + '''
RasterStatus raster_triangle(RasterSurface *surface, const RasterVertex vertices[3],
                             unsigned mode, uint8_t flat_color, const RasterTexture *texture,
                             RasterStats *stats, const RasterHooks *hooks)
{
    return raster_triangle_core(surface, vertices, mode, flat_color, texture, stats, hooks, 0);
}

RENDER_RASTER_HOT_COMPACT RasterStatus game_raster_triangle_pretested(RasterSurface *surface, const RasterVertex vertices[3],
                                            unsigned mode, uint8_t flat_color, const RasterTexture *texture,
                                            RasterStats *stats, const RasterHooks *hooks)
{
    if (!game_raster_owners && !stats && surface && vertices &&
        (mode == RASTER_FLAT ||
         (mode <= RASTER_PERSPECTIVE_16 && texture && texture->pixels &&
          texture->width == 16u && texture->height == 16u &&
          (texture->masked & RASTER_TEXTURE_CLAMP)))) {
        int fast_res = raster_fast_tri(surface, vertices, mode, flat_color, texture, hooks);
        if (fast_res >= 0) return (RasterStatus)fast_res;
    }
    return raster_triangle_core(surface, vertices, mode, flat_color, texture, stats, hooks, 1);
}

int game_render_cached_depth_covered(''',
        )
    return source


def dual_core_world_scene(source):
    banked = 'world_banked_texture_face(' in source
    shared_positions = 'uint32_t reference = word(raw + j * 4);' in source
    source = '''#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
#define RENDER_SCENE_COLD __attribute__((noinline, optimize("Os"), unused))
#define RENDER_SCENE_NOINLINE __attribute__((noinline, optimize("O2"), unused))
#define RENDER_SCENE_HOT __attribute__((optimize("O2", "no-thread-jumps")))
#elif defined(__GNUC__)
#define RENDER_SCENE_COLD __attribute__((noinline, unused))
#define RENDER_SCENE_NOINLINE __attribute__((noinline, unused))
#define RENDER_SCENE_HOT
#else
#define RENDER_SCENE_COLD
#define RENDER_SCENE_NOINLINE
#define RENDER_SCENE_HOT
#endif
''' + source
    source = replace_once(source, 'int world_open(', 'RENDER_SCENE_COLD int world_open(')
    if 'static void read_group(' in source:
        source = replace_once(source, 'static void read_group(', 'static RENDER_SCENE_COLD void read_group(')
    source = replace_once(
        source,
        '''ViewStatus game_render_project_geometry(const ViewPrepared *view, const ViewVertex vertices[3],
                                       RasterVertex out[3], GameRenderProjectionCache *cache,
                                       int32_t *nearest);''',
        '''ViewStatus game_render_project_geometry(const ViewPrepared *view, const ViewVertex vertices[3],
                                       RasterVertex out[3], GameRenderProjectionCache *cache,
                                       int32_t *nearest);''' +
        ('''
RasterStatus game_raster_banked_pretested(RasterSurface *surface, const RasterVertex vertices[3],
                                          unsigned mode, const RasterTexture *texture, const GameBankChart *chart,
                                          RasterStats *stats, const RasterHooks *hooks);''' if banked else ''),
    )
    source = replace_once(
        source,
        '''static ViewProjectedTriangle projected[VIEW_TRIANGLE_CAPACITY];

typedef struct {
    GameRenderVertex vertex_cache[GAME_RENDER_VERTEX_CACHE_SLOTS];
    GameRenderProjectionCache projection_cache;
    ViewProjectedTriangle projected[VIEW_TRIANGLE_CAPACITY];
} GameRenderBandScratch;''',
        '''typedef struct {
    const ViewPrepared *view;
    int32_t pos[3];
    int16_t bq14[9];
    uint16_t flags;
    int32_t near_z, far_z;
    int32_t tan_x_q12, tan_y_q12;
    int32_t cx_mid, cy_mid;
    uint32_t fx_q5, fy_q5;
    uint32_t max_rx, max_ry;
    uint32_t depth_base, depth_k2;
} GameRenderFastView;

void game_render_fast_view_init(GameRenderFastView *fv, const ViewPrepared *view);
ViewStatus game_render_xform_proj_fast(const GameRenderFastView *fv, const int32_t world_xyz[3],
                                       GameRenderVertex *slot, uint32_t tag_shifted);
int game_render_proj_slot(const GameRenderFastView *fv, GameRenderVertex *slot);
_Static_assert(WORLD_VERTEX_COUNT <= (UINT32_MAX >> 7), "Vertex tag must reserve seven status bits");

static GameRenderRasterTriangle projected[VIEW_TRIANGLE_CAPACITY];

typedef struct {
    ViewPrepared view;
    uint8_t valid;
} GameRenderCacheTag;

static GameRenderCacheTag static_cache_tag;

typedef struct {
    GameRenderVertex vertex_cache[GAME_RENDER_VERTEX_CACHE_SLOTS];
    GameRenderProjectionCache projection_cache;
    GameRenderRasterTriangle projected[VIEW_TRIANGLE_CAPACITY];
    GameRenderCacheTag tag;
} GameRenderBandScratch;

static RENDER_SCENE_COLD int cache_tag_matches(const GameRenderCacheTag *tag, const ViewCamera *camera,
                             const WorldScene *s, unsigned width, unsigned height)
{
    if (!tag->valid || tag->view.viewport.width != width || tag->view.viewport.height != height ||
        tag->view.frustum.near_z != s->near_z || tag->view.frustum.far_z != s->far_z ||
        tag->view.frustum.tan_x != s->tan_x) return 0;
    for (unsigned a = 0; a < 3; ++a) if (tag->view.camera.position[a] != camera->position[a]) return 0;
    for (unsigned a = 0; a < 9; ++a) if (tag->view.camera.basis[a] != camera->basis[a]) return 0;
    return 1;
}

static RENDER_SCENE_COLD void cache_tag_store(GameRenderCacheTag *tag, const ViewPrepared *view)
{
    tag->view = *view;
    tag->valid = 1;
}''',
    )

    wld9_setup = ('''    const int is_wld9 = (s->vertex_offset == 0u);
    const uint32_t cam_lim = UINT32_C(1) << 28;
    const int wld9_bf_cull = is_wld9 &&
        ((uint32_t)view.camera.position[0] + cam_lim <= (cam_lim << 1)) &&
        ((uint32_t)view.camera.position[1] + cam_lim <= (cam_lim << 1)) &&
        ((uint32_t)view.camera.position[2] + cam_lim <= (cam_lim << 1));
    const int32_t cam_q8_0 = (int32_t)(((uint32_t)view.camera.position[0] + UINT32_C(0x80000000)) >> 8) - 8388608;
    const int32_t cam_q8_1 = (int32_t)(((uint32_t)view.camera.position[1] + UINT32_C(0x80000000)) >> 8) - 8388608;
    const int32_t cam_q8_2 = (int32_t)(((uint32_t)view.camera.position[2] + UINT32_C(0x80000000)) >> 8) - 8388608;'''
                  if shared_positions else '''    const int is_wld9 = 0;
    (void)is_wld9;''')
    wld9_cull = ('''        if (wld9_bf_cull && !(raw[7] & 1u)) {
            int32_t nx = (int8_t)raw[8], ny = (int8_t)raw[9], nz = (int8_t)raw[10];
            int32_t pd = signed_word(raw + 12);
            if (nx * cam_q8_0 + ny * cam_q8_1 + nz * cam_q8_2 < pd) continue;
        }''' if shared_positions else '')

    fetch_helpers = ('''static RENDER_SCENE_COLD int scene_fetch_verts(
    const GameRenderFastView *fv, const uint8_t *pos_base,
    GameRenderVertex *vcache, const uint8_t *raw,
    GameRenderVertex *vslots[3], GameRenderVertex alias_slots[2],
    uint32_t keys[3], int is_wld9)
{
    for (unsigned j = 0; j < 3u; ++j) {
        unsigned position;
        if (is_wld9) {
#ifdef __sh__
            position = *(const uint16_t *)(raw + j * 2u);
#else
            position = ((unsigned)raw[j * 2u] << 8) | raw[j * 2u + 1u];
#endif
        } else {
            position = word(raw + j * 4u) >> 16;
        }
        GameRenderVertex *cached = game_render_vertex_slot(vcache, position);
        uint32_t tag = (position + 1u) << 7;
        uint32_t key = cached->key;
        if ((key & ~127u) != tag) {
            if (j && cached == vslots[0]) scene_save_alias(&vslots[0], &alias_slots[0]);
            if (j == 2u && cached == vslots[1]) scene_save_alias(&vslots[1], &alias_slots[1]);
            const uint8_t *xyz = pos_base + position * 12u;
#ifdef __sh__
            ViewStatus xs = game_render_xform_proj_fast(fv, (const int32_t *)(const void *)xyz, cached, tag);
#else
            int32_t wxyz[3] = { signed_word(xyz), signed_word(xyz + 4), signed_word(xyz + 8) };
            ViewStatus xs = game_render_xform_proj_fast(fv, wxyz, cached, tag);
#endif
            if (xs != VIEW_OK) return 3;
            key = cached->key;
        }
        vslots[j] = cached;
        keys[j] = key;
    }
    return 0;
}
''' if shared_positions else '')

    stage2_fetch_block = ('''        if (scene_fetch_verts(&fast_view, pos_base, vcache, raw, vslots, alias_slots, keys, is_wld9))
            return 3;
        if (keys[0] & keys[1] & keys[2] & 63u) continue;''' if shared_positions else '''#if defined(__GNUC__) && !defined(__clang__)
#pragma GCC unroll 1
#endif
        for (unsigned j = 0; j < 3; ++j) {
            unsigned index = word(raw + j * 4);
            GameRenderVertex *cached = game_render_vertex_slot(vcache, index);
            uint32_t tag = (index + 1u) << 7;
            uint32_t key = cached->key;
            if ((key & ~127u) != tag) {
                if (j && cached == vslots[0]) scene_save_alias(&vslots[0], &alias_slots[0]);
                if (j == 2u && cached == vslots[1]) scene_save_alias(&vslots[1], &alias_slots[1]);
                const uint8_t *v = s->data + s->vertex_offset + index * 28;
#ifdef __sh__
                ViewStatus xs = game_render_xform_proj_fast(&fast_view, (const int32_t *)(const void *)v, cached, tag);
#else
                int32_t wxyz[3] = { signed_word(v), signed_word(v + 4), signed_word(v + 8) };
                ViewStatus xs = game_render_xform_proj_fast(&fast_view, wxyz, cached, tag);
#endif
                if (xs != VIEW_OK) return 3;
                key = cached->key;
            }
            vslots[j] = cached;
            keys[j] = key;
        }
        if (keys[0] & keys[1] & keys[2] & 63u) continue;''')

    band_fetch_block = ('''        if (is_wld9) {
#ifdef __sh__
            unsigned p0 = ((const uint16_t *)(const void *)raw)[0];
            unsigned p1 = ((const uint16_t *)(const void *)raw)[1];
            unsigned p2 = ((const uint16_t *)(const void *)raw)[2];
#else
            unsigned p0 = ((unsigned)raw[0] << 8) | raw[1];
            unsigned p1 = ((unsigned)raw[2] << 8) | raw[3];
            unsigned p2 = ((unsigned)raw[4] << 8) | raw[5];
#endif
            GameRenderVertex *c0 = game_render_vertex_slot(vcache, p0);
            GameRenderVertex *c1 = game_render_vertex_slot(vcache, p1);
            GameRenderVertex *c2 = game_render_vertex_slot(vcache, p2);
            uint32_t t0 = (p0 + 1u) << 7;
            uint32_t t1 = (p1 + 1u) << 7;
            uint32_t t2 = (p2 + 1u) << 7;
            uint32_t k0 = c0->key, k1 = c1->key, k2 = c2->key;
            if (((k0 ^ t0) | (k1 ^ t1) | (k2 ^ t2)) >= 128u) {
                if (scene_fetch_verts(&fast_view, pos_base, vcache, raw, vslots, alias_slots, keys, 1))
                    return 3;
                if (keys[0] & keys[1] & keys[2] & 63u) continue;
            } else {
                if (k0 & k1 & k2 & 63u) continue;
                vslots[0] = c0; vslots[1] = c1; vslots[2] = c2;
                keys[0] = k0; keys[1] = k1; keys[2] = k2;
            }
        } else {
            if (scene_fetch_verts(&fast_view, pos_base, vcache, raw, vslots, alias_slots, keys, 0))
                return 3;
            if (keys[0] & keys[1] & keys[2] & 63u) continue;
        }''' if shared_positions else stage2_fetch_block)

    pos_base_decl = '    const uint8_t *pos_base = s->data + 64u;' if shared_positions else ''
    source_vert_j = (
        'const uint8_t *v = is_wld9 ? 0 : (s->data + s->vertex_offset + (word(raw + j * 4) & 65535u) * 16);'
        if shared_positions else
        'const uint8_t *v = s->data + s->vertex_offset + word(raw + j * 4) * 28; (void)is_wld9;'
    )
    attr_read = 'signed_word(v + k * 4)' if shared_positions else 'signed_word(v + 12 + k * 4)'

    if banked:
        btx_init = '''    const uint8_t *btx_rows = (textures && textures->data && mode &&
                               textures->size == 16u &&
                               textures->bytes >= 64u + textures->faces * 6u) ?
                              (textures->data + 64u) : 0;
    unsigned mode_off = 2u * mode;'''
        bf_check_block = '''            if (bf_area < 0) {
                if (btx_rows) {
                    const uint8_t *row = btx_rows + i * 6u;
                    if (!row[0] && ((unsigned)row[mode_off] & row[mode_off + 1u]) != 0xffu)
                        continue;
                } else if (textures) {
                    int bf_res = scene_check_backface_cold(textures, i, mode);
                    if (bf_res < 0) return 4;
                    if (bf_res > 0) continue;
                }
            }'''
        mat_decl = 'RasterTexture texture; GameBankChart bank_chart; uint8_t flat; int chart = 0;'
        mat_load_inline = '''if (btx_rows) {
            const uint8_t *row = btx_rows + i * 6u;
            uint8_t flags = row[0];
            flat = row[1];
            unsigned ord = ((unsigned)row[mode_off] << 8) | row[mode_off + 1u];
            if (ord != 0xffffu) {
                bank_chart.page = (uint8_t)(GAME_BANK_FIRST_PAGE + (ord >> 11));
                bank_chart.offset = (ord & 2047u) << 8;
                bank_chart.flat_index = flat;
                bank_chart.masked = flags;
                bank_chart.present = 1u;
                texture.pixels = 0;
                texture.width = 16u;
                texture.height = 16u;
                texture.masked = (uint8_t)(RASTER_TEXTURE_CLAMP | flags);
                texture.capacity_pixels = 256u;
                chart = 1;
            } else {
                chart = 0;
            }
        } else {
            chart = scene_load_material_cold(textures, i, mode, raw, is_wld9, &texture, &flat, &bank_chart);
            if (chart < 0) return 4;
        }'''
        stage1_helpers = '''static RENDER_SCENE_COLD int scene_check_backface_cold(const WorldTextures *textures,
                                                     unsigned face, unsigned mode)
{
    RasterTexture tex;
    GameBankChart bc;
    uint8_t fl = 0;
    int ch = world_banked_texture_face(textures, face, mode, &tex, &fl, &bc);
    if (ch < 0) return -1;
    return (ch && !(tex.masked & RASTER_TEXTURE_MASK_ZERO)) ? 1 : 0;
}

static RENDER_SCENE_COLD int scene_load_material_cold(const WorldTextures *textures,
                                                      unsigned face, unsigned mode,
                                                      const uint8_t *raw, int is_wld9,
                                                      RasterTexture *texture, uint8_t *flat,
                                                      GameBankChart *bank_chart)
{
    *flat = is_wld9 ? raw[6] : (uint8_t)word(raw + 12);
    if (!textures) return 0;
    return world_banked_texture_face(textures, face, mode, texture, flat, bank_chart);
}

static RENDER_SCENE_COLD void stage1_record_spill(GameRenderDeferred *d, uint16_t face, uint8_t page)
{
    if (d->spill_count < GAME_RENDER_DEFERRED_SPILL_MAX) {
        d->spill_faces[d->spill_count] = face;
        d->spill_pages[d->spill_count] = page;
        d->spill_count++;
        d->page_mask |= UINT32_C(1) << (page & 31u);
        if (!d->min_page || page < d->min_page) d->min_page = page;
        if (page > d->max_page) d->max_page = page;
    } else {
        d->overflow = 1;
    }
}

static RENDER_SCENE_NOINLINE void stage1_defer_face(
    GameRenderDeferred *d, uint16_t page_tail[32],
    uint16_t face, const GameBankChart *bc, const RasterTexture *tex,
    int32_t nearest, int use_affine, GameRenderVertex *const vslots[3])
{
    if (nearest && tex->width == 16u && tex->height == 16u &&
        d->tri_count < GAME_RENDER_DEFERRED_TRI_MAX &&
        (bc->offset & 255u) == 0u &&
        (bc->offset >> 8) < 2048u) {
        uint16_t q[3] = {32768u, 32768u, 32768u};
        if (!use_affine) {
#if defined(__GNUC__) && !defined(__clang__)
#pragma GCC unroll 1
#endif
            for (unsigned j = 0; j < 3u; ++j) {
                if (vslots[j]->z != nearest)
                    q[j] = (uint16_t)((uint32_t)scene_persp_q(nearest, vslots[j]->z) >> 5);
            }
        }
        uint16_t cflags = (uint16_t)((bc->offset >> 8) |
            ((tex->masked & RASTER_TEXTURE_MASK_ZERO) ? 0x800u : 0u) |
            (use_affine ? 0x1000u : 0u));
        uint16_t idx = d->tri_count++;
        GameRenderDefTri *t = &d->tris[idx];
        t->x0 = vslots[0]->sx; t->y0 = vslots[0]->sy;
        t->x1 = vslots[1]->sx; t->y1 = vslots[1]->sy;
        t->x2 = vslots[2]->sx; t->y2 = vslots[2]->sy;
        t->d0 = vslots[0]->depth;
        t->d1 = vslots[1]->depth;
        t->d2 = vslots[2]->depth;
        t->q0 = q[0];
        t->q1 = q[1];
        t->q2 = q[2];
        t->chart_flags = cflags;
        t->next = 0xffffu;
        unsigned p = bc->page & 31u;
        if (d->page_head[p] == 0xffffu) {
            d->page_head[p] = idx;
        } else {
            d->tris[page_tail[p]].next = idx;
        }
        page_tail[p] = idx;
        d->page_mask |= UINT32_C(1) << p;
        if (!d->min_page || bc->page < d->min_page) d->min_page = bc->page;
        if (bc->page > d->max_page) d->max_page = bc->page;
    } else {
        stage1_record_spill(d, face, bc->page);
    }
}
'''
        stage1_filter = '''        if (chart && stage) {
            int opaque_unclipped = nearest && !(texture.masked & RASTER_TEXTURE_MASK_ZERO);
            if (chart) {
                page_hits[bank_chart.page & 31u]++;
                if (bank_chart.page != pinned_page || !pinned_window) {
                    stage1_defer_face(deferred_out, page_tail, (uint16_t)i,
                                      &bank_chart, &texture, nearest, use_affine,
                                      vslots);
                    if (opaque_unclipped && bf_area >= (width > 80u ? 16384 : 4096) &&
                        (unsigned)(vslots[0]->depth - 2u) <= 65529u &&
                        (unsigned)(vslots[1]->depth - 2u) <= 65529u &&
                        (unsigned)(vslots[2]->depth - 2u) <= 65529u) {
                        depth_bump = 1u;
                        chart = 0;
                    } else {
                        continue;
                    }
                } else {
                    texture.pixels = pinned_window + bank_chart.offset;
                }
            }
        }'''
        stage2_bind_check = '''        if (chart) {
            if (bank_chart.page != pinned_page) continue;
            if (!pinned_window) return 4;
            texture.pixels = pinned_window + bank_chart.offset;
        }'''
        draw_call = '''            if (chart) {
                unsigned rmode = use_affine ? RASTER_AFFINE : RASTER_PERSPECTIVE_16;
                if (stage) {
                    result = game_raster_triangle_pretested(&surface, screen, rmode, 0, &texture, 0, hooks);
                } else {
                    result = game_raster_banked_pretested(&surface, screen, rmode, &texture, &bank_chart, 0, hooks);
                }
            } else {
                result = game_raster_triangle_pretested(&surface, screen, RASTER_FLAT, flat, 0, 0, hooks);
            }'''
    else:
        btx_init = ''
        bf_check_block = '''            if (bf_area < 0 && textures) {
                RasterTexture bf_tex;
                uint8_t bf_flat = 0;
                int bf_ch = world_texture_face(textures, i, mode, &bf_tex, &bf_flat);
                if (bf_ch < 0) return 4;
                if (bf_ch && !(bf_tex.masked & RASTER_TEXTURE_MASK_ZERO)) continue;
            }'''
        mat_decl = 'RasterTexture texture; uint8_t flat; int chart = 0;'
        mat_load_inline = '''flat = is_wld9 ? raw[6] : (uint8_t)word(raw + 12);
        if (textures) {
            chart = world_texture_face(textures, i, mode, &texture, &flat);
            if (chart < 0) return 4;
        }'''
        stage1_helpers = ''
        stage1_filter = '        (void)pinned_page; (void)pinned_window; (void)page_hits; (void)page_tail;'
        stage2_bind_check = '        (void)pinned_page; (void)pinned_window;'
        draw_call = '''            if (chart) {
                unsigned rmode = use_affine ? RASTER_AFFINE : RASTER_PERSPECTIVE_16;
                result = game_raster_triangle_pretested(&surface, screen, rmode, 0, &texture, 0, hooks);
            } else {
                result = game_raster_triangle_pretested(&surface, screen, RASTER_FLAT, flat, 0, 0, hooks);
            }'''

    core_start = source.index('static int world_render_band_core(')
    core_end = source.index('\n\nint world_render(', core_start)
    clipped_draw = ('''        if (chart) {
            unsigned rmode = RASTER_PERSPECTIVE_16;
            if (texture->width == 16u && texture->height == 16u) {
                int32_t min_q = projected_raster[0].q;
                if (projected_raster[1].q < min_q) min_q = projected_raster[1].q;
                if (projected_raster[2].q < min_q) min_q = projected_raster[2].q;
                int32_t cx0 = projected_raster[0].x, cx1 = cx0, cy0 = projected_raster[0].y, cy1 = cy0;
                if (projected_raster[1].x < cx0) cx0 = projected_raster[1].x; else if (projected_raster[1].x > cx1) cx1 = projected_raster[1].x;
                if (projected_raster[2].x < cx0) cx0 = projected_raster[2].x; else if (projected_raster[2].x > cx1) cx1 = projected_raster[2].x;
                if (projected_raster[1].y < cy0) cy0 = projected_raster[1].y; else if (projected_raster[1].y > cy1) cy1 = projected_raster[1].y;
                if (projected_raster[2].y < cy0) cy0 = projected_raster[2].y; else if (projected_raster[2].y > cy1) cy1 = projected_raster[2].y;
                if (surface->width <= 80u
                        ? (min_q >= 573440 || (cx1 - cx0 <= 320 && cy1 - cy0 <= 320))
                        : (min_q >= 838861 || (cx1 - cx0 <= 160 && cy1 - cy0 <= 160))) {
                    rmode = RASTER_AFFINE;
                }
            }
            result = stage
                ? game_raster_triangle_pretested(surface, projected_raster, rmode, 0, texture, 0, hooks)
                : game_raster_banked_pretested(surface, projected_raster, rmode, texture, bank_chart, 0, hooks);
        } else {
            result = game_raster_triangle_pretested(surface, projected_raster, RASTER_FLAT, flat, 0, 0, hooks);
        }''' if banked else '''        (void)stage;
        if (chart) {
            unsigned rmode = RASTER_PERSPECTIVE_16;
            if (texture->width == 16u && texture->height == 16u) {
                int32_t min_q = projected_raster[0].q;
                if (projected_raster[1].q < min_q) min_q = projected_raster[1].q;
                if (projected_raster[2].q < min_q) min_q = projected_raster[2].q;
                int32_t cx0 = projected_raster[0].x, cx1 = cx0, cy0 = projected_raster[0].y, cy1 = cy0;
                if (projected_raster[1].x < cx0) cx0 = projected_raster[1].x; else if (projected_raster[1].x > cx1) cx1 = projected_raster[1].x;
                if (projected_raster[2].x < cx0) cx0 = projected_raster[2].x; else if (projected_raster[2].x > cx1) cx1 = projected_raster[2].x;
                if (projected_raster[1].y < cy0) cy0 = projected_raster[1].y; else if (projected_raster[1].y > cy1) cy1 = projected_raster[1].y;
                if (projected_raster[2].y < cy0) cy0 = projected_raster[2].y; else if (projected_raster[2].y > cy1) cy1 = projected_raster[2].y;
                if (surface->width <= 80u
                        ? (min_q >= 573440 || (cx1 - cx0 <= 320 && cy1 - cy0 <= 320))
                        : (min_q >= 838861 || (cx1 - cx0 <= 160 && cy1 - cy0 <= 160))) {
                    rmode = RASTER_AFFINE;
                }
            }
            result = game_raster_triangle_pretested(surface, projected_raster, rmode, 0, texture, 0, hooks);
        } else {
            result = game_raster_triangle_pretested(surface, projected_raster, RASTER_FLAT, flat, 0, 0, hooks);
        }''')
    bank_param = ', const GameBankChart *bank_chart' if banked else ''
    bank_arg = ', &bank_chart' if banked else ''
    stage2_mat_load = ('''chart = scene_load_material_cold(textures, i, mode, raw, is_wld9, &texture, &flat, &bank_chart);
        if (chart < 0) return 4;''' if banked else mat_load_inline)
    new_core = f'''static inline void scene_purge_bank_cache(int active, const uint8_t *pinned_window)
{{
#ifdef __sh__
    if (active && pinned_window) {{
        /* Purge this CPU's L1 cache so the current SSF bank window is coherent. */
        __asm__ volatile("" ::: "memory");
        volatile uint8_t *ccr = (volatile uint8_t *)0xfffffe92u;
        *ccr = (uint8_t)((*ccr & 0xcfu) | 0x10u);
        __asm__ volatile("" ::: "memory");
    }}
#else
    (void)active;
    (void)pinned_window;
#endif
}}

static RENDER_SCENE_NOINLINE int32_t scene_persp_q(int32_t nearest, int32_t z)
{{
    if (z == nearest) return 1048576;
    uint32_t z_norm = 0;
    unsigned lz = game_render_norm32((uint32_t)z, &z_norm);
    unsigned k = (z_norm >> 23) & 255u;
    uint32_t y0 = game_render_recip256[k];
    uint32_t y1 = k < 255u ? game_render_recip256[k + 1u] : 32768u;
    uint32_t frac = (z_norm >> 15) & 255u;
    uint32_t r16 = y0 - (((y0 - y1) * frac) >> 8);
    uint32_t near_s = (uint32_t)nearest;
    if (lz & 16u) near_s <<= 16;
    if (lz & 8u)  near_s <<= 8;
    if (lz & 4u)  near_s <<= 4;
    if (lz & 2u)  near_s <<= 2;
    if (lz & 1u)  near_s <<= 1;
    uint64_t qp = (uint64_t)near_s * r16;
    uint32_t q = ((uint32_t)(qp >> 32) << 5) | ((uint32_t)qp >> 27);
    if (q < 1024u) q = 1024u;
    else if (q > 1048576u) q = 1048576u;
    return (int32_t)q;
}}

static RENDER_SCENE_NOINLINE void scene_fill_screen(RasterVertex screen[3],
                                                    GameRenderVertex *const vslots[3],
                                                    const RasterTexture *tex,
                                                    uint16_t depth_bump,
                                                    int32_t persp_nearest)
{{
    for (unsigned j = 0; j < 3u; ++j) {{
        screen[j].x = vslots[j]->sx;
        screen[j].y = vslots[j]->sy;
        screen[j].depth = (uint16_t)(vslots[j]->depth + depth_bump);
        screen[j].q = persp_nearest ? scene_persp_q(persp_nearest, vslots[j]->z) : 1048576;
    }}
    screen[0].u = 0; screen[0].v = 0;
    screen[1].u = tex ? (int32_t)tex->width * 65536 : 0; screen[1].v = 0;
    screen[2].u = 0; screen[2].v = tex ? (int32_t)tex->height * 65536 : 0;
}}

static RENDER_SCENE_COLD void stage1_init_deferred(GameRenderDeferred *d, uint8_t pinned_page,
                                                   uint16_t page_hits[32], uint16_t page_tail[32])
{{
    d->tri_count = 0;
    d->spill_count = 0;
    d->overflow = 0;
    d->min_page = 0;
    d->max_page = 0;
    d->dominant_page = pinned_page;
    d->page_mask = 0;
    for (unsigned p = 0; p < 32u; ++p) {{
        d->page_head[p] = 0xffffu;
        page_hits[p] = 0;
        page_tail[p] = 0xffffu;
    }}
}}

{stage1_helpers}static RENDER_SCENE_COLD void stage1_finish_deferred(GameRenderDeferred *d, uint8_t pinned_page, const uint16_t page_hits[32])
{{
    uint16_t best_hits = 0;
    uint8_t best_page = pinned_page;
    for (unsigned p = 0; p < 32u; ++p) {{
        if (page_hits[p] > best_hits) {{
            best_hits = page_hits[p];
            best_page = (uint8_t)p;
        }}
    }}
    d->dominant_page = best_page;
}}

static inline unsigned scene_bvh_index(const uint8_t *p)
{{
#if defined(GAME_BVH_COMPACT) && GAME_BVH_COMPACT
#ifdef __sh__
    return *(const uint16_t *)p;
#else
    return ((unsigned)p[0] << 8) | p[1];
#endif
#else
    return word(p);
#endif
}}

static RENDER_SCENE_COLD void prepare_band_caches(GameRenderVertex *vcache, GameRenderProjectionCache *pcache,
                                                  GameRenderCacheTag *ctag, const ViewPrepared *view)
{{
    for (unsigned i = 0; i < GAME_RENDER_VERTEX_CACHE_SLOTS; ++i) vcache[i].key = 0;
    for (unsigned i = 0; i < GAME_RENDER_PROJECTION_SLOTS; ++i) pcache->entries[i].z = 0;
    pcache->depth_bias = game_render_depth_bias(view->frustum.near_z, view->frustum.far_z);
    cache_tag_store(ctag, view);
}}

static RENDER_SCENE_COLD void scene_save_alias(GameRenderVertex **slot_ptr, GameRenderVertex *dst)
{{
    *dst = **slot_ptr;
    *slot_ptr = dst;
}}

{fetch_helpers}static RENDER_SCENE_COLD int scene_slots_depth_covered(const RasterSurface *surface,
                                                       GameRenderVertex *const vslots[3])
{{
    RasterVertex tmp_s[3];
    for (unsigned j = 0; j < 3u; ++j) {{
        tmp_s[j].x = vslots[j]->sx;
        tmp_s[j].y = vslots[j]->sy;
        tmp_s[j].depth = vslots[j]->depth;
    }}
    return game_render_cached_depth_covered(surface, tmp_s);
}}

static RENDER_SCENE_COLD int scene_small_z_occl(const uint16_t *dr0, unsigned w_bh_bw,
                                                GameRenderVertex *const vslots[3])
{{
    uint16_t d0 = vslots[0]->depth, d1 = vslots[1]->depth, d2 = vslots[2]->depth;
    uint16_t min_d = d0 < d1 ? d0 : d1;
    if (d2 < min_d) min_d = d2;
    uint16_t zt = (d0 == d1 && d0 == d2) ? d0 : (uint16_t)(min_d ? min_d - 1u : 0u);
    unsigned width = w_bh_bw >> 8;
    int bh = (int)((w_bh_bw >> 4) & 15u);
    int bw = (int)(w_bh_bw & 15u);
    const uint16_t *dr1 = dr0 + (unsigned)(bh - 1) * width;
    if (dr0[0] > zt || dr0[bw - 1] > zt || dr1[0] > zt || dr1[bw - 1] > zt) return 0;
    if (bw <= 2 && bh <= 2) return 1;
    const uint16_t *dr = dr0;
#if defined(__GNUC__) && !defined(__clang__)
#pragma GCC unroll 1
#endif
    for (int py = 0; py < bh; ++py, dr += width) {{
#if defined(__GNUC__) && !defined(__clang__)
#pragma GCC unroll 1
#endif
        for (int px = 0; px < bw; ++px) {{
            if (dr[px] > zt) return 0;
        }}
    }}
    return 1;
}}

static RENDER_SCENE_NOINLINE uint32_t scene_ratio_q20(uint32_t num, uint32_t den)
{{
    if (!num) return 0u;
    if (num >= den) return 1048576u;
    uint32_t d_norm = 0;
    unsigned lz = game_render_norm32(den, &d_norm);
    unsigned k = (d_norm >> 23) & 255u;
    uint32_t y0 = game_render_recip256[k];
    uint32_t y1 = k < 255u ? game_render_recip256[k + 1u] : 32768u;
    uint32_t frac = (d_norm >> 15) & 255u;
    uint32_t r16 = y0 - (((y0 - y1) * frac) >> 8);
    uint32_t ns = num;
    if (lz & 16u) ns <<= 16;
    if (lz & 8u)  ns <<= 8;
    if (lz & 4u)  ns <<= 4;
    if (lz & 2u)  ns <<= 2;
    if (lz & 1u)  ns <<= 1;
    uint64_t qp = (uint64_t)ns * r16;
    uint32_t q = ((uint32_t)(qp >> 32) << 5) | ((uint32_t)qp >> 27);
    return q > 1048576u ? 1048576u : q;
}}

static RENDER_SCENE_COLD int scene_clip_near_guard(
    const GameRenderFastView *fv, GameRenderVertex *const vslots[3],
    int chart, const RasterTexture *texture,
    GameRenderRasterTriangle *out_tris, uint32_t *out_count)
{{
    int32_t near_z = fv->near_z;
    int32_t iu[3] = {{0, chart ? (int32_t)texture->width * 65536 : 0, 0}};
    int32_t iv[3] = {{0, 0, chart ? (int32_t)texture->height * 65536 : 0}};
    GameRenderVertex poly[4];
    int32_t pu[4], pv[4];
    unsigned n = 0;
    for (unsigned j = 0; j < 3u; ++j) {{
        unsigned k = j == 2u ? 0u : j + 1u;
        const GameRenderVertex *a = vslots[j];
        const GameRenderVertex *b = vslots[k];
        int in_a = a->z >= near_z;
        int in_b = b->z >= near_z;
        if (in_a) {{
            if (n >= 4u) return 0;
            poly[n] = *a;
            pu[n] = iu[j];
            pv[n] = iv[j];
            ++n;
        }}
        if (in_a != in_b) {{
            if (n >= 4u) return 0;
            int64_t num64 = (int64_t)near_z - a->z;
            int64_t den64 = (int64_t)b->z - a->z;
            uint64_t an = num64 < 0 ? (uint64_t)(-num64) : (uint64_t)num64;
            uint64_t ad = den64 < 0 ? (uint64_t)(-den64) : (uint64_t)den64;
            if (!ad || ad > UINT32_MAX || an > ad) return 0;
            uint32_t t_q20 = scene_ratio_q20((uint32_t)an, (uint32_t)ad);
            GameRenderVertex cv;
            cv.x = a->x + (int32_t)(((int64_t)((int64_t)b->x - a->x) * t_q20) >> 20);
            cv.y = a->y + (int32_t)(((int64_t)((int64_t)b->y - a->y) * t_q20) >> 20);
            cv.z = near_z;
            cv.key = 0;
            if (!game_render_proj_slot(fv, &cv)) return 0;
            if (cv.sx < -4000 || cv.sx > 4000 || cv.sy < -4000 || cv.sy > 4000) return 0;
            poly[n] = cv;
            pu[n] = iu[j] + (int32_t)(((int64_t)(iu[k] - iu[j]) * t_q20) >> 20);
            pv[n] = iv[j] + (int32_t)(((int64_t)(iv[k] - iv[j]) * t_q20) >> 20);
            ++n;
        }}
    }}
    if (n < 3u) {{ *out_count = 0; return 1; }}
    int32_t min_z = poly[0].z, max_z = poly[0].z;
    for (unsigned j = 0; j < n; ++j) {{
        if (!(poly[j].key & 64u) && !game_render_proj_slot(fv, &poly[j])) return 0;
        if (poly[j].sx < -4000 || poly[j].sx > 4000 || poly[j].sy < -4000 || poly[j].sy > 4000) return 0;
        if (poly[j].z < min_z) min_z = poly[j].z;
        if (poly[j].z > max_z) max_z = poly[j].z;
    }}
    if ((uint32_t)min_z < (UINT32_C(1) << 22) && (uint32_t)max_z > ((uint32_t)min_z << 9))
        return 0;
    uint32_t tc = n - 2u;
    for (uint32_t t = 0; t < tc; ++t) {{
        unsigned idx[3] = {{0u, (unsigned)(t + 1u), (unsigned)(t + 2u)}};
        for (unsigned k = 0; k < 3u; ++k) {{
            unsigned vi = idx[k];
            RasterVertex *rv = &out_tris[t].vertices[k];
            rv->x = poly[vi].sx;
            rv->y = poly[vi].sy;
            rv->depth = poly[vi].depth;
            rv->u = pu[vi];
            rv->v = pv[vi];
            rv->q = chart ? scene_persp_q(min_z, poly[vi].z) : 1048576;
        }}
    }}
    *out_count = tc;
    return 1;
}}

static RENDER_SCENE_COLD int render_clipped_face(const GameRenderFastView *fv, RasterSurface *surface,
                                                 const WorldScene *s, const uint8_t *raw, int is_wld9,
                                                 GameRenderVertex *const vslots[3],
                                                 GameRenderRasterTriangle *proj_buf,
                                                 GameRenderProjectionCache *pcache, unsigned any,
                                                 int chart, uint8_t flat, const RasterTexture *texture
                                                 {bank_param}, int stage, const RasterHooks *hooks)
{{
    uint32_t count = 0;
    if ((any & 1u) && !(any & 2u) &&
        scene_clip_near_guard(fv, vslots, chart, texture, proj_buf, &count)) {{
        if (!count) return 0;
    }} else {{
        const ViewPrepared *view = fv->view;
        ViewVertex vertices[3];
        for (unsigned j = 0; j < 3; ++j) {{
            vertices[j].x = vslots[j]->x;
            vertices[j].y = vslots[j]->y;
            vertices[j].z = vslots[j]->z;
            {source_vert_j}
            if (v) {{
                for (unsigned k = 0; k < 4; ++k) vertices[j].attributes[k] = {attr_read};
            }} else {{
                for (unsigned k = 0; k < 4; ++k) vertices[j].attributes[k] = 0;
            }}
            if (chart) {{
                vertices[j].attributes[0] = j == 1 ? (int32_t)texture->width * 65536 : 0;
                vertices[j].attributes[1] = j == 2 ? (int32_t)texture->height * 65536 : 0;
            }}
        }}
        ViewStatus status = game_render_project_classified_raster(view, vertices, proj_buf,
                                                                  VIEW_TRIANGLE_CAPACITY, &count, pcache, any);
        if (status == VIEW_EMPTY) return 0;
        if (status != VIEW_OK) return 0x100 + (int)status;
    }}
    for (unsigned j = 0; j < count; ++j) {{
        RasterVertex projected_raster[3];
        RasterStatus result;
        for (unsigned k = 0; k < 3; ++k) {{
            projected_raster[k] = proj_buf[j].vertices[k];
            if (!chart) projected_raster[k].u = projected_raster[k].v = 0;
        }}
{clipped_draw}
        if (result != RASTER_OK && result != RASTER_DEGENERATE) return 0x200 + (int)result;
    }}
    return 0;
}}

static RENDER_SCENE_NOINLINE int stage2_draw_deferred_tris(
    RasterSurface *surface, const GameRenderDeferred *deferred_in,
    uint8_t pinned_page, const uint8_t *pinned_window, const RasterHooks *hooks)
{{
    uint16_t idx = deferred_in->page_head[pinned_page & 31u];
    if (idx == 0xffffu) return 0;
    if (!pinned_window) return 4;
    RasterTexture texture = {{0, 16u, 16u, RASTER_TEXTURE_CLAMP, 256u}};
    unsigned tri_service = 0;
    do {{
        if (!(tri_service++ & 7u)) progress(hooks);
        const GameRenderDefTri *t = &deferred_in->tris[idx];
        uint16_t cf = t->chart_flags;
        unsigned rmode;
        RasterVertex tri[3];
        tri[0].x = t->x0; tri[0].y = t->y0; tri[0].u = 0; tri[0].v = 0; tri[0].depth = t->d0;
        tri[1].x = t->x1; tri[1].y = t->y1; tri[1].u = 16 * 65536; tri[1].v = 0; tri[1].depth = t->d1;
        tri[2].x = t->x2; tri[2].y = t->y2; tri[2].u = 0; tri[2].v = 16 * 65536; tri[2].depth = t->d2;
        if (cf & 0x1000u) {{
            rmode = RASTER_AFFINE;
            tri[0].q = 1048576;
            tri[1].q = 1048576;
            tri[2].q = 1048576;
        }} else {{
            rmode = RASTER_PERSPECTIVE_16;
            tri[0].q = (int32_t)((uint32_t)t->q0 << 5);
            tri[1].q = (int32_t)((uint32_t)t->q1 << 5);
            tri[2].q = (int32_t)((uint32_t)t->q2 << 5);
        }}
        texture.pixels = pinned_window + ((uint32_t)(cf & 0x7ffu) << 8);
        texture.masked = (uint8_t)(RASTER_TEXTURE_CLAMP |
                                   ((cf & 0x800u) ? RASTER_TEXTURE_MASK_ZERO : 0u));
        RasterStatus res = game_raster_triangle_pretested(surface, tri, rmode, 0, &texture, 0, hooks);
        if (res != RASTER_OK && res != RASTER_DEGENERATE) return 0x200 + (int)res;
        idx = t->next;
    }} while (idx != 0xffffu);
    return 0;
}}

static RENDER_SCENE_COLD unsigned scene_lazy_proj_slots(const GameRenderFastView *fv,
                                                        GameRenderVertex *vslots[3])
{{
    for (unsigned j = 0; j < 3u; ++j) {{
        GameRenderVertex *c = vslots[j];
        if (!(c->key & 64u)) {{
            if (!game_render_proj_slot(fv, c)) return 0u;
        }}
    }}
    return 64u;
}}

static RENDER_SCENE_COLD int stage2_draw_spill(
    const WorldScene *s, const ViewCamera *snapshot,
    RasterSurface *surface, unsigned width, unsigned height,
    const RasterHooks *hooks, const WorldTextures *textures, unsigned mode,
    uint8_t pinned_page, const uint8_t *pinned_window,
    GameRenderBandScratch *scratch, const GameRenderDeferred *deferred_in,
    unsigned spill_first)
{{
    GameRenderVertex *vcache = scratch ? scratch->vertex_cache : vertex_cache;
    GameRenderProjectionCache *pcache = scratch ? &scratch->projection_cache : &projection_cache;
    GameRenderRasterTriangle *proj_buf = scratch ? scratch->projected : projected;
    GameRenderCacheTag *ctag = scratch ? &scratch->tag : &static_cache_tag;

    ViewPrepared view;
    if (cache_tag_matches(ctag, snapshot, s, width, height)) {{
        view = ctag->view;
    }} else {{
        ViewCamera camera = *snapshot;
        ViewFrustum frustum = {{s->near_z, s->far_z, s->tan_x, (int32_t)((uint32_t)s->tan_x * height / width)}};
        ViewViewport viewport = {{0, 0, (uint16_t)width, (uint16_t)height}};
        if (view_prepare(&camera, &frustum, &viewport, &view) != VIEW_OK) return 2;
        prepare_band_caches(vcache, pcache, ctag, &view);
    }}
    GameRenderFastView fast_view;
    game_render_fast_view_init(&fast_view, &view);
    progress(hooks);

{wld9_setup}
    const uint8_t *tri_base = s->data + s->triangle_offset;
{pos_base_decl}
    const unsigned tri_count = s->triangles;
    unsigned face_service = 0;
    for (unsigned def_idx = spill_first; def_idx < deferred_in->spill_count; ++def_idx) {{
        if (deferred_in->spill_pages[def_idx] != pinned_page) continue;
        unsigned i = deferred_in->spill_faces[def_idx];
        if (i >= tri_count) continue;
        GameRenderVertex *vslots[3];
        GameRenderVertex alias_slots[2];
        uint32_t keys[3];
        {mat_decl}
        if (!(face_service++ & 15u)) progress(hooks);

        const uint8_t *raw = tri_base + (i << 4);
{wld9_cull}
{stage2_fetch_block}
        unsigned any = (keys[0] | keys[1] | keys[2]) & 63u;
        unsigned all_proj = keys[0] & keys[1] & keys[2] & 64u;
        if (!all_proj && !(any & 3u)) all_proj = scene_lazy_proj_slots(&fast_view, vslots);

        int32_t z0 = vslots[0]->z, z1 = vslots[1]->z, z2 = vslots[2]->z;
        int32_t near_z = z0, far_z = z0;
        if (z1 < near_z) near_z = z1; else if (z1 > far_z) far_z = z1;
        if (z2 < near_z) near_z = z2; else if (z2 > far_z) far_z = z2;

        int32_t nearest = 0;
        int32_t sx0 = 0, sx1 = 0, sy0 = 0, sy1 = 0;
        if (all_proj && (((uint32_t)near_z >= (UINT32_C(1) << 22)) ||
                         ((uint32_t)far_z <= ((uint32_t)near_z << 9)))) {{
            int32_t vx0 = vslots[0]->sx, vy0 = vslots[0]->sy;
            int32_t vx1 = vslots[1]->sx, vy1 = vslots[1]->sy;
            int32_t vx2 = vslots[2]->sx, vy2 = vslots[2]->sy;
            int32_t bf_area = (vx1 - vx0) * (vy2 - vy0) - (vy1 - vy0) * (vx2 - vx0);
            if (!bf_area) continue;
            if (scene_slots_depth_covered(surface, vslots)) continue;
            sx0 = sx1 = vx0; sy0 = sy1 = vy0;
            if (vx1 < sx0) sx0 = vx1; else if (vx1 > sx1) sx1 = vx1;
            if (vx2 < sx0) sx0 = vx2; else if (vx2 > sx1) sx1 = vx2;
            if (vy1 < sy0) sy0 = vy1; else if (vy1 > sy1) sy1 = vy1;
            if (vy2 < sy0) sy0 = vy2; else if (vy2 > sy1) sy1 = vy2;
            nearest = near_z;
        }}
        {stage2_mat_load}
{stage2_bind_check}
        if (nearest) {{
            int use_affine = 0;
            if (chart && texture.width == 16u && texture.height == 16u) {{
                int32_t dz = far_z - nearest;
                int32_t dx = sx1 - sx0;
                int32_t dy = sy1 - sy0;
                if (width <= 80u) {{
                    if (dz <= (nearest >> 2) || (dx <= 160 && dy <= 160)) {{
                        use_affine = 1;
                    }}
                }} else {{
                    if (dz <= (nearest >> 2) || (dx <= 192 && dy <= 192)) {{
                        use_affine = 1;
                    }}
                }}
            }}
            RasterVertex screen[3];
            scene_fill_screen(screen, vslots, chart ? &texture : 0, 0u, (!use_affine && chart) ? nearest : 0);
            RasterStatus res = chart
                ? game_raster_triangle_pretested(surface, screen, use_affine ? RASTER_AFFINE : RASTER_PERSPECTIVE_16, 0, &texture, 0, hooks)
                : game_raster_triangle_pretested(surface, screen, RASTER_FLAT, flat, 0, 0, hooks);
            if (res != RASTER_OK && res != RASTER_DEGENERATE) return 0x200 + (int)res;
        }} else {{
            int clip_err = render_clipped_face(&fast_view, surface, s, raw, is_wld9, vslots, proj_buf,
                                               pcache, any, chart, flat, &texture{bank_arg}, 2, hooks);
            if (clip_err) return clip_err;
        }}
    }}
    progress(hooks);
    return 0;
}}

static RENDER_SCENE_COLD int world_render_setup(
    const WorldScene *s, const ViewCamera *snapshot,
    unsigned width, unsigned height,
    unsigned clip_x0, unsigned clip_x1, unsigned clip_y0, unsigned clip_y1,
    RasterSurface *surface, ViewPrepared *view,
    GameRenderVertex *vcache, GameRenderProjectionCache *pcache, GameRenderCacheTag *ctag,
    GameNearCursor *cursor, const WorldBvh *bvh, const RasterHooks *hooks,
    int stage, uint8_t pinned_page, GameRenderDeferred *deferred_out,
    uint16_t page_hits[32], uint16_t page_tail[32], int *ordered_out)
{{
    ViewCamera camera = *snapshot;
    ViewFrustum frustum = {{s->near_z, s->far_z, s->tan_x, (int32_t)((uint32_t)s->tan_x * height / width)}};
    ViewViewport viewport = {{0, 0, (uint16_t)width, (uint16_t)height}};
    if (view_prepare(&camera, &frustum, &viewport, view) != VIEW_OK) return 2;
    if (raster_clear(surface, 255, hooks) != RASTER_OK) return 2;
    if (stage == 1) stage1_init_deferred(deferred_out, pinned_page, page_hits, page_tail);
    prepare_band_caches(vcache, pcache, ctag, view);
    progress(hooks);
    int ordered = 0;
    cursor->leaf_min_size = 0;
    cursor->leaf_size_scale = 0;
#ifdef GAME_RENDER_DEPTH_TILES
    cursor->use_depth_tiles = 0;
#endif
    if (bvh) {{
        ordered = game_bvh_near_begin_rect(cursor, bvh, view, clip_x0, clip_x1, clip_y0, clip_y1);
#ifdef GAME_RENDER_DEPTH_TILES
        if (ordered) {{
            cursor->use_depth_tiles = render_depth_tiles_eligible(surface);
            if (cursor->use_depth_tiles) render_depth_tiles_reset(&cursor->depth_tiles);
        }}
#endif
    }}
    *ordered_out = ordered;
    return 0;
}}

static RENDER_SCENE_HOT int world_render_band_exec(const WorldScene *s, const ViewCamera *snapshot,
                                  unsigned width, unsigned height,
                                  unsigned clip_x0, unsigned clip_x1,
                                  unsigned clip_y0, unsigned clip_y1,
                                  uint8_t *color, uint16_t *depth, const RasterHooks *hooks,
                                  const WorldTextures *textures, unsigned mode, const WorldBvh *bvh,
                                  int stage, uint8_t pinned_page, const uint8_t *pinned_window,
                                  GameRenderBandScratch *scratch, GameRenderDeferred *deferred_out)
{{
    if (clip_x0 >= clip_x1 || clip_x1 > width || clip_y0 >= clip_y1 || clip_y1 > height) return 1;
    if (!s || !color || !depth || !width || width > 160 || !height || height > 112 ||
        !snapshot || mode > WORLD_BAKED || (mode && !textures) ||
        (textures && textures->faces != s->triangles)) return 1;

    RasterSurface surface = {{color, depth, (uint16_t)width, (uint16_t)height, (uint16_t)width,
                              (uint16_t)clip_x0, (uint16_t)clip_y0, (uint16_t)clip_x1, (uint16_t)clip_y1, width * height}};
    scene_purge_bank_cache(stage, pinned_window);

    GameRenderVertex *vcache = scratch ? scratch->vertex_cache : vertex_cache;
    GameRenderProjectionCache *pcache = scratch ? &scratch->projection_cache : &projection_cache;
    GameRenderRasterTriangle *proj_buf = scratch ? scratch->projected : projected;
    GameRenderCacheTag *ctag = scratch ? &scratch->tag : &static_cache_tag;

    ViewPrepared view;
    GameNearCursor cursor;
    uint16_t page_hits[32];
    uint16_t page_tail[32];
    int ordered = 0;
    int setup_err = world_render_setup(s, snapshot, width, height, clip_x0, clip_x1, clip_y0, clip_y1,
                                       &surface, &view, vcache, pcache, ctag, &cursor, bvh, hooks,
                                       stage, pinned_page, deferred_out, page_hits, page_tail, &ordered);
    if (setup_err) return setup_err;
    GameRenderFastView fast_view;
    game_render_fast_view_init(&fast_view, &view);

{wld9_setup}
{btx_init}
    const uint8_t *tri_base = s->data + s->triangle_offset;
{pos_base_decl}
    const unsigned tri_count = s->triangles;
#if defined(GAME_BVH_COMPACT) && GAME_BVH_COMPACT
    const unsigned bvh_idx_stride = 2u;
#else
    const unsigned bvh_idx_stride = 4u;
#endif
    const uint8_t *bvh_idx_ptr = 0;
    const int bvh_size_sorted = (bvh && bvh->data && bvh->bytes >= 8u &&
                                 bvh->data[3] == '3' && bvh->data[7] >= 3u);
    unsigned leaf_rem = 0;
    uint8_t leaf_min_size = 0;
    unsigned seq_i = 0;
    unsigned face_service = 0;

    for (;;) {{
        unsigned i;
        if (leaf_rem) {{
            i = scene_bvh_index(bvh_idx_ptr);
            bvh_idx_ptr += bvh_idx_stride;
            --leaf_rem;
        }} else if (ordered) {{
            unsigned leaf_first = 0;
            leaf_rem = game_bvh_near_leaf(&cursor, bvh, &view, &surface, hooks, &leaf_first);
            if (!leaf_rem) break;
            leaf_min_size = cursor.leaf_min_size;
            bvh_idx_ptr = bvh->data + bvh->index_offset + leaf_first * bvh_idx_stride;
            i = scene_bvh_index(bvh_idx_ptr);
            bvh_idx_ptr += bvh_idx_stride;
            --leaf_rem;
        }} else {{
            if (seq_i >= tri_count) break;
            i = seq_i++;
        }}
        if (i >= tri_count) break;

        const uint8_t *raw = tri_base + (i << 4);
        if (is_wld9 && leaf_min_size && raw[11] && raw[11] < leaf_min_size) {{
            if (bvh_size_sorted) leaf_rem = 0;
            continue;
        }}
{wld9_cull}
        if (!(face_service++ & 63u)) progress(hooks);
        GameRenderVertex *vslots[3];
        GameRenderVertex alias_slots[2];
        uint32_t keys[3];
{band_fetch_block}
        unsigned any = (keys[0] | keys[1] | keys[2]) & 63u;
        unsigned all_proj = keys[0] & keys[1] & keys[2] & 64u;
        if (!all_proj && !(any & 3u)) all_proj = scene_lazy_proj_slots(&fast_view, vslots);

        int32_t z0 = vslots[0]->z, z1 = vslots[1]->z, z2 = vslots[2]->z;
        int32_t near_z = z0, far_z = z0;
        if (z1 < near_z) near_z = z1; else if (z1 > far_z) far_z = z1;
        if (z2 < near_z) near_z = z2; else if (z2 > far_z) far_z = z2;

        int32_t nearest = 0;
        int32_t bf_area = 0;
        int32_t dx = 0, dy = 0;
        if (all_proj && (((uint32_t)near_z >= (UINT32_C(1) << 22)) ||
                         ((uint32_t)far_z <= ((uint32_t)near_z << 9)))) {{
            int32_t vx0 = vslots[0]->sx, vy0 = vslots[0]->sy;
            int32_t vx1 = vslots[1]->sx, vy1 = vslots[1]->sy;
            int32_t vx2 = vslots[2]->sx, vy2 = vslots[2]->sy;
            bf_area = (vx1 - vx0) * (vy2 - vy0) - (vy1 - vy0) * (vx2 - vx0);
            if (!bf_area) continue;
            int32_t sx0 = vx0, sx1 = vx0, sy0 = vy0, sy1 = vy0;
            if (vx1 < sx0) sx0 = vx1; else if (vx1 > sx1) sx1 = vx1;
            if (vx2 < sx0) sx0 = vx2; else if (vx2 > sx1) sx1 = vx2;
            if (vy1 < sy0) sy0 = vy1; else if (vy1 > sy1) sy1 = vy1;
            if (vy2 < sy0) sy0 = vy2; else if (vy2 > sy1) sy1 = vy2;
            int bx0 = (int)((uint32_t)(sx0 + 16391) >> 4) - 1024;
            if (bx0 < (int)clip_x0) bx0 = (int)clip_x0;
            int bx1 = (int)((uint32_t)(sx1 + 16392) >> 4) - 1024;
            if (bx1 > (int)clip_x1) bx1 = (int)clip_x1;
            if (bx0 >= bx1) continue;
            int by0 = (int)((uint32_t)(sy0 + 16391) >> 4) - 1024;
            if (by0 < (int)clip_y0) by0 = (int)clip_y0;
            int by1 = (int)((uint32_t)(sy1 + 16392) >> 4) - 1024;
            if (by1 > (int)clip_y1) by1 = (int)clip_y1;
            if (by0 >= by1) continue;
            dx = sx1 - sx0;
            dy = sy1 - sy0;
{bf_check_block}
            nearest = near_z;
            int bw = bx1 - bx0, bh = by1 - by0;
            if (!game_raster_owners && bw <= 4 && bh <= 4 && dx <= 1024 && dy <= 1024) {{
                uint16_t min_d = vslots[0]->depth;
                if (vslots[1]->depth < min_d) min_d = vslots[1]->depth;
                if (vslots[2]->depth < min_d) min_d = vslots[2]->depth;
                const uint16_t *dr0 = depth + (unsigned)by0 * width + (unsigned)bx0;
                uint16_t z0_buf = dr0[0];
                if (z0_buf <= min_d) {{
                    if (bw == 1 && bh == 1) {{
                        if (z0_buf < min_d ||
                            (vslots[0]->depth == vslots[1]->depth && vslots[0]->depth == vslots[2]->depth))
                            continue;
                    }} else if (scene_small_z_occl(dr0, (width << 8) | ((unsigned)bh << 4) | (unsigned)bw, vslots)) {{
                        continue;
                    }}
                }}
            }} else if ((dx > 96 || dy > 96)
#ifdef GAME_RENDER_DEPTH_TILES
                && (!cursor.use_depth_tiles || cursor.depth_tiles.any_covered)
#endif
            ) {{
                uint16_t min_d = vslots[0]->depth;
                if (vslots[1]->depth < min_d) min_d = vslots[1]->depth;
                if (vslots[2]->depth < min_d) min_d = vslots[2]->depth;
                int cx = (int)((unsigned)(bx0 + bx1) >> 1);
                int cy = (int)((unsigned)(by0 + by1) >> 1);
                if (depth[(unsigned)cy * width + (unsigned)cx] < min_d &&
                    scene_slots_depth_covered(&surface, vslots))
                    continue;
            }}
        }}
        {mat_decl}
        {mat_load_inline}
        int use_affine = 0;
        if (nearest && chart && texture.width == 16u && texture.height == 16u) {{
            int32_t dz = far_z - nearest;
            if (width <= 80u) {{
                if (dz <= (nearest >> 2) || (dx <= 160 && dy <= 160)) {{
                    use_affine = 1;
                }}
            }} else {{
                if (dz <= (nearest >> 2) || (dx <= 192 && dy <= 192)) {{
                    use_affine = 1;
                }}
            }}
        }}
        uint16_t depth_bump = 0;
{stage1_filter}
        if (game_raster_owners) game_raster_face = (uint16_t)i;
        if (nearest) {{
            RasterVertex screen[3];
            scene_fill_screen(screen, vslots, chart ? &texture : 0, depth_bump, (!use_affine && chart) ? nearest : 0);
            RasterStatus result;
{draw_call}
            if (result != RASTER_OK && result != RASTER_DEGENERATE) return 0x200u + result;
        }} else {{
            int clip_err = render_clipped_face(&fast_view, &surface, s, raw, is_wld9, vslots, proj_buf,
                                               pcache, any, chart, flat, &texture{bank_arg}, stage, hooks);
            if (clip_err) return clip_err;
        }}
    }}
    if (stage == 1) stage1_finish_deferred(deferred_out, pinned_page, page_hits);
    progress(hooks);
    return ordered && cursor.failed ? 5 : 0;
}}

static int world_render_band_core(const WorldScene *s, const ViewCamera *snapshot,
                                  unsigned width, unsigned height, unsigned clip_y0, unsigned clip_y1,
                                  uint8_t *color, uint16_t *depth, WorldStats *stats,
                                  const RasterHooks *hooks, const WorldClock *clock,
                                  const WorldTextures *textures, unsigned mode, const WorldBvh *bvh,
                                  GameRenderBandScratch *scratch)
{{
    (void)stats;
    (void)clock;
    return world_render_band_exec(s, snapshot, width, height, 0u, width, clip_y0, clip_y1,
                                  color, depth, hooks, textures, mode, bvh,
                                  0, 0, 0, scratch, 0);
}}'''
    source = source[:core_start] + new_core + source[core_end:]
    # Note: remove unused static now() / read_group() warning? Check if now() is unused!
    source = source.replace(
        'static uint32_t now(const WorldClock *clock)\n{return clock && clock->now ? clock->now(clock->context) : 0;}\n',
        '',
    )
    return source + '''
RENDER_SCENE_COLD int game_render_world_rect_stage1(const WorldScene *scene, const ViewCamera *camera,
                                  unsigned width, unsigned height,
                                  unsigned clip_x0, unsigned clip_x1,
                                  unsigned clip_y0, unsigned clip_y1,
                                  uint8_t *color, uint16_t *depth,
                                  const RasterHooks *hooks, const WorldTextures *textures,
                                  unsigned mode, const WorldBvh *bvh,
                                  uint8_t pinned_page, const uint8_t *pinned_window,
                                  void *scratch, unsigned scratch_bytes,
                                  GameRenderDeferred *deferred)
{
    if (!deferred) return 1;
    if (scratch && (scratch_bytes < sizeof(GameRenderBandScratch) || ((uintptr_t)scratch & 3u)))
        return 1;
    return world_render_band_exec(scene, camera, width, height, clip_x0, clip_x1, clip_y0, clip_y1,
                                  color, depth, hooks, textures, mode, bvh,
                                  1, pinned_page, pinned_window,
                                  (GameRenderBandScratch *)scratch, deferred);
}

RENDER_SCENE_COLD int game_render_world_rect_stage2(const WorldScene *scene, const ViewCamera *camera,
                                  unsigned width, unsigned height,
                                  unsigned clip_x0, unsigned clip_x1,
                                  unsigned clip_y0, unsigned clip_y1,
                                  uint8_t *color, uint16_t *depth,
                                  const RasterHooks *hooks, const WorldTextures *textures,
                                  unsigned mode, uint8_t pinned_page, const uint8_t *pinned_window,
                                  void *scratch, unsigned scratch_bytes,
                                  const GameRenderDeferred *deferred)
{
    if (!deferred) return 1;
    if (scratch && (scratch_bytes < sizeof(GameRenderBandScratch) || ((uintptr_t)scratch & 3u)))
        return 1;
    if (!(deferred->page_mask & (UINT32_C(1) << (pinned_page & 31u)))) return 0;
    if (clip_x0 >= clip_x1 || clip_x1 > width || clip_y0 >= clip_y1 || clip_y1 > height) return 1;
    if (!scene || !color || !depth || !width || width > 160 || !height || height > 112 ||
        !camera || mode > WORLD_BAKED || (mode && !textures) ||
        (textures && textures->faces != scene->triangles)) return 1;

    RasterSurface surface = {color, depth, (uint16_t)width, (uint16_t)height, (uint16_t)width,
                             (uint16_t)clip_x0, (uint16_t)clip_y0, (uint16_t)clip_x1, (uint16_t)clip_y1, width * height};
    scene_purge_bank_cache(2, pinned_window);

    int err = stage2_draw_deferred_tris(&surface, deferred, pinned_page, pinned_window, hooks);
    if (err) return err;
    if (!deferred->spill_count) {
        progress(hooks);
        return 0;
    }
    unsigned spill_first = 0;
    while (spill_first < deferred->spill_count &&
           deferred->spill_pages[spill_first] != pinned_page) {
        ++spill_first;
    }
    if (spill_first >= deferred->spill_count) {
        progress(hooks);
        return 0;
    }
    return stage2_draw_spill(scene, camera, &surface, width, height, hooks, textures, mode,
                             pinned_page, pinned_window, (GameRenderBandScratch *)scratch,
                             deferred, spill_first);
}

RENDER_SCENE_COLD int game_render_world_band_stage1(const WorldScene *scene, const ViewCamera *camera,
                                  unsigned width, unsigned height, unsigned clip_y0, unsigned clip_y1,
                                  uint8_t *color, uint16_t *depth,
                                  const RasterHooks *hooks, const WorldTextures *textures,
                                  unsigned mode, const WorldBvh *bvh,
                                  uint8_t pinned_page, const uint8_t *pinned_window,
                                  void *scratch, unsigned scratch_bytes,
                                  GameRenderDeferred *deferred)
{
    return game_render_world_rect_stage1(scene, camera, width, height, 0u, width, clip_y0, clip_y1,
                                         color, depth, hooks, textures, mode, bvh,
                                         pinned_page, pinned_window, scratch, scratch_bytes, deferred);
}

RENDER_SCENE_COLD int game_render_world_band_stage2(const WorldScene *scene, const ViewCamera *camera,
                                  unsigned width, unsigned height, unsigned clip_y0, unsigned clip_y1,
                                  uint8_t *color, uint16_t *depth,
                                  const RasterHooks *hooks, const WorldTextures *textures,
                                  unsigned mode, uint8_t pinned_page, const uint8_t *pinned_window,
                                  void *scratch, unsigned scratch_bytes,
                                  const GameRenderDeferred *deferred)
{
    return game_render_world_rect_stage2(scene, camera, width, height, 0u, width, clip_y0, clip_y1,
                                         color, depth, hooks, textures, mode,
                                         pinned_page, pinned_window, scratch, scratch_bytes, deferred);
}
'''


def integrate(baseline: Path, destination: Path, features):
    """Create replacement translation units from pinned baseline source files."""
    features = set(features)
    if 'dual-core-bands' in features:
        features.update(('near-first-high', 'fast-geometry', 'fast-raster-loop', 'fast-gradient', 'stack-bvh-open'))
    if 'fast-geometry' in features:
        features.update(('fast-gradient', 'guard-band-clip', 'backface-cull'))
    if 'fast-raster-loop' in features:
        features.update(('fast-span-div', 'fast-clamp', 'near-first', 'edge-walk', 'batch-world-hooks'))
    if 'near-first-high' in features:
        features.update(('near-first', 'cache', 'projection-cache'))
    if 'guard-band-clip' in features:
        features.add('reject-before-texture')
    if 'fast-span-div' in features:
        features.add('small-spans')
    if 'fast-gradient' in features:
        features.add('gradient')
    if 'shared-group-depth' in features:
        features.update(('near-first', 'grouped-depth-rejection'))
    if 'gradient-device' in features:
        features.update(('gradient', 'device-divide'))
    if 'grouped-depth-rejection' in features:
        features.update(('shared-world-positions', 'cached-depth-rejection', 'device-divide'))
    if 'reuse-cached-triangle' in features:
        features.update(('cached-depth-rejection', 'device-divide'))
    if 'reject-before-texture' in features:
        features.update(('cached-depth-rejection', 'exact-depth-quantization'))
    if 'batch-world-hooks' in features:
        features.update(('edge-walk', 'near-first', 'reject-before-texture'))
    if 'exact-depth-quantization' in features:
        features.update(('device-divide', 'exact-fractions'))
    if 'cached-depth-rejection' in features:
        features.update(('gameplay-render', 'depth-rejection', 'cached-outcodes'))
    if 'shared-world-positions' in features:
        features.add('cached-outcodes')
    if 'clip-reuse' in features:
        features.add('cached-outcodes')
    if 'cached-outcodes' in features:
        features.update(('cache', 'unclipped-projection'))
    if 'device-divide' in features:
        features.update(('projection-cache', 'small-spans'))
    if 'exact-fractions' in features:
        features.add('projection-cache')
    if 'unclipped-projection' in features:
        features.add('projection-cache')
    if 'depth-rejection' in features:
        features.add('gradient')
    if 'projection-cache' in features:
        features.update(('project', 'clip'))
    if 'inherited-frustum' in features:
        features.add('frustum-support')
    if 'depth-tiles' in features and 'near-first' not in features:
        raise ValueError('Depth tiles require the ordered BVH renderer')
    if 'full-span-divisor' in features and 'near-first' not in features:
        raise ValueError('Full-span division requires the ordered rasterizer')
    if 'compact-view-code' in features and 'unclipped-projection' not in features:
        raise ValueError('Compact view code requires classified projection')
    transforms = (
        ('cache', 'scene.c', bounded_scene, 'vertex_cache.h'),
        ('small-spans', 'raster.c', raster_small_spans, None),
        ('row-hooks', 'raster.c', raster_row_hooks, None),
        ('gradient', 'raster.c', shared_gradient_division, 'gradient_divide.h'),
        ('clip', 'view.c', compact_clipping, None),
        ('project', 'view.c', reuse_projection, None),
        ('projection-cache', 'view.c', cache_projection_view, 'projection_cache.h'),
        ('projection-cache', 'scene.c', cache_projection_scene, None),
        ('affine-profile', 'scene.c', affine_scene, None),
        ('source-visibility', 'scene.c', source_visibility_scene, 'source_visibility_render.h'),
        ('device-divide', 'raster.c', device_raster_division, None),
        ('device-divide', 'view.c', device_projection_division, None),
        ('exact-fractions', 'view.c', exact_fraction_division, None),
        ('deferred-banks', 'scene.c', deferred_bank_scene, None),
        ('deferred-banks', 'raster.c', deferred_bank_raster, None),
        ('unclipped-projection', 'view.c', unclipped_projection, None),
        ('depth-rejection', 'raster.c', depth_rejection, None),
        ('cached-outcodes', 'view.c', cached_outcode_view, None),
        ('cached-outcodes', 'scene.c', cached_outcode_scene, None),
        ('clip-reuse', 'view.c', reuse_clip_planes, None),
        ('clip-reuse', 'view.c', reuse_project_outcodes, None),
        ('edge-walk', 'raster.c', raster_edge_walk, None),
        ('fast-clamp', 'raster.c', raster_fast_clamp, None),
        ('frustum-support', 'bvh.c', frustum_support_bvh, 'frustum_support.h'),
        ('compact-bvh', 'bvh.c', compact_bvh_layout, None),
        ('inherited-frustum', 'bvh.c', inherited_frustum_planes, None),
        ('shared-world-positions', 'scene.c', shared_world_positions, None),
        ('shared-world-positions', 'bvh.c', shared_bvh_positions, None),
        ('gameplay-render', 'scene.c', gameplay_scene, None),
        ('gameplay-render', 'raster.c', gameplay_raster, None),
        ('gameplay-render', 'bvh.c', gameplay_bvh, None),
        ('cached-depth-rejection', 'scene.c', cached_depth_scene, None),
        ('cached-depth-rejection', 'raster.c', cached_depth_raster, None),
        ('grouped-depth-rejection', 'scene.c', grouped_depth_scene, 'group_depth.h'),
        ('gradient-device', 'raster.c', lambda source: replace_once(source, '#include "gradient_divide.h"',
            '#define GAME_RENDER_GRADIENT_DIVU\n#include "gradient_divide.h"'), None),
        ('near-first', 'scene.c', near_first_scene, 'ordering.h'),
        ('near-first', 'bvh.c', near_first_bvh, 'near_bvh.h'),
        ('near-first', 'raster.c', near_first_raster, 'group_depth.h'),
        ('full-span-divisor', 'raster.c', full_span_divisor, None),
        ('reuse-cached-triangle', 'scene.c', reuse_cached_triangle, None),
        ('exact-depth-quantization', 'view.c', quantized_depth_view, 'depth_quantization.h'),
        ('exact-depth-quantization', 'scene.c', quantized_depth_scene, None),
        ('reject-before-texture', 'view.c', split_geometry_projection, None),
        ('reject-before-texture', 'scene.c', reject_before_texture_scene, None),
        ('reject-before-texture', 'raster.c', reject_subpixel_raster, None),
        ('batch-world-hooks', 'scene.c', batch_world_hooks, None),
        ('batch-world-hooks', 'raster.c', batch_raster_hooks, None),
        ('packed-clear', 'raster.c', packed_clear, None),
        ('multiply-expand4', 'expand.c', multiply_expand4, None),
        ('depth-tiles', 'scene.c', depth_tiles_scene, 'depth_tiles.h'),
        ('depth-tiles', 'bvh.c', lambda source: '#define GAME_RENDER_DEPTH_TILES 1\n' + source, None),
        ('depth-tiles', 'raster.c', lambda source: '#define GAME_RENDER_DEPTH_TILES 1\n' + source, None),
        ('shared-group-depth', 'scene.c', lambda source: '#define GAME_RENDER_GROUP_CONSUMER 1\n' + source, None),
        ('shared-group-depth', 'bvh.c', lambda source: '#define GAME_RENDER_GROUP_PROVIDER 1\n' + source, None),
        ('compact-view-code', 'view.c', compact_view_code, None),
        ('fast-gradient', 'raster.c', fast_gradient_raster, 'recip_lut.h'),
        ('fast-gradient', 'view.c', fast_gradient_view, 'recip_lut.h'),
        ('fast-gradient', 'scene.c', fast_gradient_scene, 'recip_lut.h'),
        ('fast-gradient', 'bvh.c', fast_gradient_bvh, 'recip_lut.h'),
        ('fast-span-div', 'raster.c', fast_span_div_raster, 'recip_lut.h'),
        ('guard-band-clip', 'view.c', guard_band_clip_view, None),
        ('guard-band-clip', 'scene.c', guard_band_clip_scene, None),
        ('backface-cull', 'raster.c', backface_cull_raster, None),
        ('backface-cull', 'scene.c', backface_cull_scene, None),
        ('near-first-high', 'scene.c', near_first_high_scene, None),
        ('stack-bvh-open', 'bvh.c', stack_bvh_open, None),
        ('fast-geometry', 'view.c', fast_geometry_view, 'vertex_cache.h'),
        ('fast-raster-loop', 'raster.c', fast_raster_loop, None),
        ('dual-core-bands', 'scene.c', dual_core_world_scene, None),
    )
    destination.mkdir(parents=True, exist_ok=True)
    outputs = {}
    for feature, filename, transform, header in transforms:
        if feature not in features:
            continue
        current = outputs.get(filename)
        if current is None:
            current = (baseline / filename).read_text(encoding='utf-8')
        outputs[filename] = transform(current)
        if header:
            shutil.copyfile(Path(__file__).with_name(header), destination / header)
    for filename, source in outputs.items():
        (destination / filename).write_text(source, encoding='utf-8')
    if 'source-visibility' in features:
        for filename in ('source_visibility.h', 'source_visibility.c'):
            shutil.copyfile(Path(__file__).with_name(filename), destination / filename)
        outputs['source_visibility.c'] = None
    if 'device-divide' in features:
        pins = {
            'divide.c': '7ebedb9cb2d50196d3ae7d886b767d6f4e533815dd0e56bff69a515910146cff',
            'divide.h': 'e31ac5f2e1794762025019ed8b99f816af8c853e1f231d3bf9dd8ab091250d7e',
        }
        for filename, expected in pins.items():
            source = Path(__file__).resolve().parents[1] / 'divide' / filename
            if hashlib.sha256(source.read_bytes()).hexdigest() != expected:
                raise ValueError('Internal divide primitive pin mismatch')
            shutil.copyfile(source, destination / filename)
        outputs['divide.c'] = None
    return [destination / filename for filename in outputs]
