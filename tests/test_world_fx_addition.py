"""Keep emitted RGB independent of alpha and bind exact indexed addition."""

import struct
import unittest

from PIL import Image

from installer import inputs, muzzle_fx, world_fx


def section(additive=True):
    colors = (0, 5, 7 << 5) + (0,) * 13
    end = 48 + 4 * 12
    rows = bytearray()
    frames = bytearray()
    for index in range(4):
        mode = world_fx.ADDITIVE if additive and index == 0 else 0
        rows.extend(struct.pack('>4BII', 1, 3, mode, 0, 65536, end + len(frames)))
        frames.extend(bytes((0x1f, 0x2f, 0x0f, 0)) * 64)
    packet = struct.pack('>4s3I16H', b'GFX1', end + len(frames), 4, 16, *colors) + rows + frames
    return world_fx.append_blend(packet)


def texture_palette(words):
    packet = bytearray(64)
    packet[:4] = b'TXP5'
    struct.pack_into('>I', packet, 20, len(words))
    struct.pack_into('>I', packet, 28, 64)
    return bytes(packet) + struct.pack(f'>{len(words)}H', *words)


class WorldFxAdditionTests(unittest.TestCase):
    def test_filter_keeps_alpha_zero_emission_and_distinct_alpha(self):
        image = Image.new('RGBA', (32, 16), (80, 120, 200, 0))
        image.putpixel((15, 8), (80, 120, 200, 255))
        result = world_fx.fit_image(image, 16, additive=True)
        self.assertEqual(result.size, (16, 16))
        self.assertEqual(result.getpixel((2, 7))[:3], (80, 120, 200))
        self.assertEqual(result.getpixel((2, 7))[3], 0)
        additive = world_fx.pixels(result, (0.0, 1.0, 1.0, 1.0), True)
        alpha = world_fx.pixels(result, (1.0, 1.0, 1.0, 1.0), False)
        self.assertEqual(additive[7 * 16 + 2][1], 15)
        self.assertEqual(alpha[7 * 16 + 2][1], 0)
        self.assertEqual(additive[0], (0, 0))

    def test_ordinary_alpha_keeps_prior_rgba_filtering(self):
        image = Image.new('RGBA', (32, 16), (255, 0, 0, 0))
        image.putpixel((15, 8), (0, 255, 0, 255))
        previous = image.copy()
        previous.thumbnail((16, 16), Image.Resampling.LANCZOS)
        expected = Image.new('RGBA', (16, 16))
        expected.paste(previous, ((16 - previous.width) // 2, (16 - previous.height) // 2))
        self.assertEqual(world_fx.fit_image(image, 16).tobytes(), expected.tobytes())

    def test_lookup_matches_scalar_clamped_addition_and_keeps_reserved_indices(self):
        words = (0, 5, 7 << 5, 5 | (7 << 5), 0x7fff, 5)
        packet = world_fx.bind_palette(section(), texture_palette(words), None)
        table = packet[-4096:]
        for source in range(16):
            light = struct.unpack_from('>H', packet, 16 + source * 2)[0]
            for index, background in enumerate(words):
                wanted = [min(31, ((light >> shift) & 31) + ((background >> shift) & 31))
                          for shift in (0, 5, 10)]
                errors = [sum((wanted[k] - ((candidate >> (k * 5)) & 31)) ** 2 for k in range(3))
                          for candidate in words]
                expected = index if not light or errors[index] == min(errors) else errors.index(min(errors))
                self.assertEqual(table[source * 256 + index], expected)
            self.assertEqual(table[source * 256 + len(words):(source + 1) * 256], bytes(range(len(words), 256)))
        signature = muzzle_fx.palette_hash(struct.unpack_from('>16H', packet, 16) + words)
        self.assertEqual(struct.unpack_from('>I', packet, len(packet) - world_fx.BLEND_BYTES + 4)[0], signature)

    def test_dynamic_pink_and_sky_are_in_palette_signature(self):
        words = (0, 5, 0x7fff)
        sky = struct.pack('>4s4IH', b'SKY1', 0, 0, 3, 1, 7 << 5)
        first = world_fx.bind_palette(section(), texture_palette(words), sky)
        pink = world_fx.bind_palette(section(), texture_palette(words), sky, pink=True)
        self.assertNotEqual(first[-world_fx.BLEND_BYTES:], pink[-world_fx.BLEND_BYTES:])

    def test_legacy_sections_remain_byte_exact_without_palette_dependency(self):
        packet = section(False)
        self.assertEqual(world_fx.bind_palette(packet, None, None), packet)

    def test_shield_noise_trailer_passes_through_and_rejects_malformed(self):
        tile = bytes(i & 15 for i in range(256))
        shn1 = struct.pack('>4sI4B', b'SHN1', 268, 16, 16, 15, 0) + tile
        packet = section(False) + shn1
        self.assertEqual(world_fx.bind_palette(packet, None, None), packet)
        words = (0, 5, 7 << 5, 0x7fff)
        bound = world_fx.bind_palette(section(True) + shn1, texture_palette(words), None)
        self.assertTrue(bound.endswith(shn1))
        for bad in (shn1, packet[:-1], packet + b'\0',
                    section(False) + struct.pack('>4sI4B', b'SHN1', 268, 16, 16, 15, 0) + bytes([16] + [0] * 255)):
            with self.assertRaises(inputs.InputError):
                world_fx.bind_palette(bad, None, None)

    def test_malformed_rows_trailers_and_palette_fail_closed(self):
        packet = section()
        bads = [b'', packet[:-1], packet + b'x', b'BAD1' + packet[4:], packet + packet,
                struct.pack('>4s3I16H', b'GFX5', 132, 3, 8, *([0] * 16)) + bytes(84)]
        for offset, value in ((8, 9), (12, 8), (48, 0), (50, 0x81), (51, 1), (56, 0)):
            bad = bytearray(packet)
            if offset in (8, 12, 56):
                struct.pack_into('>I', bad, offset, value)
            else:
                bad[offset] = value
            bads.append(bytes(bad))
        bad = bytearray(packet)
        bad[-world_fx.BLEND_BYTES] = 0
        bads.append(bytes(bad))
        for bad in bads:
            with self.subTest(bytes=len(bad)), self.assertRaises(inputs.InputError):
                world_fx.bind_palette(bad, texture_palette((0, 5)), None)
        with self.assertRaises(inputs.InputError):
            world_fx.bind_palette(packet, texture_palette((0, 0x8000)), None)


if __name__ == '__main__':
    unittest.main()
