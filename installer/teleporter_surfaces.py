"""Bind authored teleporter geometry and shaders before target rendering."""

from . import inputs, materials, models, tagrecords
from .gameplay import _fields, _one, _source

SCENERY = frozenset((r'scenery\teleporter_shield\teleporter',
                     r'scenery\teleporter_base\teleporter_base'))
TRANSPARENT = frozenset((r'scenery\teleporter_shield\shaders\teleporter_shield',
                         r'scenery\teleporter_base\shaders\teleporter_cone',
                         r'levels\test\gephyrophobia\shaders\geph_teleporter_lights'))


def _scenery_model(document, ref, schemas, cancelled):
    scenery = tagrecords.read_tag(document, ref['datum'], schemas, cancelled)
    object_fields = _fields(scenery.fields)
    model = models.decode_model(document, object_fields['model']['datum'], schemas, cancelled)
    fields = _fields(model.metadata.fields)
    shaders = tuple(_fields(row)['shader'] for row in fields['shaders'])
    regions = tuple(tuple((_one(values, 'permutation number'), _one(values, 'super high'))
                          for values in map(_fields, _fields(row)['permutations']))
                    for row in fields['regions'])
    # The teleporter models in the supported caches have one default permutation.
    if any(len(region) != 1 or region[0][0] != 0 for region in regions):
        raise models.ModelUnsupported('Teleporter scenery requires a source permutation adapter')
    selected = {region[0][1] for region in regions}
    uv_scale = _one(fields, 'base map u scale'), _one(fields, 'base map v scale')
    parts = []
    for part in model.parts:
        if part.geometry not in selected:
            continue
        if part.shader < 0 or shaders[part.shader]['group'] is None:
            raise inputs.InputError('Teleporter scenery has an unbound source material')
        parts.append({'source': part.summary(), 'positions': part.positions,
                      'texture_uv': tuple((u * uv_scale[0], v * uv_scale[1])
                                          for u, v in part.texture_uv),
                      'triangles': tuple(t for t in part.triangles() if len(set(t)) == 3)})
    return {'scenery': _source(scenery), 'model': _source(model.metadata), 'shaders': shaders,
            'origin_offset': object_fields['origin offset'], 'nodes': fields['nodes'],
            'parts': parts}


def read_surfaces(document, geometry, schemas, cancelled=lambda: False):
    """Retain BSP face IDs, source scenery instances and complete shader records."""
    embedded = [{'shader_datum': row.shader_datum,
                 'faces': tuple(range(row.first_surface, row.first_surface + row.surface_count))}
                for row in geometry.materials if row.shader_path in TRANSPARENT]
    # Most maps have many unrelated scenery placements. Decode the scenario once,
    # then expand only the models used by its teleporter instances.
    scenario = tagrecords.read_tag(document, document.scenario_datum, schemas, cancelled)
    fields = _fields(scenario.fields)
    palette = tuple(_fields(row)['name'] for row in fields['scenery palette'])
    instances, meshes = [], {}
    for index, row in enumerate(fields['scenery']):
        inputs._check_cancel(cancelled)
        values = _fields(row)
        slot = _one(values, 'type')
        if slot == -1:
            continue
        if not 0 <= slot < len(palette):
            raise inputs.InputError('Scenery placement references an invalid source palette entry')
        ref = palette[slot]
        if ref['path'] not in SCENERY:
            continue
        if _one(values, 'desired permutation'):
            raise models.ModelUnsupported('Teleporter scenery requires a source permutation adapter')
        if ref['datum'] not in meshes:
            meshes[ref['datum']] = _scenery_model(document, ref, schemas, cancelled)
        instances.append({'source_index': index, 'scenery_datum': ref['datum'],
                          'position': values['position'], 'rotation': values['rotation'],
                          'not_placed': _one(values, 'not placed'),
                          'bsp_indices': _one(values, 'bsp indices')})
    shader_datums = {row['shader_datum'] for row in embedded}
    shader_datums.update(ref['datum'] for mesh in meshes.values() for ref in mesh['shaders']
                         if ref['path'] in TRANSPARENT)
    shaders = [materials.read_shader(document, datum, schemas, cancelled) for datum in sorted(shader_datums)]
    return {'embedded': embedded, 'instances': instances,
            'models': tuple(meshes.values()), 'transparent_shaders': shaders}
