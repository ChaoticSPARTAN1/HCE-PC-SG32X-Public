"""Keep exact initial source updates without changing long-lived FX samples."""

from types import SimpleNamespace
import unittest
from unittest.mock import patch

from installer import bitmaps, gameplay_fx


class FxSamplingTests(unittest.TestCase):
    def test_bad_decoder_stops_before_partial_asset_conversion(self):
        with patch.object(bitmaps, 'pillow_image', side_effect=bitmaps.BitmapUnsupported('decoder')):
            with self.assertRaisesRegex(bitmaps.BitmapUnsupported, 'decoder'):
                gameplay_fx.bake_fx([], {})

    def test_early_samples_preserve_sparse_consumers_and_are_not_decoded_twice(self):
        document = SimpleNamespace(observation=SimpleNamespace(file=SimpleNamespace(alias='fixture')))
        tag = SimpleNamespace(datum=1, fields={'bitmap group sequence': [
            {'sprites': [], 'first bitmap index': (0,), 'bitmap count': (60,)}]})
        for early_first in (False, True):
            with self.subTest(early_first=early_first):
                cook = gameplay_fx.SpriteCook(None, None, lambda: False)
                decoded = []

                def frame(document, record, uv):
                    decoded.append(record)
                    return {'rgba_offset': record * 4, 'rgba_bytes': 4}

                with patch.object(gameplay_fx, '_fields', side_effect=lambda value: value), \
                     patch.object(gameplay_fx, '_source', return_value={}), \
                     patch.object(gameplay_fx.tagrecords, 'read_tag', return_value=tag), \
                     patch.object(bitmaps, 'records', return_value=list(range(60))), \
                     patch.object(cook, 'frame', side_effect=frame):
                    index = cook.sequence(document, {'datum': 1}, 0, early_frames=3 if early_first else 0)
                    cook.sequence(document, {'datum': 1}, 0, early_frames=3)
                    cook.sequence(document, {'datum': 1}, 0, early_frames=3)
                result = cook.sequences[index]
                self.assertEqual([row['source_frame'] for row in result['frames']], [0, 20, 40, 59])
                self.assertEqual([row['source_frame'] for row in result['early_frames']], [1, 2])
                self.assertEqual(sorted(decoded), [0, 1, 2, 20, 40, 59])

    def test_pack_shield_noise_bounds_and_roundtrip(self):
        tile = bytes(i & 15 for i in range(256))
        chunk = gameplay_fx.pack_shield_noise(tile)
        self.assertEqual(len(chunk), gameplay_fx.SHIELD_NOISE_CHUNK_BYTES)
        self.assertEqual(chunk[:4], b'SHN1')
        self.assertEqual(chunk[12:], tile)
        with self.assertRaises(gameplay_fx.inputs.InputError):
            gameplay_fx.pack_shield_noise(tile[:-1])
        with self.assertRaises(gameplay_fx.inputs.InputError):
            gameplay_fx.pack_shield_noise(bytes([16] + [0] * 255))


if __name__ == '__main__':
    unittest.main()
