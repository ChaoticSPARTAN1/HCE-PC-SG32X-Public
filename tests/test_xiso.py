"""Synthetic XDVDFS (Xbox ISO) container tests for bounded, fail-closed input reading."""
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest

from installer import cache, core, inputs, xiso
from tests.test_inputs import cache_envelope, source_fixture

ROOT = Path(__file__).resolve().parents[1]


def _pack_dir_entries(entries):
    """Build a valid balanced-ish XDVDFS directory BST for [(name, sector, size, attrs), ...]."""
    ordered = sorted(entries, key=lambda row: row[0].upper())
    buf = bytearray()
    offsets = {}

    def emit(items):
        if not items:
            return 0
        mid = len(items) // 2
        name, sector, size, attrs = items[mid]
        raw_name = name.encode("ascii")
        pos = len(buf)
        assert (pos & 3) == 0
        # Reserve space for node, then recursively emit children.
        node_size = (14 + len(raw_name) + 3) & ~3
        buf.extend(bytes(node_size))
        left_off = emit(items[:mid])
        right_off = emit(items[mid + 1:])
        struct.pack_into("<HHIIBB", buf, pos, left_off // 4, right_off // 4,
                         sector, size, attrs, len(raw_name))
        buf[pos + 14:pos + 14 + len(raw_name)] = raw_name
        offsets[name] = pos
        return pos

    emit(ordered)
    return bytes(buf)


def build_synthetic_xiso(root: Path, *, include_xbe=True, xbe_magic=b"XBEH", extra_file=None):
    """Create a valid synthetic XISO containing default.xbe and all 14 Xbox .map caches."""
    xbox_maps = [(key + ".map", cache_envelope(key, 5, 1))
                 for key, _, edition in inputs.MAPS if edition == "xbox"]
    xbox_maps.append(("ui.map", cache_envelope("ui", 5, 2)))

    # Sector 32 = volume descriptor, Sector 33 = root dir, Sector 34 = maps dir, Sector 35+ = files.
    next_sector = 35
    chunks = {}

    xbe_data = xbe_magic + bytes(0x200 - len(xbe_magic))
    xbe_sector = next_sector
    if include_xbe:
        chunks[xbe_sector] = xbe_data
        next_sector += (len(xbe_data) + xiso.SECTOR - 1) // xiso.SECTOR

    map_entries = []
    for name, payload in xbox_maps:
        chunks[next_sector] = payload
        map_entries.append((name, next_sector, len(payload), 0x20))
        next_sector += (len(payload) + xiso.SECTOR - 1) // xiso.SECTOR

    maps_dir = _pack_dir_entries(map_entries)
    chunks[34] = maps_dir

    root_entries = [("maps", 34, len(maps_dir), 0x10)]
    if include_xbe:
        root_entries.append(("default.xbe", xbe_sector, len(xbe_data), 0x20))
    if extra_file is not None:
        name, payload = extra_file
        chunks[next_sector] = payload
        root_entries.append((name, next_sector, len(payload), 0x20))
        next_sector += (len(payload) + xiso.SECTOR - 1) // xiso.SECTOR

    root_dir = _pack_dir_entries(root_entries)
    chunks[33] = root_dir

    image = bytearray(next_sector * xiso.SECTOR)
    vd_off = 32 * xiso.SECTOR
    image[vd_off:vd_off + 20] = xiso.MAGIC
    struct.pack_into("<II", image, vd_off + 20, 33, len(root_dir))
    image[vd_off + xiso.SECTOR - 20:vd_off + xiso.SECTOR] = xiso.MAGIC
    for sector, payload in chunks.items():
        start = sector * xiso.SECTOR
        image[start:start + len(payload)] = payload

    iso_path = root / "owned-xbox.iso"
    iso_path.write_bytes(image)
    return iso_path


class XisoTests(unittest.TestCase):
    def setUp(self):
        temporary_root = ROOT / "build/test-fixtures"
        temporary_root.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(dir=temporary_root)
        self.root = Path(self.temporary.name).resolve()
        self.addCleanup(self.temporary.cleanup)
        folder_plan = source_fixture(self.root)
        self.pc_dir = folder_plan.pc_input
        self.output_dir = str(self.root / "iso-output")

    def test_synthetic_xiso_preflight_hash_and_cache_read(self):
        iso_path = build_synthetic_xiso(self.root)
        plan = core.Plan(str(iso_path), self.pc_dir, self.output_dir)
        context = core.StageContext(plan)

        pre = core.preflight(context, core.Cancellation())
        self.assertEqual(pre.status, core.Status.OK)
        self.assertEqual(pre.payload, {"input_files": 24, "maps": 19})
        self.assertFalse(Path(self.output_dir).exists())

        disc_res = core.extract_disc(context, core.Cancellation())
        self.assertEqual(disc_res.status, core.Status.OK)
        self.assertEqual(disc_res.payload["format"], "xiso")
        self.assertEqual(len(disc_res.payload["default_xbe"]["sha256"]), 64)

        hashed = core.hash_inputs(context, core.Cancellation())
        self.assertEqual(hashed.status, core.Status.OK)
        manifest_text = json.dumps(context.state["input_manifest"])
        self.assertNotIn(str(self.root), manifest_text)
        self.assertIn("disc_lineage", context.state["input_manifest"])

        extracted = core.extract_cache(context, core.Cancellation())
        self.assertEqual(extracted.status, core.Status.OK)
        self.assertEqual(extracted.payload["cache_count"], 22)
        self.assertEqual(extracted.payload["resource_count"], 2)

        # Verify reading an individual Xbox cache straight out of the ISO container.
        expected = {row["alias"]: row["sha256"] for row in context.state["input_manifest"]["files"]}
        beaver = next(obs for obs in context.state["observations"] if obs.file.alias == "xbox/beavercreek.map")
        doc = cache.read_cache(beaver, expected[beaver.file.alias])
        self.assertEqual(doc.observation.header["cache_id"], "beavercreek")
        self.assertEqual(len(doc.tags), 1)

    def test_xiso_missing_or_corrupt_xbe_rejected(self):
        no_xbe = build_synthetic_xiso(self.root / "no_xbe" if False else self.root, include_xbe=False)
        plan = core.Plan(str(no_xbe), self.pc_dir, self.output_dir)
        res = core.preflight(core.StageContext(plan), core.Cancellation())
        self.assertEqual(res.status, core.Status.INPUT_ERROR)
        self.assertIn("default.xbe", res.detail)

        bad_xbe = build_synthetic_xiso(self.root, include_xbe=True, xbe_magic=b"NOPE")
        plan2 = core.Plan(str(bad_xbe), self.pc_dir, self.output_dir)
        res2 = core.preflight(core.StageContext(plan2), core.Cancellation())
        self.assertEqual(res2.status, core.Status.INPUT_ERROR)
        self.assertIn("default.xbe", res2.detail)

    def test_xiso_unsafe_filename_rejected(self):
        bad_name = build_synthetic_xiso(self.root, extra_file=("con.txt", b"bad"))
        plan = core.Plan(str(bad_name), self.pc_dir, self.output_dir)
        res = core.preflight(core.StageContext(plan), core.Cancellation())
        self.assertEqual(res.status, core.Status.INPUT_ERROR)

    def test_xiso_mutation_between_preflight_and_hash_rejected(self):
        iso_path = build_synthetic_xiso(self.root)
        plan = core.Plan(str(iso_path), self.pc_dir, self.output_dir)
        context = core.StageContext(plan)
        self.assertEqual(core.preflight(context, core.Cancellation()).status, core.Status.OK)
        before = iso_path.stat()
        with iso_path.open("ab") as stream:
            stream.write(bytes(xiso.SECTOR))
        os.utime(iso_path, ns=(before.st_atime_ns, before.st_mtime_ns + 1000000000))
        res = core.hash_inputs(context, core.Cancellation())
        self.assertEqual(res.status, core.Status.INPUT_ERROR)


if __name__ == "__main__":
    unittest.main()
