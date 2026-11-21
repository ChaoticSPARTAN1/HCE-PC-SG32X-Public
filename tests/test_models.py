"""Both compiled model formats retain all source streams, weights and strip order."""
from dataclasses import replace
import struct
import unittest

from installer import cache, inputs, layouts, models, source_math
from test_world import geometry_fixture


def model_fixture(version, schemas):
    source = geometry_fixture(version, schemas)
    data = bytearray(source.data)
    base = source.tag_base
    group = 'mode' if version == 5 else 'mod2'
    root = base + 2048
    layout = schemas.for_group(group)

    def put(address, fmt, *values):
        struct.pack_into(fmt, data, 12288 + address - base, *values)

    for field, offset in (('nodes', 2300), ('geometries', 2500), ('shaders', 2800)):
        put(root + layout.field(field).offset, '<iI', 1, base + offset)
    node = schemas.layout('ModelNode')
    put(base + 2300 + node.field('next sibling node index').offset, '<3h', -1, -1, -1)
    geometry = schemas.layout('ModelGeometry' if version == 5 else 'GBXModelGeometry')
    put(base + 2500 + geometry.field('parts').offset, '<iI', 1, base + 2560)
    part = schemas.layout('ModelGeometryPart' if version == 5 else 'GBXModelGeometryPart')
    put(base + 2560 + part.field('shader index').offset, '<h', 0)
    put(base + 2560 + part.field('triangle buffer type').offset, '<H', 1)
    put(base + 2560 + part.field('triangle count').offset, '<I', 1)
    put(base + 2560 + part.field('vertex type').offset, '<H', 5 if version == 5 else 4)
    put(base + 2560 + part.field('vertex count').offset, '<I', 3)
    if version == 5:
        put(base + 2560 + part.field('vertex offset').offset, '<I', base + 3000)
        put(base + 3004, '<I', base + 3100)
        put(base + 2560 + part.field('triangle offset').offset, '<I', base + 3300)
        put(base + 3300, '<3H', 0, 1, 2)
        for i, (x, y) in enumerate(((0., 0.), (1., 0.), (0., 1.))):
            put(base + 3100 + i * 32, '<3fIII2h2bH', x, y, 0., 1023, 1023 << 11,
                511 << 22, int(x * 32767), int(y * 32767), 0, -3, 32767)
    else:
        data.extend(bytes(3 * 68 + 6))
        struct.pack_into('<4I', data, 12288 + 20, 16384, 1, 3 * 68, 3 * 68 + 6)
        for i, (x, y) in enumerate(((0., 0.), (1., 0.), (0., 1.))):
            struct.pack_into('<14f2h2f', data, 16384 + i * 68,
                             x, y, 0., 1., 0., 0., 0., 1., 0., 0., 0., 1., x, y, 0, -1, 1., 0.)
        struct.pack_into('<3H', data, 16384 + 3 * 68, 0, 1, 2)
    tags = source.tags + (cache.TagEntry(2, group, 2, 'fixture/model', root, 0),)
    return cache.CacheDocument(source.observation, bytes(data), base, source.scenario_datum, tags)


class ModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schemas = layouts.LayoutCatalog()

    def test_packed_component_boundaries_preserve_offset_encoding(self):
        for bits in (10, 11, 16):
            sign = 1 << (bits - 1)
            self.assertEqual(source_math.component(0, bits), 0.)
            self.assertEqual(source_math.component(sign - 1, bits), 1.)
            self.assertEqual(source_math.component(sign, bits), -1.)
            self.assertEqual(source_math.component(2 * sign - 1, bits), 0.)
        self.assertEqual(source_math.vector(1023 | (1023 << 11)), (1., 1., 0.))

    def test_both_formats_preserve_geometry_channels_and_weights(self):
        for version in (5, 7):
            model = models.decode_model(model_fixture(version, self.schemas), 2, self.schemas)
            part = model.parts[0]
            self.assertEqual(part.positions, ((0., 0., 0.), (1., 0., 0.), (0., 1., 0.)))
            self.assertEqual(part.texture_uv, ((0., 0.), (1., 0.), (0., 1.)))
            self.assertEqual(part.normals, ((1., 0., 0.),) * 3)
            self.assertEqual(part.node_indices, ((0, None),) * 3)
            self.assertEqual(part.node_weights, ((1., 0.),) * 3)
            self.assertEqual(part.triangles(), ((0, 1, 2),))
            self.assertEqual(len(part.source_vertex_bytes), 3 * (32 if version == 5 else 68))

    def test_strip_winding_restart_and_degenerate_records_are_preserved(self):
        part = models.decode_model(model_fixture(5, self.schemas), 2, self.schemas).parts[0]
        part = replace(part, source_indices=(0, 1, 2, 3, 65535, 2, 1, 0, 0))
        self.assertEqual(part.triangles(), ((0, 1, 2), (2, 1, 3), (2, 1, 0), (0, 1, 0)))
        self.assertEqual(part.summary()['degenerate_triangles_preserved'], 1)

    def test_invalid_stream_index_node_and_hierarchy_are_rejected(self):
        original = model_fixture(5, self.schemas)
        for offset, fmt, value in ((3300, '<H', 3), (3100 + 28, '<b', 3),
                                   (2300 + 36, '<h', 0), (3100, '<f', float('nan'))):
            data = bytearray(original.data)
            struct.pack_into(fmt, data, 12288 + offset, value)
            changed = cache.CacheDocument(original.observation, bytes(data), original.tag_base,
                                          original.scenario_datum, original.tags)
            with self.assertRaises(inputs.InputError):models.decode_model(changed, 2, self.schemas)
        original = model_fixture(7, self.schemas)
        data = bytearray(original.data)
        struct.pack_into('<I', data, 12288 + 20, len(data) - 1)
        changed = cache.CacheDocument(original.observation, bytes(data), original.tag_base,
                                      original.scenario_datum, original.tags)
        with self.assertRaises(inputs.InputError):models.decode_model(changed, 2, self.schemas)

    def test_cancelled_model_read(self):
        with self.assertRaises(inputs.InputCancelled):
            models.decode_model(model_fixture(7, self.schemas), 2, self.schemas, lambda: True)


if __name__ == '__main__':
    unittest.main()
