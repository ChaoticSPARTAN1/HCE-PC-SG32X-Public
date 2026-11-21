"""Visibility keeps shared-owner surfaces and unlisted geometry visible."""
import struct
import unittest

from installer import cache, inputs, layouts, visibility
from test_world import geometry_fixture


def visibility_fixture(schemas):
    source = geometry_fixture(5, schemas)
    data = bytearray(source.data)
    base, root, file_offset = 0x50000000, 0x50000020, 2048

    def put(address, fmt, *values):
        struct.pack_into(fmt, data, file_offset + address - base, *values)

    bsp = schemas.layout("ScenarioStructureBSP")
    cluster = schemas.layout("ScenarioStructureBSPCluster")
    sub = schemas.layout("ScenarioStructureBSPSubcluster")
    put(root + bsp.field("surfaces").offset, "<iI", 3, base + 1024)
    put(root + bsp.field("clusters").offset, "<iI", 3, base + 1400)
    put(root + bsp.field("cluster data").offset, "<5I", 12, 0, 0, base + 2700, 0)
    put(base + 2700, "<3I", 1, 2, 4)
    put(base + 1400 + cluster.field("surface indices").offset, "<iI", 1, base + 2400)
    put(base + 2400, "<i", 0)
    put(base + 1400 + cluster.bytes + cluster.field("subclusters").offset,
        "<iI", 1, base + 2500)
    for field in ("world bounds x", "world bounds y", "world bounds z"):
        put(base + 2500 + sub.field(field).offset, "<2f", 0., 1.)
    put(base + 2500 + sub.field("surface indices").offset, "<iI", 2, base + 2440)
    put(base + 2440, "<2i", 0, 1)
    return cache.CacheDocument(source.observation, bytes(data), source.tag_base,
                               source.scenario_datum, source.tags)


class VisibilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schemas = layouts.LayoutCatalog()

    def test_any_visible_owner_includes_shared_surface_once(self):
        result = visibility.decode_visibility(visibility_fixture(self.schemas), self.schemas)[0]
        self.assertEqual(result.surface_owners, (3, 2, 0))
        self.assertEqual(result.visible_surfaces(0), (0, 2))
        self.assertEqual(result.visible_surfaces(1), (0, 1, 2))
        self.assertEqual(result.visible_surfaces(2), (2,))
        self.assertEqual(result.summary()["unlisted_surfaces_preserved"], 1)

    def test_invalid_surface_index_and_short_pvs_are_rejected(self):
        source = visibility_fixture(self.schemas)
        for offset, fmt, value in ((2048 + 2440, "<i", 3),
                                   (2048 + 32 + self.schemas.layout("ScenarioStructureBSP").field("cluster data").offset,
                                    "<I", 8)):
            data = bytearray(source.data)
            struct.pack_into(fmt, data, offset, value)
            changed = cache.CacheDocument(source.observation, bytes(data), source.tag_base,
                                          source.scenario_datum, source.tags)
            with self.assertRaises(inputs.InputError):
                visibility.decode_visibility(changed, self.schemas)

    def test_absent_pvs_does_not_invent_a_visibility_table(self):
        source = visibility_fixture(self.schemas)
        data = bytearray(source.data)
        offset = 2048 + 32 + self.schemas.layout("ScenarioStructureBSP").field("cluster data").offset
        struct.pack_into("<5I", data, offset, 0, 0, 0, 0, 0)
        changed = cache.CacheDocument(source.observation, bytes(data), source.tag_base,
                                      source.scenario_datum, source.tags)
        result = visibility.decode_visibility(changed, self.schemas)[0]
        self.assertIsNone(result.pvs_rows)
        with self.assertRaises(inputs.InputError):
            result.visible_surfaces(0)

    def test_invalid_eye_and_cancellation(self):
        result = visibility.decode_visibility(visibility_fixture(self.schemas), self.schemas)[0]
        for eye in (-1, 3, True):
            with self.assertRaises(inputs.InputError):
                result.visible_surfaces(eye)
        with self.assertRaises(inputs.InputCancelled):
            visibility.decode_visibility(visibility_fixture(self.schemas), self.schemas, lambda: True)


if __name__ == "__main__":
    unittest.main()
