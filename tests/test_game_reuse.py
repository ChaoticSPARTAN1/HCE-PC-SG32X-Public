import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from installer import game_reuse, inputs


class BuildReuseTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.stage = self.root / 'staging'
        rom = self.stage / 'cartridges' / 'beavercreek' / 'game.32x'
        rom.parent.mkdir(parents=True)
        rom.write_bytes(b'rom')
        rom.with_name('candidate-receipt.json').write_bytes(b'{}')
        self.rom = rom.relative_to(self.stage)
        (self.stage / 'world.bin').write_bytes(b'map')
        index = {'cartridges': [{'map': 'beavercreek', 'file': self.rom.as_posix(),
                                'bytes': 3, 'sha256': hashlib.sha256(b'rom').hexdigest()}]}
        manifest = json.dumps(index).encode()
        (self.stage / 'installation.json').write_bytes(manifest)
        self.destination = self.root / ('source-build-' + hashlib.sha256(manifest).hexdigest()[:16])
        self.key = 'a' * 64
        self.never_cancel = lambda: False

    def test_reuse_and_recipe_invalidation(self):
        self.assertIsNone(game_reuse.find(self.root, self.key, self.never_cancel))
        self.assertFalse(game_reuse.publish(self.stage, self.destination, self.key, self.never_cancel))
        self.assertEqual(game_reuse.find(self.root, self.key, self.never_cancel)[0], self.destination)
        self.assertIsNone(game_reuse.find(self.root, 'b' * 64, self.never_cancel))
        (self.destination / self.rom).write_bytes(b'bad')
        with self.assertRaises(inputs.InputError):
            game_reuse.find(self.root, self.key, self.never_cancel)

    def test_legacy_adoption_requires_the_same_products(self):
        import shutil
        shutil.copytree(self.stage, self.destination)
        packet = self.destination / 'world.bin'
        packet.write_bytes(b'bad')
        with self.assertRaises(inputs.InputError):
            game_reuse.publish(self.stage, self.destination, self.key, self.never_cancel)
        self.assertEqual(packet.read_bytes(), b'bad')
        self.assertIsNone(game_reuse.find(self.root, self.key, self.never_cancel))
        packet.write_bytes(b'map')
        self.assertTrue(game_reuse.publish(self.stage, self.destination, self.key, self.never_cancel))
        self.assertEqual(game_reuse.find(self.root, self.key, self.never_cancel)[0], self.destination)

    def test_cancelled_publish_keeps_output_absent(self):
        with self.assertRaises(inputs.InputCancelled):
            game_reuse.publish(self.stage, self.destination, self.key, lambda: True)
        self.assertFalse(self.destination.exists())

    def test_streamed_inventory_ignores_scratch_link_files(self):
        for sub in ('launcher', 'pocket-launcher'):
            folder = self.stage / 'Streamed' / sub
            folder.mkdir(parents=True)
            (folder / 'game.32x').write_bytes(b'stream-rom')
            (folder / 'candidate-receipt.json').write_bytes(b'{}')
            (folder / 'target.map').write_bytes(b'temp-stage-path-1')
            (folder / 'main.o').write_bytes(b'temp-obj')
        (self.stage / 'Streamed' / 'MAPS.HXP').write_bytes(b'pack')
        self.assertFalse(game_reuse.publish(self.stage, self.destination, self.key, self.never_cancel))
        # Mutating temp linker scratch files inside Streamed/ must NOT break reuse verification.
        (self.destination / 'Streamed' / 'launcher' / 'target.map').write_bytes(b'temp-stage-path-2')
        (self.destination / 'Streamed' / 'pocket-launcher' / 'main.o').write_bytes(b'changed-obj')
        self.assertEqual(game_reuse.find(self.root, self.key, self.never_cancel)[0], self.destination)
        # Mutating a real streamed artifact MUST fail verification.
        (self.destination / 'Streamed' / 'pocket-launcher' / 'game.32x').write_bytes(b'corrupt')
        with self.assertRaises(inputs.InputError):
            game_reuse.find(self.root, self.key, self.never_cancel)


if __name__ == '__main__':
    unittest.main()
