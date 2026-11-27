"""Bake the selected original sky model into a bounded static cube atlas."""

from collections import Counter
from dataclasses import dataclass
import hashlib
import math
import struct

from . import bitmaps, inputs, materials, models, tagrecords, texturebake, world
from .gameplay import _fields, _one, _references, _source


SIZE = 96
PALETTE_LIMIT = 246
# Axes in atlas order, expressed as signed one-based source XYZ indices.
CUBE = ((2, -3, 1), (-2, -3, -1), (-1, -3, 2), (1, -3, -2),
        (2, 1, 3), (2, -1, -3))


@dataclass(frozen=True)
class Stage:
    width: int
    height: int
    rgba: bytes
    transform: tuple
    color: int
    alpha: int
    clamp_u: bool
    clamp_v: bool
    replicate_alpha: bool

    def sample(self, u, v):
        us, vs, uo, vo = self.transform
        tx = math.floor((u * us + uo) * self.width)
        ty = math.floor((v * vs + vo) * self.height)
        tx = max(0, min(self.width - 1, tx)) if self.clamp_u else tx % self.width
        ty = max(0, min(self.height - 1, ty)) if self.clamp_v else ty % self.height
        start = 4 * (ty * self.width + tx)
        rgba = self.rgba[start:start + 4]
        return (rgba[3],) * 4 if self.replicate_alpha else rgba


@dataclass(frozen=True)
class Material:
    stages: tuple
    blend: int


def _sky_tags(document, schemas):
    scenario = document.tags[document.scenario_datum & 0xFFFF]
    field = schemas.layout('Scenario').field('skies')
    layout = schemas.layout(field.definition['struct'])
    count, pointer = world._reflexive(document.read_tag, scenario.address + field.offset, layout.bytes, 256)
    offset = layout.field('sky').offset + 12
    for i in range(count):
        row = document.read_tag(pointer + i * layout.bytes, layout.bytes)
        yield world._dependency(document, struct.unpack_from('<I', row, offset)[0], 'sky ')


def _static_shader(document, datum, schemas, external, planes, cancelled, *, blends=(0, 3)):
    shader = materials.read_shader(document, datum, schemas, cancelled)
    fields = _fields(shader.fields)
    receipt = {'shader': _source(shader), 'group': shader.group, 'stages': []}
    maps = fields.get('maps 4 stage', fields.get('maps', ()))
    generic = shader.group == 'sotr' and len(maps) == 1
    chicago = shader.group in ('schi', 'scex') and 0 < len(maps) <= 4
    if (not (generic or chicago) or _one(fields, 'first map type') != 0 or
            _one(fields, 'framebuffer fade mode') or fields['extra layers']):
        return (), {**receipt, 'unsupported': 'Shader needs an additional sky material path'}
    blend = _one(fields, 'framebuffer blend function')
    if blend not in blends:
        return (), {**receipt, 'unsupported': f'Sky framebuffer blend mode {blend}'}
    stages = []
    for row in maps:
        stage = _fields(row)
        refs = tuple(_references(row, 'bitm'))
        if len(refs) != 1:
            return (), {**receipt, 'unsupported': 'Sky material stage does not bind one bitmap'}
        ref = refs[0]
        key = ref['datum']
        if key not in planes:
            source = bitmaps.records(document, key, schemas, cancelled)
            if not source:
                return (), {**receipt, 'unsupported': 'Sky material bitmap has no source image'}
            try:
                planes[key] = bitmaps.decode_plane(document, source[0], external=external, cancelled=cancelled)
            except bitmaps.BitmapUnsupported as error:
                return (), {**receipt, 'unsupported': str(error)}
        image = planes[key]
        color = _one(stage, 'color function') if chicago else 0
        alpha = _one(stage, 'alpha function') if chicago else 0
        if color > 4 or alpha > 4:
            return (), {**receipt, 'unsupported': 'Sky material combiner exceeds the static subset'}
        angle = _one(stage, 'map rotation')
        if angle:
            return (), {**receipt, 'unsupported': 'Rotated sky texture stage requires a separate source check'}
        transform = tuple(_one(stage, key) for key in ('map u scale', 'map v scale', 'map u offset', 'map v offset'))
        flags = stage.get('flags', (0,))[0]
        shift = 2 if chicago else 1
        stages.append(Stage(image['width'], image['height'], image['rgba'],
                            transform, color, alpha,
                            bool(flags & (1 << shift)), bool(flags & (2 << shift)), bool(chicago and flags & 2)))
        receipt['stages'].append({'bitmap': ref, 'source_sha256': image['source_sha256'],
                                  'rgba_sha256': image['rgba_sha256'], 'uv': (*transform, angle),
                                  'color_function': color, 'alpha_function': alpha, 'flags': flags})
    return Material(tuple(stages), blend), {**receipt, 'framebuffer_blend': blend}


def _combine(current, following, function):
    if function == 0:
        return current
    if function == 1:
        return following
    if function == 4:
        return min(255, current + following)
    return min(255, (current * following * (2 if function == 3 else 1) + 127) // 255)


def _sample(stages, u, v):
    result = stages[0].sample(u, v)
    for stage, following in zip(stages, stages[1:]):
        color = following.sample(u, v)
        result = tuple(_combine(result[i], color[i], stage.alpha if i == 3 else stage.color) for i in range(4))
    return result


def _axis(point, axis):
    return point[axis - 1] if axis > 0 else -point[-axis - 1]


def _clip(vertices, plane):
    output = []
    before = vertices[-1]
    distance = plane(before)
    for after in vertices:
        following = plane(after)
        if (distance < 0) != (following < 0):
            amount = distance / (distance - following)
            output.append(tuple(a + (b - a) * amount for a, b in zip(before, after)))
        if following >= 0:
            output.append(after)
        before, distance = after, following
    return output


def _draw_triangle(layer, vertices, material, width=SIZE, height=SIZE):
    a, b, c = tuple(((x / z + 1) * width / 2, (y / z + 1) * height / 2, 1 / z, u / z, v / z)
                    for x, y, z, u, v in vertices)
    bx, by, cx, cy = b[0] - a[0], b[1] - a[1], c[0] - a[0], c[1] - a[1]
    area = bx * cy - by * cx
    if abs(area) < 1e-9:
        return
    x0 = max(0, math.floor(min(a[0], b[0], c[0])))
    x1 = min(width, math.ceil(max(a[0], b[0], c[0])))
    y0 = max(0, math.floor(min(a[1], b[1], c[1])))
    y1 = min(height, math.ceil(max(a[1], b[1], c[1])))
    for y in range(y0, y1):
        dy = y + 0.5 - a[1]
        for x in range(x0, x1):
            dx = x + 0.5 - a[0]
            wb, wc = (dx * cy - dy * cx) / area, (dy * bx - dx * by) / area
            wa = 1 - wb - wc
            if min(wa, wb, wc) < -1e-9:
                continue
            z = a[2] * wa + b[2] * wb + c[2] * wc
            index = y * width + x
            if layer[index] and z <= layer[index][0]:
                continue
            u = (a[3] * wa + b[3] * wb + c[3] * wc) / z
            v = (a[4] * wa + b[4] * wb + c[4] * wc) / z
            rgba = _sample(material.stages, u, v)
            if rgba[3] or (material.blend == 3 and any(rgba[:3])):
                layer[index] = (z, rgba)


def _render_cube(parts, shaders, uv_scale, cancelled):
    pixels, contributed = [], Counter()
    planes = (lambda v: v[2] - 1e-4, lambda v: v[2] - v[0], lambda v: v[2] + v[0],
              lambda v: v[2] - v[1], lambda v: v[2] + v[1])
    for axes in CUBE:
        layers = {}
        for part in parts:
            inputs._check_cancel(cancelled)
            if part.shader < 0 or not shaders[part.shader]:
                continue
            layer = layers.setdefault(part.shader, [None] * (SIZE * SIZE))
            vertices = [(*(_axis(pos, axis) for axis in axes), uv[0] * uv_scale[0], uv[1] * uv_scale[1])
                        for pos, uv in zip(part.positions, part.texture_uv, strict=True)]
            for triangle in part.triangles():
                if len(set(triangle)) < 3:
                    continue
                polygon = [vertices[index] for index in triangle]
                for plane in planes:
                    polygon = _clip(polygon, plane)
                    if len(polygon) < 3:
                        break
                for i in range(1, len(polygon) - 1):
                    _draw_triangle(layer, (polygon[0], polygon[i], polygon[i + 1]), shaders[part.shader])
        for index in range(SIZE * SIZE):
            # Sky parts are ordered layers in the model, with the skydome
            # preceding the planets and ring despite their larger radii.
            samples = [(shader, layer[index][1]) for shader, layer in layers.items() if layer[index]]
            if not samples:
                pixels.append(None)
                continue
            color = (0, 0, 0)
            for shader, rgba in samples:
                alpha = rgba[3]
                if shaders[shader].blend == 3:
                    color = tuple(min(255, rgba[i] + color[i]) for i in range(3))
                else:
                    color = tuple((rgba[i] * alpha + color[i] * (255 - alpha) + 127) // 255 for i in range(3))
                contributed[shader] += 1
            pixels.append(texturebake._word(*color))
    return pixels, contributed


def bake_sky(document, schemas, external, palette, cancelled):
    tags = tuple(_sky_tags(document, schemas))
    if not tags:
        return None, {'included': False, 'reason': 'No source sky tags'}
    primary = next((tag for tag in tags if tag is not None), None)
    if primary is None:
        return None, {'included': False, 'reason': 'No source sky tags',
                      'skies': [None for _ in tags]}
    tag = tagrecords.read_tag(document, primary.datum, schemas, cancelled)
    source = _fields(tag.fields)['model']
    receipt = {'sky': _source(tag), 'model_binding': source}
    if len(tags) > 1:
        receipt['skies'] = [t.path if t else None for t in tags]
        receipt['selected_sky_index'] = tags.index(primary)
    if source['group'] is None:
        return None, {**receipt, 'included': False, 'reason': 'Source sky has no visual model'}
    model = models.decode_model(document, source['datum'], schemas, cancelled)
    fields = _fields(model.metadata.fields)
    selected = {_one(_fields(_fields(row)['permutations'][0]), 'super high') for row in fields['regions']
                if _fields(row)['permutations']}
    parts = tuple(part for part in model.parts if part.geometry in selected)
    bitmap_planes = {}
    shader_results = [_static_shader(document, _fields(row)['shader']['datum'], schemas, external, bitmap_planes,
                                     cancelled) for row in fields['shaders']]
    if not shader_results:
        return None, {**receipt, 'included': False, 'reason': 'Source sky has no shader bindings'}
    shaders, bindings = zip(*shader_results)
    uv_scale = _one(fields, 'base map u scale'), _one(fields, 'base map v scale')
    pixels, contributions = _render_cube(parts, shaders, uv_scale, cancelled)
    histogram = Counter(value for value in pixels if value is not None)
    receipt.update(model=_source(model.metadata), parts=[part.summary() for part in parts], shaders=bindings,
                   sampled_by_shader=dict(contributions), unsampled_directions=pixels.count(None))
    if not histogram:
        return None, {**receipt, 'included': False, 'reason': 'No supported source sky texels'}
    missing = {word: count for word, count in histogram.items() if word not in palette}
    available = min(24, PALETTE_LIMIT - len(palette))
    extra = tuple(word for word in texturebake._palette(missing, (), available + 1)[1:] if word not in palette)
    colors = [texturebake._channels(word) for word in (*palette, *extra)]
    remap = {}
    for word in histogram:
        r, g, b = texturebake._channels(word)
        remap[word] = min(range(1, len(colors)), key=lambda i: (colors[i][0] - r) ** 2 +
                          (colors[i][1] - g) ** 2 + (colors[i][2] - b) ** 2)
    atlas = bytes(255 if word is None else remap[word] for word in pixels)
    total = 20 + 2 * len(extra) + len(atlas)
    packet = (struct.pack('>4s4I', b'SKY1', total, SIZE, len(palette), len(extra)) +
              struct.pack(f'>{len(extra)}H', *extra) + atlas)
    return packet, {**receipt, 'included': True, 'sha256': hashlib.sha256(packet).hexdigest(),
                    'atlas_size': SIZE, 'extra_palette': extra,
                    'scope': 'Static source model with supported texture stages, blending in model part order. Animation, fog, '
                             'flares, time-varying stages and unsupported shader paths are outside this bake.'}
