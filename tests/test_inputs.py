"""Synthetic cache envelopes test bounds, source identity and read-only behavior."""
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
import zlib

from installer import core, inputs

ROOT = Path(__file__).resolve().parents[1]


def cache_envelope(name, version, kind):
    data = bytearray(4096)
    data[:4], data[2044:2048] = b"daeh", b"toof"
    struct.pack_into("<5I", data, 4, version, len(data), 3 if version == 5 else 0, 2048, 2048)
    data[32:32 + len(name)] = name.encode("ascii")
    build = "01.10.12.2276" if version == 5 else "01.00.00.0564"
    data[64:64 + len(build)] = build.encode("ascii")
    struct.pack_into("<H", data, 96, kind)
    base = 0x803A6000 if version == 5 else 0x40440000
    index_size = 36 if version == 5 else 40
    struct.pack_into("<4I", data, 2048, base + index_size, 0, 0, 1)
    data[2048 + index_size - 4:2048 + index_size] = b"sgat"
    path = b"levels\\fixture\\scenario\0"
    name_address = base + index_size + 32
    struct.pack_into("<8I", data, 2048 + index_size,
                     int.from_bytes(b"scnr", "big"), 0xFFFFFFFF, 0xFFFFFFFF,
                     0, name_address, name_address + len(path), 0, 0)
    data[2048 + index_size + 32:2048 + index_size + 32 + len(path)] = path
    return bytes(data[:2048]) + zlib.compress(data[2048:]) + bytes(3) if version == 5 else data


def source_fixture(root):
    xbox, pc = root / "xbox", root / "pc"
    xbox.mkdir(parents=True)
    pc.mkdir()
    for key, _, edition in inputs.MAPS:
        folder, version = (xbox, 5) if edition == "xbox" else (pc, 7)
        (folder / (key + ".map")).write_bytes(cache_envelope(key, version, 1))
    for folder, version in ((xbox, 5), (pc, 7)):
        (folder / "ui.map").write_bytes(cache_envelope("ui", version, 2))
    (pc / "a50.map").write_bytes(cache_envelope("a50", 7, 0))
    for name, kind in (("bitmaps", 1), ("sounds", 2)):
        data = bytearray(64)
        struct.pack_into("<4I", data, 0, kind, 16, 32, 1)
        data[16:24] = b"fixture\0"
        (pc / (name + ".map")).write_bytes(data)
    return core.Plan(str(xbox), str(pc), str(root / "output"))


class InputTests(unittest.TestCase):
    def setUp(self):
        temporary_root = ROOT / "build/test-fixtures"
        temporary_root.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(dir=temporary_root)
        self.root = Path(self.temporary.name).resolve()
        assert self.root.is_relative_to(temporary_root.resolve())
        self.addCleanup(self.temporary.cleanup)
        self.plan = source_fixture(self.root)
        self.context = core.StageContext(self.plan)

    def test_all_19_headers_and_24_inputs_without_writes(self):
        result = core.preflight(self.context, core.Cancellation())
        self.assertEqual(result.status, core.Status.OK)
        self.assertEqual(result.payload, {"input_files": 24, "maps": 19})
        self.assertFalse(Path(self.plan.output_root).exists())
        self.assertEqual(len(self.context.state["observations"]), 24)

    def test_input_manifest_is_deterministic_and_excludes_machine_paths(self):
        first = core.hash_inputs(self.context, core.Cancellation())
        self.assertEqual(first.status, core.Status.OK)
        second_root = self.root / "second"
        second = core.StageContext(source_fixture(second_root))
        other = core.hash_inputs(second, core.Cancellation())
        self.assertEqual(first.payload["source_manifest_digest"],
                         other.payload["source_manifest_digest"])
        encoded = json.dumps(self.context.state["input_manifest"])
        self.assertNotIn(str(self.root), encoded)
        self.assertEqual(len(self.context.state["input_manifest"]["maps"]), 19)

    def test_wrong_identity_version_kind_and_resource_bounds(self):
        cases = (("xbox/beavercreek.map", 4, "<I", 7),
                 ("xbox/beavercreek.map", 96, "<H", 0),
                 ("xbox/beavercreek.map", 20, "<I", 1 << 29),
                 ("pc/bitmaps.map", 12, "<I", 1 << 30))
        for relative, offset, fmt, value in cases:
            file = self.root / relative
            original = file.read_bytes()
            changed = bytearray(original)
            struct.pack_into(fmt, changed, offset, value)
            file.write_bytes(changed)
            self.assertEqual(core.preflight(core.StageContext(self.plan), core.Cancellation()).status,
                             core.Status.INPUT_ERROR)
            file.write_bytes(original)
        (self.root / "xbox/beavercreek.map").write_bytes(cache_envelope("wizard", 5, 1))
        self.assertEqual(core.preflight(core.StageContext(self.plan), core.Cancellation()).status,
                         core.Status.INPUT_ERROR)

    def test_missing_selected_map_is_explicit(self):
        (self.root / "pc/infinity.map").unlink()
        result = core.preflight(self.context, core.Cancellation())
        self.assertEqual(result.status, core.Status.INPUT_ERROR)
        self.assertIn("pc/infinity.map", result.detail)

    def test_overlap_and_reference_project_output_are_rejected(self):
        for output in (self.plan.xbox_input, str(self.root), self.plan.pc_input + "/new"):
            plan = core.Plan(self.plan.xbox_input, self.plan.pc_input, output)
            self.assertEqual(core.validate_containment(core.StageContext(plan), core.Cancellation()).status,
                             core.Status.INPUT_ERROR)
        reference = self.root / "reference-project"
        (reference / ".git").mkdir(parents=True)
        moved = reference / "maps"
        Path(self.plan.xbox_input).rename(moved)
        plan = core.Plan(str(moved), self.plan.pc_input, str(reference / "generated"))
        result = core.validate_containment(core.StageContext(plan), core.Cancellation())
        self.assertEqual(result.status, core.Status.INPUT_ERROR)

    def test_own_source_tree_cannot_receive_generated_assets(self):
        for output in (ROOT / "installer" / "generated", ROOT / "new-build-folder"):
            plan = core.Plan(self.plan.xbox_input, self.plan.pc_input, str(output))
            result = core.validate_containment(core.StageContext(plan), core.Cancellation())
            self.assertEqual(result.status, core.Status.INPUT_ERROR)
            self.assertIn("ignored build or private folder", result.detail)
        for parent in (ROOT / "build", ROOT / "private"):
            plan = core.Plan(self.plan.xbox_input, self.plan.pc_input, str(parent / "generated"))
            result = core.validate_containment(core.StageContext(plan), core.Cancellation())
            self.assertEqual(result.status, core.Status.OK)
            self.assertEqual(inputs._staging_parent(parent), parent)
        with tempfile.TemporaryDirectory() as external:
            path = Path(external).resolve() / "generated"
            plan = core.Plan(self.plan.xbox_input, self.plan.pc_input, str(path))
            result = core.validate_containment(core.StageContext(plan), core.Cancellation())
            self.assertEqual(result.status, core.Status.OK)
            self.assertEqual(inputs._staging_parent(path), path.parent)
            self.assertFalse(path.exists())

    def test_install_parent_maps_folder_supported_without_fallback(self):
        for edition in ("xbox", "pc"):
            source = self.root / edition
            moved = self.root / (edition + "-install/maps")
            moved.parent.mkdir()
            source.rename(moved)
        plan = core.Plan(str(self.root / "xbox-install"), str(self.root / "pc-install"),
                         self.plan.output_root)
        self.assertEqual(core.preflight(core.StageContext(plan), core.Cancellation()).status,
                         core.Status.OK)

    def test_mutation_between_inspection_and_hash_is_rejected(self):
        self.assertEqual(core.preflight(self.context, core.Cancellation()).status, core.Status.OK)
        file = self.root / "xbox/beavercreek.map"
        original = file.stat()
        with file.open("ab") as stream:
            stream.write(b"changed")
        os.utime(file, ns=(original.st_atime_ns, original.st_mtime_ns + 1000000000))
        self.assertEqual(core.hash_inputs(self.context, core.Cancellation()).status,
                         core.Status.INPUT_ERROR)
        self.assertNotIn("input_manifest", self.context.state)

    def test_cancel_during_hash_leaves_no_manifest_or_output(self):
        token = core.Cancellation()
        context = core.StageContext(self.plan, progress=lambda *args: token.cancel())
        result = core.hash_inputs(context, token)
        self.assertEqual(result.status, core.Status.CANCELLED)
        self.assertNotIn("input_manifest", context.state)
        self.assertFalse(Path(self.plan.output_root).exists())

    def test_pipeline_stops_at_real_unimplemented_payload_decoder(self):
        result = core.run_pipeline(self.plan, core.Cancellation())
        self.assertEqual(result.status, core.Status.INPUT_ERROR)
        self.assertEqual(result.stage, "canonical_world")
        self.assertEqual(len(result.payload["source_manifest_digest"]), 64)
        self.assertFalse(result.payload["conversion_complete"])
        self.assertFalse(Path(self.plan.output_root).exists())

    def test_inspection_reports_only_input_completion(self):
        result = core.inspect_owned_inputs(self.plan, core.Cancellation())
        self.assertEqual(result.status, core.Status.OK)
        self.assertEqual(result.payload["maps"], 19)
        self.assertFalse(result.payload["conversion_complete"])
        self.assertFalse(Path(self.plan.output_root).exists())

    def test_failed_reinspection_clears_previous_manifest(self):
        self.assertEqual(core.hash_inputs(self.context, core.Cancellation()).status, core.Status.OK)
        (self.root / "pc/infinity.map").unlink()
        self.assertEqual(core.preflight(self.context, core.Cancellation()).status, core.Status.INPUT_ERROR)
        self.assertNotIn("input_manifest", self.context.state)


if __name__ == "__main__":
    unittest.main()
