"""Private stage caching preserves bytes and rejects incomplete or altered entries."""
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from installer import core, inputs, stagecache


class StageCacheTests(unittest.TestCase):
    def setUp(self):
        parent = Path(__file__).resolve().parents[1] / 'build/test-fixtures'
        parent.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(dir=parent)
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        assert self.root.is_relative_to(parent.resolve())
        self.store = stagecache.StageStore(self.root / 'cache')
        self.key = core.dag_key(('a' * 64,), 'b' * 64, 'c' * 64, {'stage': 'texture-base'})
        self.artifacts = {'pixels.bin': bytes(range(256)), 'metadata.json': b'{"schema":1}', 'empty.bin': b''}

    def test_clean_and_incremental_bytes_match_across_folders(self):
        receipt = self.store.commit(self.key, 'texture-base', self.artifacts)
        self.assertEqual(self.store.load(receipt), self.artifacts)
        repeated = self.store.commit(self.key, 'texture-base', dict(reversed(tuple(self.artifacts.items()))))
        self.assertEqual(repeated, receipt)
        second = stagecache.StageStore(self.root / 'clean-second')
        self.assertEqual(second.commit(self.key, 'texture-base', self.artifacts), receipt)
        self.assertEqual(second.load(receipt), self.store.load(receipt))

    def test_payload_and_manifest_tampering_are_rejected(self):
        receipt = self.store.commit(self.key, 'texture-base', self.artifacts)
        entry = self.store.root / self.key
        manifest = json.loads((entry / 'manifest.json').read_bytes())
        blob = entry / next(x['blob'] for x in manifest['artifacts'] if x['name'] == 'pixels.bin')
        blob.write_bytes(b'X' * 256)
        with self.assertRaises(inputs.InputError):self.store.load(receipt)
        blob.write_bytes(self.artifacts['pixels.bin'])
        (entry / 'manifest.json').write_bytes((entry / 'manifest.json').read_bytes() + b' ')
        with self.assertRaises(inputs.InputError):self.store.load(receipt)

    def test_existing_key_with_different_outputs_is_never_overwritten(self):
        receipt = self.store.commit(self.key, 'texture-base', self.artifacts)
        with self.assertRaises(inputs.InputError):
            self.store.commit(self.key, 'texture-base', {'pixels.bin': b'replacement'})
        self.assertEqual(self.store.load(receipt), self.artifacts)

    def test_cancelled_and_failed_writes_publish_no_entry(self):
        for failure in ('cancel', 'io'):
            token = core.Cancellation()
            store = stagecache.StageStore(self.root / failure)
            def progress(name):
                if failure == 'cancel':token.cancel()
                else:raise OSError('synthetic disk failure')
            with self.assertRaises(inputs.InputCancelled if failure == 'cancel' else OSError):
                store.commit(self.key, 'texture-base', self.artifacts, token.is_cancelled, progress)
            self.assertFalse((store.root / self.key).exists())
            self.assertTrue(all(p.name.startswith('.pending-') for p in store.root.iterdir()))

    def test_unexpected_file_and_wrong_receipt_are_rejected(self):
        receipt = self.store.commit(self.key, 'texture-base', self.artifacts)
        with self.assertRaises(inputs.InputError):self.store.load(replace(receipt, stage='wrong-stage'))
        (self.store.root / self.key / 'unrelated.txt').write_bytes(b'unexpected')
        with self.assertRaises(inputs.InputError):self.store.load(receipt)

    def test_traversal_and_recomputed_malicious_manifest_are_rejected(self):
        with self.assertRaises(inputs.InputError):self.store.commit('../escape', 'texture-base', self.artifacts)
        with self.assertRaises(inputs.InputError):self.store.commit(self.key, 'texture-base', {'../escape': b'bad'})
        receipt = self.store.commit(self.key, 'texture-base', self.artifacts)
        path = self.store.root / self.key / 'manifest.json'
        manifest = json.loads(path.read_bytes())
        manifest['artifacts'][0]['blob'] = '../../outside.bin'
        data = stagecache.canonical(manifest)
        path.write_bytes(data)
        receipt = replace(receipt, manifest_sha256=hashlib.sha256(data).hexdigest())
        with self.assertRaises(inputs.InputError):self.store.load(receipt)
        self.assertFalse((self.root / 'outside.bin').exists())

    def test_missing_entry_is_a_miss_and_orphans_are_not_reused(self):
        receipt = stagecache.StageReceipt(self.key, 'texture-base', 'd' * 64)
        self.assertIsNone(self.store.load(receipt))
        orphan = self.store.root / '.pending-orphan'
        orphan.mkdir(parents=True)
        (orphan / 'manifest.json').write_bytes(b'{}')
        self.assertIsNone(self.store.load(receipt))


if __name__ == '__main__':
    unittest.main()
