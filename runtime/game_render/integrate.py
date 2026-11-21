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
    for old, new, count in (
        ('word(data)!=0x42564831 || word(data+4)!=1', 'word(data)!=BVH_MAGIC || word(data+4)!=BVH_VERSION', 1),
        ('b.nodes*32', 'b.nodes*BVH_NODE_BYTES', 1),
        ('b.faces*4', 'b.faces*BVH_INDEX_BYTES', 1),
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
    source = replace_once(source, 'word(data)!=0x574c4435', 'word(data)!=0x574c4436')
    source = replace_once(source, '    if(s.vertices!=WORLD_VERTEX_COUNT', '''    uint32_t positions = word(data + 56);
    if (!positions || positions > s.vertices || positions > 65536 || s.vertices > 65536 || word(data + 60)) return 0;
    if(s.vertices!=WORLD_VERTEX_COUNT''')
    source = replace_once(source, 's.vertex_offset!=64 || s.triangle_offset!=64+s.vertices*28',
                          's.vertex_offset!=64+positions*12 || s.triangle_offset!=s.vertex_offset+s.vertices*16')
    source = replace_once(source, '        for(j=0;j<3;j++)if(word(t+j*4)>=s.vertices)return 0;', '''        for (j = 0; j < 3; ++j) {
            uint32_t reference = word(t + j * 4);
            if ((reference & 65535u) >= s.vertices || (reference >> 16) >= positions) return 0;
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
                        '''        unsigned position = word(triangle + i * 4) >> 16;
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
    source = replace_once(source, 'word(data)!=0x574c4436 ||', '')
    source = replace_once(source, '    uint32_t positions = word(data + 56);',
                          '''    uint32_t magic = word(data), positions = word(data + 56);
    uint32_t groups = word(data + 60);
    int packed_groups = magic == 0x574c4438;
    if ((magic != 0x574c4436 && magic != 0x574c4437 && !packed_groups) ||
        (magic != 0x574c4436) != (groups != 0)) return 0;''')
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
    source = replace_once(source, '            if ((reference & 65535u) >= s.vertices || (reference >> 16) >= positions) return 0;',
                          '''            unsigned position = reference >> 16;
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
    if (group_offset && word(s->data) == 0x574c4438) {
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
    body = replace_once(source[first:], '    x0 = floor16(x0); x1 = ceil16(x1);', '''    /* This is the same inclusive center test used by raster_triangle. */
    if (floor16(x0 + 7) >= floor16(x1 + 8) || floor16(y0 + 7) >= floor16(y1 + 8))
        return 1;
    x0 = floor16(x0); x1 = ceil16(x1);''')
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


def integrate(baseline: Path, destination: Path, features):
    """Create replacement translation units from pinned baseline source files."""
    features = set(features)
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
        ('compact-view-code', 'view.c', compact_view_code, None),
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
