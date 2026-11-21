"""Scenario records retain source filters, coordinates and dependency identity."""
import struct
import unittest

from installer import cache, inputs, layouts, placements
from test_world import geometry_fixture


def placements_fixture(schemas):
    original = geometry_fixture(7, schemas)
    data = bytearray(original.data)
    scenario = schemas.layout("Scenario")
    location = schemas.layout("ScenarioPlayerStartingLocation")
    base = original.tag_base
    struct.pack_into("<iI", data, 12288 + 128 + scenario.field("player starting locations").offset,
                     1, base + 2000)
    struct.pack_into("<4fhh4H", data, 12288 + 2000, 1., 2., 3., 0.5, -1, 0, 2, 12, 0, 0)
    assert location.bytes == 52
    return cache.CacheDocument(original.observation, bytes(data), base,
                               original.scenario_datum, original.tags)


class PlacementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schemas = layouts.LayoutCatalog()

    def test_original_position_facing_and_game_filters_are_retained(self):
        result = placements.decode_placements(placements_fixture(self.schemas), self.schemas)
        self.assertEqual(result.players[0], {"position": (1., 2., 3.), "facing": 0.5,
                                           "team": -1, "bsp": 0, "game_types": (2, 12, 0, 0)})
        self.assertEqual(result.vehicles, ())
        self.assertEqual(result.summary()["players"], 1)

    def test_invalid_bsp_filter_and_coordinate_are_rejected(self):
        source = placements_fixture(self.schemas)
        for offset, fmt, value in ((18, "<h", 1), (20, "<H", 16), (0, "<f", float("inf"))):
            data = bytearray(source.data)
            struct.pack_into(fmt, data, 12288 + 2000 + offset, value)
            changed = cache.CacheDocument(source.observation, bytes(data), source.tag_base,
                                          source.scenario_datum, source.tags)
            with self.assertRaises(inputs.InputError):
                placements.decode_placements(changed, self.schemas)

    def test_cancelled_records_are_not_returned(self):
        with self.assertRaises(inputs.InputCancelled):
            placements.decode_placements(placements_fixture(self.schemas), self.schemas, lambda: True)


if __name__ == "__main__":
    unittest.main()
