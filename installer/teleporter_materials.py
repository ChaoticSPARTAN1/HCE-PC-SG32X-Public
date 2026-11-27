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


def _xbox_dxt_subblock_zero_rgb(document, record, level, external):
    """Verify raw Xbox <4x4 DXT sub-block endpoints have zero RGB (color0 == 0 and color1 == 0)."""
    skip = sum(record.level_bytes(m) for m in range(level))
    size = record.level_bytes(level)
    if skip + size > record.bytes:
        return False
    offset = record.offset + skip
    if record.flags & 256:
        if external is None:
            return False
        raw = external.read(offset, size)
    else:
        if offset < 2048 or offset + size > len(document.data):
            return False
        raw = document.data[offset:offset + size]
    block_stride = 8 if record.format == 14 else 16
    color_off = 0 if record.format == 14 else 8
    if size < block_stride or size % block_stride:
        return False
    for pos in range(0, size, block_stride):
        if raw[pos + color_off:pos + color_off + 4] != b"\x00\x00\x00\x00":
            return False
    return True


def _all_zero_rgb_mips(document, datum, schemas, external, decoded, cancelled):
    """Return mip SHA-256 digests iff every mip of datum has zero RGB everywhere."""
    if datum == texturebake.MISSING:
        return ()
    records = bitmaps.records(document, datum, schemas, cancelled)
    if not records:
        return ()
    is_xbox = (document is not None and hasattr(document, 'observation') and
               document.observation.header.get('version') == 5)
    digests = []
    for record in records:
        decoded_for_record = 0
        for level in range(record.mipmaps + 1):
            if is_xbox and record.format in bitmaps.DXT:
                w, h, _ = record.level_shape(level)
                if min(w, h) < 4:
                    if not _xbox_dxt_subblock_zero_rgb(document, record, level, external):
                        return ()
                    continue
            key = (datum, record.index, level)
            if key not in decoded:
                decoded[key] = bitmaps.decode_plane(document, record, level, external, cancelled)
            rgba = decoded[key]['rgba']
            if any(any(rgba[c::4]) for c in range(3)):
                return ()
            digests.append(decoded[key]['rgba_sha256'])
            decoded_for_record += 1
        if decoded_for_record == 0:
            return ()
    return tuple(digests)


def find_neutral_world_faces(document, bsp, schemas, external, cancelled=lambda: False):
    """Find embedded BSP faces whose additive transparent shader contributes zero RGB."""
    from . import materials

    decoded, checked, records, neutral = {}, {}, [], set()
    for material in bsp.materials:
        inputs._check_cancel(cancelled)
        if material.shader_group not in ('schi', 'scex', 'sotr') or material.shader_datum == texturebake.MISSING:
            continue
        datum = material.shader_datum
        if datum not in checked:
            shader = materials.read_shader(document, datum, schemas, cancelled)
            fields = _fields(shader.fields)
            blend = _one(fields, 'framebuffer blend function')
            is_neutral = False
            record = None
            if blend == 3 and not fields.get('extra layers') and fields['lens flare']['group'] is None:
                maps = (fields.get('maps 4 stage') or
                        (fields.get('maps 2 stage') if shader.group == 'scex' else ()) or
                        fields.get('maps', ()))
                stages = fields.get('stages', ())
                if not stages:
                    if not maps:
                        is_neutral = True
                        record = {'shader': _source(shader), 'group': shader.group,
                                  'reason': 'Additive transparent shader has no bitmap stages'}
                    elif len(maps) == 1:
                        stage = _fields(maps[0])
                        ref = stage['map']
                        if ref['group'] != 'bitm' or ref['datum'] == texturebake.MISSING:
                            is_neutral = True
                            record = {'shader': _source(shader), 'group': shader.group,
                                      'reason': 'Additive transparent shader has no bound bitmap'}
                        else:
                            try:
                                digests = _all_zero_rgb_mips(document, ref['datum'], schemas, external, decoded, cancelled)
                            except bitmaps.BitmapUnsupported:
                                digests = ()
                            if digests:
                                is_neutral = True
                                record = {'shader': _source(shader), 'group': shader.group,
                                          'reason': 'Additive transparent shader bitmap has zero RGB across all mips',
                                          'bitmap': ref, 'neutral_additive_mip_sha256': digests}
            checked[datum] = is_neutral
            if record is not None:
                records.append(record)
        if checked[datum]:
            neutral.update(range(material.first_surface, material.first_surface + material.surface_count))
    return records, frozenset(neutral)
