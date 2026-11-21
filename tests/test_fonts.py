"""Original alpha and signed font bearings are preserved within bounded source data."""
import struct
import unittest

from installer import cache, fonts, inputs, layouts
from test_world import geometry_fixture


def font_fixture(schemas):
    source = geometry_fixture(7, schemas)
    data = bytearray(source.data)
    base, offset = source.tag_base, 12288 + 2048
    layout = schemas.layout('Font')
    struct.pack_into('<4hH', data, offset + 4, 9, 3, 1, 2, 0)
    struct.pack_into('<iI', data, offset + layout.field('characters').offset, 1, base + 2300)
    struct.pack_into('<5I', data, offset + layout.field('pixels').offset, 4, 0, 0, base + 2400, 0)
    struct.pack_into('<H5hH', data, 12288 + 2300, 65, 3, 2, 2, -1, 2, 65535)
    struct.pack_into('<i', data, 12288 + 2316, 0)
    data[12288 + 2400:12288 + 2404] = bytes((0, 64, 128, 255))
    tags = source.tags + (cache.TagEntry(2, 'font', 2, 'fixture/font', base + 2048, 0),)
    return cache.CacheDocument(source.observation, bytes(data), base, source.scenario_datum, tags)


class FontTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.schemas = layouts.LayoutCatalog()

    def test_original_metrics_bearings_and_alpha_are_unchanged(self):
        font = fonts.decode_font(font_fixture(self.schemas), 2, self.schemas)
        glyph = font.glyphs[0]
        self.assertEqual((font.ascending, font.descending, font.leading_height, font.leading_width), (9, 3, 1, 2))
        self.assertEqual((glyph.code_unit, glyph.advance, glyph.origin_x, glyph.origin_y), (65, 3, -1, 2))
        self.assertEqual(glyph.alpha, bytes((0, 64, 128, 255)))

    def test_invalid_pixel_extent_is_rejected(self):
        source = font_fixture(self.schemas)
        data = bytearray(source.data)
        struct.pack_into('<i', data, 12288 + 2316, 1)
        changed = cache.CacheDocument(source.observation, bytes(data), source.tag_base,
                                      source.scenario_datum, source.tags)
        with self.assertRaises(inputs.InputError):fonts.decode_font(changed, 2, self.schemas)

    def test_empty_space_retains_negative_bitmap_width_and_advance(self):
        source = font_fixture(self.schemas)
        data = bytearray(source.data)
        struct.pack_into('<H3h', data, 12288 + 2300, 32, 6, -2, 0)
        changed = cache.CacheDocument(source.observation, bytes(data), source.tag_base,
                                      source.scenario_datum, source.tags)
        glyph = fonts.decode_font(changed, 2, self.schemas).glyphs[0]
        self.assertEqual((glyph.width, glyph.height, glyph.advance, glyph.alpha), (-2, 0, 6, b''))

    def test_cancelled_font_decode(self):
        with self.assertRaises(inputs.InputCancelled):
            fonts.decode_font(font_fixture(self.schemas), 2, self.schemas, lambda: True)


if __name__ == '__main__':unittest.main()
