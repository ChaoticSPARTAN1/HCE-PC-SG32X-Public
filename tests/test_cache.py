"""Malformed synthetic indexes and compressed streams must stop extraction."""
import hashlib
from pathlib import Path
import struct
import tempfile
import unittest
import zlib

from installer import cache, core
from test_inputs import source_fixture

ROOT = Path(__file__).resolve().parents[1]


class CacheTests(unittest.TestCase):
    def setUp(self):
        parent = ROOT / "build/test-fixtures"
        parent.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(dir=parent)
        self.root = Path(self.temporary.name).resolve()
        assert self.root.is_relative_to(parent.resolve())
        self.addCleanup(self.temporary.cleanup)
        self.plan = source_fixture(self.root)

    def observation(self, alias):
        context = core.StageContext(self.plan)
        result = core.hash_inputs(context, core.Cancellation())
        self.assertEqual(result.status, core.Status.OK)
        observation = next(x for x in context.state["observations"] if x.file.alias == alias)
        expected = next(x["sha256"] for x in context.state["input_manifest"]["files"] if x["alias"] == alias)
        return observation, expected

    def forge_xbox(self, operation):
        file = self.root / "xbox/beavercreek.map"
        current = file.read_bytes()
        raw = bytearray(current[:2048] + zlib.decompress(current[2048:]))
        operation(raw)
        file.write_bytes(raw[:2048] + zlib.compress(raw[2048:]) + bytes(3))

    def test_xbox_and_pc_indexes_and_tag_pointer_reads(self):
        for alias in ("xbox/beavercreek.map", "pc/timberland.map"):
            observation, expected = self.observation(alias)
            document = cache.read_cache(observation, expected)
            self.assertEqual(len(document.tags), 1)
            self.assertEqual(document.tags[0].group, "scnr")
            self.assertEqual(document.tags[0].path, "levels\\fixture\\scenario")
            self.assertEqual(document.summary()["groups"], {"scnr": 1})
            self.assertEqual(len(document.read_tag(document.tags[0].address, 4)), 4)
            for address, size in ((document.tag_base - 1, 1),
                                  (document.tag_base + 2048, 1),
                                  (document.tag_base, -1)):
                with self.assertRaises(core.inputs.InputError):
                    document.read_tag(address, size)

    def test_declared_output_bound_stops_compressed_expansion(self):
        self.forge_xbox(lambda raw: raw.extend(bytes(8192)))
        observation, expected = self.observation("xbox/beavercreek.map")
        with self.assertRaises(core.inputs.InputError):
            cache.read_cache(observation, expected)

    def test_nonzero_trailing_data_is_rejected(self):
        file = self.root / "xbox/beavercreek.map"
        file.write_bytes(file.read_bytes()[:-1] + b"X")
        observation, expected = self.observation("xbox/beavercreek.map")
        with self.assertRaises(core.inputs.InputError):
            cache.read_cache(observation, expected)

    def test_invalid_tag_count_signature_and_path_pointer(self):
        file = self.root / "xbox/beavercreek.map"
        original = file.read_bytes()
        for offset, value in ((2048 + 12, 65536), (2048 + 32, 0),
                              (2048 + 36 + 16, 0x803A6000 + 2048),
                              (2048 + 36 + 12, 0x10001)):
            file.write_bytes(original)
            self.forge_xbox(lambda raw: struct.pack_into("<I", raw, offset, value))
            observation, expected = self.observation("xbox/beavercreek.map")
            with self.assertRaises(core.inputs.InputError):
                cache.read_cache(observation, expected)

    def test_source_hash_is_rechecked_during_decode(self):
        observation, expected = self.observation("xbox/beavercreek.map")
        with self.assertRaises(core.inputs.InputError):
            cache.read_cache(observation, "0" * 64)
        self.assertEqual(len(expected), 64)

    def test_resource_index_and_invalid_entry(self):
        observation, expected = self.observation("pc/bitmaps.map")
        result = cache.read_resource_index(observation, expected)
        self.assertEqual(result["entries"][0]["path"], "fixture")
        file = self.root / "pc/bitmaps.map"
        data = bytearray(file.read_bytes())
        struct.pack_into("<I", data, 32 + 4, 1 << 29)
        file.write_bytes(data)
        observation, expected = self.observation("pc/bitmaps.map")
        with self.assertRaises(core.inputs.InputError):
            cache.read_resource_index(observation, expected)

    def test_complete_index_stage_does_not_claim_asset_conversion(self):
        context = core.StageContext(self.plan)
        result = core.extract_cache(context, core.Cancellation())
        self.assertEqual(result.status, core.Status.OK)
        self.assertEqual(result.payload["cache_count"], 22)
        self.assertEqual(result.payload["resource_count"], 2)
        self.assertFalse(result.payload["conversion_complete"])
        self.assertFalse(Path(self.plan.output_root).exists())

    def test_cancelled_index_stage_commits_no_partial_index(self):
        token = core.Cancellation()
        active = [False]
        context = core.StageContext(self.plan, progress=lambda *args: token.cancel() if active[0] else None)
        self.assertEqual(core.hash_inputs(context, token).status, core.Status.OK)
        active[0] = True
        self.assertEqual(core.extract_cache(context, token).status, core.Status.CANCELLED)
        self.assertNotIn("cache_indexes", context.state)


if __name__ == "__main__":
    unittest.main()
