"""Known source-independent blocks verify channels, alpha and Morton layout."""
from dataclasses import replace
import hashlib
from pathlib import Path
import struct
import tempfile
import unittest

from installer import bitmaps, cache, inputs


def fixture(fmt, data, width=4, height=4, flags=0, version=7, mipmaps=0):
    file = inputs.InputFile("fixture.map", Path("fixture.map"), version, "fixture", 1)
    observation = inputs.InputObservation(file, {"version": version}, ())
    document = cache.CacheDocument(observation, bytes(2048) + data, 0, 0, ())
    record = bitmaps.BitmapRecord(0, 0, width, height, 1, 0, fmt, flags | (2 if fmt in bitmaps.DXT else 0),
                                   (0, 0), mipmaps, 2048, len(data))
    return document, record


class BitmapTests(unittest.TestCase):
    def test_dxt1_endpoint_selector_and_transparent_mode(self):
        colors = bitmaps.decode_plane(*fixture(14, struct.pack("<HHI", 0xf800, 0x07e0, 4)))['rgba']
        self.assertEqual(colors[:8], bytes((255, 0, 0, 255, 0, 255, 0, 255)))
        transparent = bitmaps.decode_plane(*fixture(14, struct.pack("<HHI", 0, 0xffff, 0xffffffff)))['rgba']
        self.assertEqual(transparent, bytes(64))

    def test_dxt3_and_dxt5_alpha(self):
        color = struct.pack("<HHI", 0xf800, 0, 0)
        dxt3 = bitmaps.decode_plane(*fixture(15, bytes.fromhex('f0ffffffffffffff') + color))['rgba']
        self.assertEqual(dxt3[:8], bytes((255, 0, 0, 0, 255, 0, 0, 255)))
        dxt5 = bitmaps.decode_plane(*fixture(16, bytes((64, 192)) + bytes(6) + color))['rgba']
        self.assertEqual(dxt5[:4], bytes((255, 0, 0, 64)))

    def test_raw_channel_order_and_monochrome_semantics(self):
        cases = ((11, b'\x03\x05\x07\x09', (7, 5, 3, 9)),
                 (10, b'\x03\x05\x07\x09', (7, 5, 3, 255)),
                 (0, b'\x80', (255, 255, 255, 128)),
                 (1, b'\x80', (128, 128, 128, 255)),
                 (2, b'\x80', (128, 128, 128, 128)),
                 (3, b'\x40\x80', (64, 64, 64, 128)),
                 (6, b'\xe0\x07', (0, 255, 0, 255)),
                 (8, b'\x00\xfc', (255, 0, 0, 255)),
                 (9, b'\x00\x8f', (255, 0, 0, 136)))
        for fmt, data, expected in cases:
            with self.subTest(fmt=fmt):
                self.assertEqual(bitmaps.decode_plane(*fixture(fmt, data, 1, 1))['rgba'], bytes(expected))

    def test_rectangular_morton_order_is_source_preserving(self):
        # 4x2 input consists of two consecutive 2x2 source blocks.
        doc, record = fixture(1, bytes(range(8)), 4, 2, flags=8)
        decoded = bitmaps.decode_plane(doc, record)
        self.assertEqual(tuple(decoded['rgba'][0::4]), (0, 1, 4, 5, 2, 3, 6, 7))
        self.assertEqual(decoded['source_sha256'], hashlib.sha256(bytes(range(8))).hexdigest())
        self.assertEqual(bitmaps._linear2d(bytes(range(8)), 2, 4, 1, lambda: False), bytes(range(8)))

    def test_source_mip_offset_and_invalid_bounds(self):
        doc, record = fixture(1, bytes(range(20)), 4, 4, mipmaps=1)
        decoded = bitmaps.decode_plane(doc, record, 1)
        self.assertEqual(tuple(decoded['rgba'][0::4]), (16, 17, 18, 19))
        with self.assertRaises(inputs.InputError):
            bitmaps.decode_plane(doc, replace(record, bytes=19), 1)
        with self.assertRaises(inputs.InputError):
            bitmaps.decode_plane(doc, record, 2)

    def test_unsupported_palette_volume_external_and_invalid_xbox_mip(self):
        doc, record = fixture(17, bytes(16))
        with self.assertRaises(bitmaps.BitmapUnsupported):
            bitmaps.decode_plane(doc, record)
        with self.assertRaises(bitmaps.BitmapUnsupported):
            bitmaps.decode_plane(doc, replace(record, type=1))
        with self.assertRaises(inputs.InputError):
            bitmaps.decode_plane(doc, replace(record, format=1, flags=256))
        doc, record = fixture(14, bytes(8), 2, 2, version=5)
        with self.assertRaises(bitmaps.BitmapUnsupported):
            bitmaps.decode_plane(doc, record)

    def test_resource_session_rehashes_and_closes_on_mutation(self):
        parent = Path(__file__).resolve().parents[1] / 'build/test-fixtures'
        parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=parent) as temporary:
            path = Path(temporary) / 'bitmaps.map'
            data = bytes(16) + bytes(range(16)) + bytes(32)
            path.write_bytes(data)
            source = inputs.InputFile('pc/bitmaps.map', path, 0, None, None, 1)
            observation = inputs.InputObservation(source, {'names_offset': 32}, inputs._state(path.stat()))
            session = bitmaps.ResourceSession(observation, hashlib.sha256(data).hexdigest())
            with self.assertRaises(inputs.InputError):
                with session:
                    self.assertEqual(session.read(16, 4), bytes(range(4)))
                    with self.assertRaises(inputs.InputError):session.read(30, 4)
                    path.write_bytes(data[:-1] + b'X')
            self.assertIsNone(session.stream)

    def test_explicit_p8_format_palette_retains_rgb_and_alpha(self):
        raw = b''.join(bytes((i, 255 - i, i, 32)) for i in range(256))
        palette = bitmaps.P8Palette(raw, hashlib.sha256(raw).hexdigest())
        doc, record = fixture(17, bytes((0, 128, 255, 42)), 2, 2)
        decoded = bitmaps.decode_plane(doc, record, palette=palette)
        self.assertEqual(decoded['rgba'][:8], bytes((255, 0, 32, 0, 127, 128, 32, 128)))
        self.assertEqual(decoded['format_palette_sha256'], palette.source_sha256)
        with self.assertRaises(inputs.InputError):bitmaps.P8Palette(raw, '0' * 64)


if __name__ == '__main__':
    unittest.main()
