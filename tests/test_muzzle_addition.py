"""Check additive light against independent RGB555 arithmetic and the native reader."""

import ctypes as C
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

from installer import gameplay_fx, inputs, muzzle_fx


def texture_palette(words):
    packet = bytearray(64)
    packet[:4] = b'TXP5'
    struct.pack_into('>I', packet, 20, len(words))
    struct.pack_into('>I', packet, 28, 64)
    return bytes(packet) + struct.pack(f'>{len(words)}H', *words)


def flash_packet():
    colors = (0, 4, 5 << 5) + (0,) * 13
    pixels = bytes((15, 31, 47))
    end = 44 + 12 + len(pixels)
    return (struct.pack('>4s2I16H', b'MFX2', end + muzzle_fx.BLEND_BYTES, 1, *colors) +
            struct.pack('>I4BI', 1 << 16, 0, 0, 3, 1, 56) + pixels +
            struct.pack('>4s2I', b'ADD1', 0, 0) + bytes(4096))


class NativeFx(C.Structure):
    _fields_ = [('data', C.c_void_p), ('blend', C.c_void_p), ('count', C.c_uint),
                ('remap', C.c_uint8 * 16), ('width', C.c_uint8), ('height', C.c_uint8), ('packed', C.c_uint8)]


class MuzzleAdditionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cc = shutil.which(os.environ.get('CC', 'gcc'))
        if not cc:
            raise unittest.SkipTest('Host C compiler is unavailable')
        cls.temp = tempfile.TemporaryDirectory()
        root = Path(__file__).resolve().parents[1]
        library = Path(cls.temp.name) / ('muzzle.dll' if os.name == 'nt' else 'muzzle.so')
        folders = ['game_session', 'gameplay', 'view', 'raster', 'viewer_camera', 'navigation_collision']
        sources = ['game_session/muzzle_fx.c', 'game_session/grenade_fx.c',
                   'game_session/world_weapon_fx.c', 'view/view.c']
        command = [cc, '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', '-shared']
        if os.name != 'nt':
            command.append('-fPIC')
        for folder in folders:
            command += ['-I', str(root / 'runtime' / folder)]
        subprocess.run([*command, *(str(root / 'runtime' / f) for f in sources), '-o', str(library)], check=True)
        cls.lib = C.CDLL(str(library))
        cls.lib.muzzle_fx_open.argtypes = [C.c_void_p, C.c_uint32, C.c_void_p, C.c_uint, C.POINTER(NativeFx)]
        cls.lib.muzzle_fx_open.restype = C.c_bool
        cls.lib.muzzle_fx_draw.argtypes = [C.POINTER(NativeFx), C.c_uint, C.c_uint, C.c_uint, C.c_uint,
                                         C.c_void_p, C.c_uint, C.c_uint, C.c_uint, C.c_void_p]
        cls.lib.muzzle_fx_draw.restype = C.c_bool

    @classmethod
    def tearDownClass(cls):
        # Windows keeps a loaded DLL locked until interpreter exit.
        if os.name == 'nt':
            import _ctypes
            _ctypes.FreeLibrary(cls.lib._handle)
        cls.temp.cleanup()

    def setUp(self):
        self.words = (0, 4, 5 << 5, 0, 4 | (5 << 5), 0x7fff)
        self.packet = muzzle_fx.bind_palette(flash_packet(), texture_palette(self.words), None)

    def open(self, packet=None, words=None):
        storage = C.create_string_buffer(self.packet if packet is None else packet)
        palette = (C.c_uint16 * len(self.words))(*(self.words if words is None else words))
        out = NativeFx()
        ok = self.lib.muzzle_fx_open(storage, len(storage) - 1, palette, len(palette), C.byref(out))
        return ok, out, storage

    def test_native_addition_preserves_black_and_background_energy(self):
        ok, fx, storage = self.open()
        self.assertTrue(ok)
        self.assertTrue(fx.blend)
        pixels = (C.c_uint8 * (30 * 21 + 8))(*([5] * (30 * 21 + 8)))
        pixels[0], pixels[1], pixels[2] = 3, 2, 1
        self.assertTrue(self.lib.muzzle_fx_draw(C.byref(fx), 1, 0, 0, 0, pixels, 30, 21, 30, None))
        self.assertEqual(list(pixels[:3]), [3, 4, 4])
        self.assertEqual(list(pixels[3:]), [5] * (len(pixels) - 3))
        self.assertFalse(self.lib.muzzle_fx_draw(C.byref(fx), 1, 0, 0, 3, pixels, 30, 21, 30, None))

    def test_saturation_and_identity_match_an_independent_reference(self):
        table = self.packet[-4096:]
        for light in range(16):
            word = struct.unpack_from('>H', self.packet, 12 + 2 * light)[0]
            for index, background in enumerate(self.words):
                if not word:
                    expected = index
                else:
                    target = [min(31, ((word >> shift) & 31) + ((background >> shift) & 31))
                              for shift in (0, 5, 10)]
                    errors = [sum((target[k] - ((candidate >> (5 * k)) & 31)) ** 2 for k in range(3))
                              for candidate in self.words]
                    expected = index if errors[index] == min(errors) else errors.index(min(errors))
                self.assertEqual(table[light * 256 + index], expected)
        self.assertEqual(table[256 + 5], 5)

    def test_native_rejects_another_palette_and_invalid_binding_without_writing_output(self):
        changed = list(self.words)
        changed[1] = 8
        self.assertFalse(self.open(words=changed)[0])
        bad = bytearray(self.packet)
        bad[-4096 + 1] = 250
        self.assertFalse(self.open(packet=bytes(bad))[0])
        self.assertFalse(self.open(packet=flash_packet())[0])
        self.assertFalse(self.open(packet=self.packet[:-1])[0])

    def test_binding_is_repeatable_and_keeps_reserved_indices(self):
        self.assertEqual(self.packet, muzzle_fx.bind_palette(self.packet, texture_palette(self.words), None))
        table = self.packet[-4096:]
        for offset in range(0, 4096, 256):
            self.assertEqual(table[offset + 253:offset + 256], bytes((253, 254, 255)))
        with self.assertRaises(inputs.InputError):
            muzzle_fx.bind_palette(flash_packet(), texture_palette((0, 0x8000)), None)

    def test_emitter_rgb_adds_instead_of_source_over_or_alpha_multiplication(self):
        frame = dict(source_frame=0, rgba_offset=0, rgba_bytes=4, width=1, height=1)
        particle = {'relative offset': (0, 0, 0), 'tint lower bound': (1, 1, 1, 1),
                    'tint upper bound': (1, 1, 1, 1)}
        settings = {'lifespan': (1, 1), 'animation rate': (30, 30)}
        layer = (None, 0, particle, None, None, [frame], settings)
        marker = {'position': (1, 0, 0), 'basis': ((1, 0, 0), (0, 1, 0), (0, 0, 1))}
        canvas = Image.new('RGB', (1, 1), (8, 4, 20))
        with patch.object(muzzle_fx, '_project_layer', return_value=Image.new('RGBA', (1, 1), (150, 80, 0, 4))):
            for _ in range(2):
                muzzle_fx._draw_layer(canvas, marker, layer, 0, bytes((150, 80, 0, 4)))
        self.assertEqual(canvas.getpixel((0, 0)), (255, 164, 20))

    def test_atlas_reduction_samples_texture_rgb_independently(self):
        document = SimpleNamespace(observation=SimpleNamespace(file=SimpleNamespace(alias='fixture')))
        record = SimpleNamespace(datum=1, index=0)
        cook = gameplay_fx.SpriteCook(None, None, lambda: False)
        cook.planes['fixture', 1, 0] = {'width': 2, 'height': 1,
            'rgba': bytes((255, 0, 0, 0, 0, 0, 255, 255)),
            'source_sha256': '0' * 64, 'rgba_sha256': '1' * 64}
        with patch.object(gameplay_fx, 'MAX_TEXTURE', 1):
            frame = cook.frame(document, record, None)
        self.assertEqual((frame['width'], frame['height']), (1, 1))
        self.assertEqual(list(cook.atlas), [128, 0, 128, 128])

    def packed_packet(self, *, shared=False):
        count = 2 if shared else 1
        start = 44 + count * 12
        pixels = bytes((0x01, 0x20))
        packet = (struct.pack('>4s2I16H', b'MFX3', start + 2 + muzzle_fx.BLEND_BYTES,
                  count, 0, 4, 5 << 5, *(0,) * 13) +
                  struct.pack('>I4BI', 1 << 16, 0, 0, 3, 1, start))
        if shared:
            packet += struct.pack('>I4BI', (1 << 16) | (1 << 8), 0, 0, 3, 1, start)
        packet += pixels + struct.pack('>4sHBBI', b'ADD2', 0, 80, 56, 0) + bytes(4096)
        return muzzle_fx.bind_palette(packet, texture_palette(self.words), None)

    def test_packed_texels_preserve_nearest_sampling_when_downscaled_or_expanded(self):
        packet = self.packed_packet(shared=True)
        ok, fx, storage = self.open(packet)
        self.assertTrue(ok)
        table = packet[-4096:]
        for width, height in ((1, 1), (30, 21), (60, 42), (80, 56), (160, 112), (320, 224)):
            pixels = (C.c_uint8 * (width * height + 8))(*([1] * (width * height + 8)))
            self.lib.muzzle_fx_draw(C.byref(fx), 1, 0, 0, 0, pixels, width, height, width, None)
            expected = [1] * len(pixels)
            for y in range(height):
                for x in range(width):
                    sx, sy = x * 80 // width, y * 56 // height
                    if sx < 3 and sy == 0:
                        expected[y * width + x] = table[(0, 1, 2)[sx] * 256 + 1]
            self.assertEqual(list(pixels), expected)
        bad = bytearray(packet)
        struct.pack_into('>I', bad, 44 + 12 + 8, 44 + 24 + 1)
        self.assertFalse(self.open(bytes(bad))[0])
        bad = bytearray(packet)
        bad[44 + 24 + 1] |= 1
        self.assertFalse(self.open(bytes(bad))[0])

    def test_one_frame_particle_expires_on_the_next_eligible_update(self):
        frame = dict(source_frame=0, rgba_offset=0, rgba_bytes=4, width=1, height=1)
        particle = {'relative offset': (0, 0, 0), 'tint lower bound': (1, 1, 1, 1),
                    'tint upper bound': (1, 1, 1, 1)}
        settings = {'flags': (8,), 'lifespan': (0.3, 0.3), 'animation rate': (0, 0),
                    'looping sequence count': (0,), 'final sequence count': (0,)}
        layer = (None, 0, particle, None, {'source_frame_count': 1}, [frame], settings)
        marker = {'position': (1, 0, 0), 'basis': ((1, 0, 0), (0, 1, 0), (0, 0, 1))}
        with patch.object(muzzle_fx, '_project_layer', return_value=Image.new('RGBA', (1, 1), (150, 80, 0, 255))):
            initial = Image.new('RGB', (1, 1))
            expired = Image.new('RGB', (1, 1))
            muzzle_fx._draw_layer(initial, marker, layer, 0, bytes((150, 80, 0, 255)))
            muzzle_fx._draw_layer(expired, marker, layer, 1, bytes((150, 80, 0, 255)))
        self.assertEqual(initial.getpixel((0, 0)), (150, 80, 0))
        self.assertEqual(expired.getpixel((0, 0)), (0, 0, 0))

    def test_warm_amber_muzzle_flash_never_snaps_to_emerald_green_palette_entry(self):
        # Ice Fields-like blue-grey snow background + emerald teleporter green + warm cream/grey slots.
        snow_bg = 6 | (7 << 5) | (10 << 10)
        emerald = 3 | (22 << 5) | (5 << 10)
        warm_mid = 16 | (14 << 5) | (11 << 10)
        warm_hi = 28 | (24 << 5) | (16 << 10)
        amber_light = 11 | (8 << 5) | (1 << 10)
        words = (0, snow_bg, emerald, warm_mid, warm_hi, 0x7fff)
        colors = (0, amber_light) + (0,) * 14
        end = 44 + 12 + 2
        raw = (struct.pack('>4s2I16H', b'MFX3', end + muzzle_fx.BLEND_BYTES, 1, *colors) +
               struct.pack('>I4BI', 1 << 16, 0, 0, 2, 1, 56) + bytes((0x10, 0x00)) +
               struct.pack('>4sHBBI', b'ADD2', 0, 80, 56, 0) + bytes(4096))
        bound = muzzle_fx.bind_palette(raw, texture_palette(words), None)
        table = bound[-4096:]
        # Index 1 (snow_bg) + light 1 (amber_light) must NEVER snap to index 2 (emerald green).
        self.assertNotEqual(table[256 + 1], 2)
        self.assertIn(table[256 + 1], (3, 4))
