"""Shader metadata keeps nested bindings and rejects invalid dependency graphs."""
import struct
import unittest

from installer import cache, inputs, layouts, materials
from test_world import geometry_fixture


def shader_fixture(schemas, group='senv'):
    original = geometry_fixture(7, schemas)
    data = bytearray(original.data)
    layout = schemas.for_group(group)
    shader_address = original.tag_base + 2048
    for field in layout.fields:
        if field.type == 'TagDependency':
            struct.pack_into('<I', data, 12288 + 2048 + field.offset + 12, 0xffffffff)
    if group == 'senv':
        struct.pack_into('<I', data, 12288 + 2048 + layout.field('base map').offset + 12, 3)
        struct.pack_into('<3f', data, 12288 + 2048 + layout.field('material color').offset, .25, .5, 1.)
    tags = original.tags + (cache.TagEntry(2, group, 2, 'fixture/shader', shader_address, 0),
                             cache.TagEntry(3, 'bitm', 3, 'fixture/bitmap', original.tag_base + 3000, 0))
    return cache.CacheDocument(original.observation, bytes(data), original.tag_base,
                               original.scenario_datum, tags)


class MaterialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schemas = layouts.LayoutCatalog()

    def test_source_color_and_bitmap_identity_are_retained(self):
        source = shader_fixture(self.schemas)
        shader = materials.read_shader(source, 2, self.schemas)
        self.assertEqual(shader.bitmap_datums, (3,))
        fields = {f['name']: f for f in shader.fields}
        self.assertEqual(fields['base map']['dependency']['path'], 'fixture/bitmap')
        self.assertEqual(fields['material color']['values'], (.25, .5, 1.))
        self.assertEqual(fields['base map']['source_bytes_hex'][-8:], '03000000')

    def test_invalid_dependency_and_nonfinite_parameter_are_rejected(self):
        original = shader_fixture(self.schemas)
        layout = self.schemas.for_group('senv')
        for field, delta, fmt, value in (('base map', 12, '<I', 4),
                                         ('material color', 0, '<f', float('nan'))):
            data = bytearray(original.data)
            struct.pack_into(fmt, data, 12288 + 2048 + layout.field(field).offset + delta, value)
            changed = cache.CacheDocument(original.observation, bytes(data), original.tag_base,
                                          original.scenario_datum, original.tags)
            with self.assertRaises(inputs.InputError):
                materials.read_shader(changed, 2, self.schemas)

    def test_cancel_and_wrong_class_are_explicit(self):
        source = shader_fixture(self.schemas)
        with self.assertRaises(inputs.InputCancelled):
            materials.read_shader(source, 2, self.schemas, lambda: True)
        with self.assertRaises(inputs.InputError):
            materials.read_shader(source, 3, self.schemas)


if __name__ == '__main__':
    unittest.main()
