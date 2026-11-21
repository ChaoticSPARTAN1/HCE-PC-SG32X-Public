import unittest

from installer import additive_tiles, inputs


class AdditiveTilesTests(unittest.TestCase):
    def test_additive_colors_preserve_uncovered_background_and_clamp(self):
        palette = {0: 0x723f, 7: 0, 12: 31, 39: 31}
        result = additive_tiles.bake([(0, 31, 31, 0)], palette)
        self.assertEqual(result.colors, (0, 31))
        self.assertEqual(result.tiles, (b'\x01\x10',))
        self.assertEqual(result.lookup[:256], bytes(range(256)))
        self.assertEqual(result.lookup[256 + 7], 12)
        self.assertEqual(result.lookup[256 + 39], 39)
        self.assertEqual(result.lookup[256 + 253], 253)

    def test_all_black_is_one_identity_row_and_odd_tiles_are_rejected(self):
        result = additive_tiles.bake(iter(((0, 0),)), {1: 0x7fff}, limit=2)
        self.assertEqual(result.colors, (0,))
        self.assertEqual(result.lookup, bytes(range(256)))
        self.assertEqual(result.tiles, (b'\0',))
        with self.assertRaises(inputs.InputError):
            additive_tiles.bake([(0,)], {1: 0x7fff})
