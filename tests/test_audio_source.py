"""Bounded sample offsets and source permutation chains are never guessed."""
from dataclasses import replace
import struct
import unittest

from installer import audio_source, bitmaps, cache, inputs, layouts
from test_world import geometry_fixture


def sound_fixture(schemas, *, external=0, next_index=-1):
    source = geometry_fixture(7, schemas)
    data = bytearray(source.data)
    base, tag_start = source.tag_base, 12288
    root, pitch, row = 2048, 2300, 2400
    sound = schemas.layout('Sound')
    ranges = schemas.layout('SoundPitchRange')
    perm = schemas.layout('SoundPermutation')
    struct.pack_into('<HH', data, tag_start + root + sound.field('channel count').offset, 0, 1)
    struct.pack_into('<I', data, tag_start + root + sound.field('promotion sound').offset + 12, 0xffffffff)
    struct.pack_into('<iI', data, tag_start + root + sound.field('pitch ranges').offset, 1, base + pitch)
    struct.pack_into('<H', data, tag_start + pitch + ranges.field('actual permutation count').offset, 1)
    struct.pack_into('<iI', data, tag_start + pitch + ranges.field('permutations').offset, 1, base + row)
    struct.pack_into('<Hh', data, tag_start + row + perm.field('format').offset, 1, next_index)
    struct.pack_into('<5I', data, tag_start + row + perm.field('samples').offset, 36, external, 4096, 0, 0)
    raw = struct.pack('<hBB', 100, 0, 0) + bytes(32)
    data[4096:4132] = raw
    tags = source.tags + (cache.TagEntry(2, 'snd!', 2, 'fixture/sound', base + root, 0),)
    return replace(source, data=bytes(data), tags=tags)


class AudioSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.schemas = layouts.LayoutCatalog()

    def test_internal_payload_and_metadata(self):
        sound = audio_source.decode_sound(sound_fixture(self.schemas), 2, self.schemas)
        self.assertEqual((sound.sample_rate, sound.channels), (22050, 1))
        self.assertEqual(len(sound.permutations[0].samples), 36)
        self.assertEqual(sound.permutations[0].next_permutation, -1)
        self.assertEqual(sound.permutations[0].samples_descriptor, (36, 0, 4096, 0, 0))

    def test_external_requires_verified_sound_session(self):
        with self.assertRaises(inputs.InputError):
            audio_source.decode_sound(sound_fixture(self.schemas, external=1), 2, self.schemas)
        source = sound_fixture(self.schemas)
        with self.assertRaises(inputs.InputError):
            bitmaps.ResourceSession(source.observation, '0' * 64, resource_type=2)

    def test_bad_continuations_and_extent(self):
        for link in (0, 1, -2):
            with self.assertRaises(inputs.InputError):
                audio_source.decode_sound(sound_fixture(self.schemas, next_index=link), 2, self.schemas)
        source = sound_fixture(self.schemas)
        data = bytearray(source.data)
        offset = 12288 + 2400 + self.schemas.layout('SoundPermutation').field('samples').offset
        struct.pack_into('<5I', data, offset, 36, 0, len(data) - 1, 0, 0)
        with self.assertRaises(inputs.InputError):
            audio_source.decode_sound(replace(source, data=bytes(data)), 2, self.schemas)

    def test_cancellation_and_indexed_metadata(self):
        source = sound_fixture(self.schemas)
        with self.assertRaises(inputs.InputCancelled):
            audio_source.decode_sound(source, 2, self.schemas, cancelled=lambda: True)
        tags = source.tags[:-1] + (replace(source.tags[-1], indexed=1),)
        with self.assertRaises(inputs.InputError):
            audio_source.decode_sound(replace(source, tags=tags), 2, self.schemas)

    def test_root_permutations_helper(self):
        sound = audio_source.decode_sound(sound_fixture(self.schemas), 2, self.schemas)
        self.assertEqual(audio_source.root_permutations(sound), (0,))
        split = replace(sound, permutations=(
            replace(sound.permutations[0], permutation=0, next_permutation=2),
            replace(sound.permutations[0], permutation=1, next_permutation=-1),
            replace(sound.permutations[0], permutation=2, next_permutation=-1),
        ))
        self.assertEqual(audio_source.root_permutations(split), (0, 1))


if __name__ == '__main__':unittest.main()
