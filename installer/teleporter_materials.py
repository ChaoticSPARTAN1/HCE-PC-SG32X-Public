"""Evaluate the authored PC teleporter texture stages before framebuffer blending."""

from dataclasses import dataclass

from . import bitmaps, inputs, texturebake
from .gameplay import _fields, _one, _source

GEPHYROPHOBIA_LIGHTS = r'levels\test\gephyrophobia\shaders\geph_teleporter_lights'


@dataclass(frozen=True)
class Stage:
    image: dict
    transform: tuple
    color: int
    alpha: int

    def sample(self, u, v):
        us, vs, uo, vo = self.transform
        return texturebake.sample_rgba(self.image, u * us + uo, v * vs + vo)


@dataclass(frozen=True)
class ChicagoMaterial:
    stages: tuple
    fade_mode: int

    def sample(self, u, v):
        """Sample at the base UV transforms, before animation or angular fade."""
        rgba = self.stages[0].sample(u, v)
        for stage, following in zip(self.stages, self.stages[1:]):
            texel = following.sample(u, v)
            rgba = tuple(_combine(value, next_value, stage.alpha if c == 3 else stage.color, rgba[3])
                         for c, (value, next_value) in enumerate(zip(rgba, texel)))
        return rgba


def _combine(current, following, op, alpha):
    if op == 0:
        return current
    if op == 1:
        return following
    if op in (2, 3):
        return min(255, (current * following * (op - 1) + 127) // 255)
    if op == 4:
        return min(255, current + following)
    if op == 10:
        return (current * (255 - alpha) + following * alpha + 127) // 255
    raise bitmaps.BitmapUnsupported('Unsupported teleporter texture combine operation')


def load_chicago(document, shader, schemas, external, decoded, cancelled=lambda: False,
                 *, two_stage=False):
    fields = _fields(shader.fields)
    if shader.group not in ('schi', 'scex'):
        raise bitmaps.BitmapUnsupported('Teleporter shader is not a Chicago material')
    if (_one(fields, 'first map type') or _one(fields, 'framebuffer blend function') != 3
            or fields['extra layers'] or _one(fields, 'numeric counter limit')):
        raise bitmaps.BitmapUnsupported('Teleporter shader requires an additional material path')
    map_field = 'maps'
    if shader.group == 'scex':
        map_field = 'maps 2 stage' if two_stage else 'maps 4 stage'
    rows = fields[map_field]
    if not 1 <= len(rows) <= (2 if two_stage else 4):
        raise inputs.InputError('Teleporter shader has an invalid texture stage count')
    fade_mode = _one(fields, 'framebuffer fade mode')
    stages, bindings = [], []
    for row in rows:
        inputs._check_cancel(cancelled)
        stage = _fields(row)
        ref = stage['map']
        if (_one(stage, 'flags') or _one(stage, 'map rotation') or ref['group'] != 'bitm'):
            raise bitmaps.BitmapUnsupported('Teleporter texture requires an additional sampler path')
        datum = ref['datum']
        if datum not in decoded:
            records = bitmaps.records(document, datum, schemas, cancelled)
            if not records:
                raise bitmaps.BitmapUnsupported('Teleporter texture has no source image')
            decoded[datum] = bitmaps.decode_plane(document, records[0], external=external, cancelled=cancelled)
        image = decoded[datum]
        color, alpha = _one(stage, 'color function'), _one(stage, 'alpha function')
        for op in (color, alpha):
            if op not in (0, 1, 2, 3, 4, 10):
                raise bitmaps.BitmapUnsupported('Unsupported teleporter texture combine operation')
        transform = tuple(_one(stage, 'map ' + name) for name in ('u scale', 'v scale', 'u offset', 'v offset'))
        stages.append(Stage(image, transform, color, alpha))
        bindings.append({'bitmap': ref, 'source_sha256': image['source_sha256'],
                         'rgba_sha256': image['rgba_sha256'], 'transform': transform,
                         'color_function': color, 'alpha_function': alpha})
    return ChicagoMaterial(tuple(stages), fade_mode), {
        'shader': _source(shader), 'map_field': map_field, 'framebuffer_blend': 3,
        'framebuffer_fade_mode': fade_mode, 'stages': bindings,
        'scope': 'Base UV transforms before animation and angular fade',
    }


def neutral_light_mips(document, shader, material, schemas, external, cancelled):
    """Prove that every mip of the known additive light contributes zero RGB."""
    if shader.path != GEPHYROPHOBIA_LIGHTS or len(material.stages) != 1 or material.fade_mode:
        return ()
    fields = _fields(shader.fields)
    if (shader.group != 'schi' or _one(fields, 'shader transparent chicago flags')
            or _one(fields, 'extra flags') or fields['lens flare']['group'] is not None):
        return ()
    datum = _fields(fields['maps'][0])['map']['datum']
    records = bitmaps.records(document, datum, schemas, cancelled)
    if len(records) != 1:
        return ()
    record, = records
    digests = []
    for level in range(record.mipmaps + 1):
        image = (material.stages[0].image if level == 0 else
                 bitmaps.decode_plane(document, record, level, external, cancelled))
        rgba = image['rgba']
        if any(any(rgba[c::4]) for c in range(3)):
            return ()
        digests.append(image['rgba_sha256'])
    return tuple(digests)


def prepare_chicago(document, surface_sources, schemas, external, cancelled):
    """Record source bitmap bindings and find proven neutral embedded faces."""
    decoded, bindings, neutral = {}, [], set()
    for shader in surface_sources['transparent_shaders']:
        if shader.group not in ('schi', 'scex'):
            continue
        try:
            material, binding = load_chicago(document, shader, schemas, external, decoded, cancelled)
            digests = neutral_light_mips(document, shader, material, schemas, external, cancelled)
        except bitmaps.BitmapUnsupported as error:
            bindings.append({'shader_datum': shader.datum, 'unsupported_reason': str(error)})
            continue
        if digests:
            binding['neutral_additive_mip_sha256'] = digests
            neutral.update(face for row in surface_sources['embedded'] if row['shader_datum'] == shader.datum
                           for face in row['faces'])
        bindings.append(binding)
    return bindings, frozenset(neutral)
