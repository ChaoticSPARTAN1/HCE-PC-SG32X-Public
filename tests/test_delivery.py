"""Exercise delivery preservation and containment in isolated directories."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
import struct
import hashlib

SPEC = importlib.util.spec_from_file_location(
    "delivery", Path(__file__).resolve().parents[1] / "tools/deliver_build.py")
DELIVERY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(DELIVERY)


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        fixture_root = Path(__file__).resolve().parents[1] / "build" / "test-fixtures"
        fixture_root.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(dir=fixture_root)
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        assert self.root.resolve().is_relative_to(fixture_root.resolve())
        self.card = self.root / "card"
        self.card.mkdir()
        self.source = self.root / "new.32x"
        self.source.write_bytes(b"validated candidate bytes")
        self.hash = DELIVERY.digest(self.source)
        self.filename = "Halo-CE-32X-Build002-HelloWorld-abc12345.32x"
        self.stamp = "20261103-120000-abc12345"

    def apply(self):
        return DELIVERY.copy_and_archive(self.source, self.card, self.filename,
                                         self.hash, self.stamp)

    def test_new_delivery_and_empty_backup_folder(self):
        result = self.apply()
        folder = self.card / "4 Homebrew/Halo CE 32X"
        self.assertEqual((folder / self.filename).read_bytes(), self.source.read_bytes())
        self.assertTrue((folder / "Older Builds").is_dir())
        self.assertEqual(result["archived"], [])
        self.assertTrue(result["readback_verified"])

    def test_archive_project_builds_preserve_saves_and_unrelated_files(self):
        folder = self.card / "4 Homebrew/Halo CE 32X"
        folder.mkdir(parents=True)
        old_name = "Halo-CE-32X-Build001-Diagnostic-12345678.32x"
        (folder / old_name).write_bytes(b"old candidate")
        (folder / "other-game.32x").write_bytes(b"unrelated")
        (folder / "save.srm").write_bytes(b"save bytes")
        result = self.apply()
        self.assertFalse((folder / old_name).exists())
        self.assertEqual((folder / "Older Builds" / self.stamp / old_name).read_bytes(),
                         b"old candidate")
        self.assertEqual((folder / "other-game.32x").read_bytes(), b"unrelated")
        self.assertEqual((folder / "save.srm").read_bytes(), b"save bytes")
        self.assertEqual(len(result["archived"]), 1)

    def test_conflicting_destination_is_never_overwritten(self):
        folder = self.card / "4 Homebrew/Halo CE 32X"
        folder.mkdir(parents=True)
        (folder / self.filename).write_bytes(b"different existing data")
        with self.assertRaises(ValueError):
            self.apply()
        self.assertEqual((folder / self.filename).read_bytes(), b"different existing data")

    def test_source_hash_mismatch_writes_nothing(self):
        self.source.write_bytes(b"modified after validation")
        with self.assertRaises(ValueError):
            self.apply()
        self.assertEqual(list(self.card.iterdir()), [])

    def test_filename_traversal_writes_nothing(self):
        with self.assertRaises(ValueError):
            DELIVERY.copy_and_archive(self.source, self.card, "../bad.32x",
                                      self.hash, self.stamp)
        self.assertEqual(list(self.card.iterdir()), [])

    def test_wrong_volume_identity(self):
        expected = {"FileSystem": "exFAT", "Size": 1234, "UniqueId": "expected"}
        for field in expected:
            wrong = dict(expected)
            wrong[field] = "different"
            with self.assertRaises(ValueError):
                DELIVERY.verify_volume(expected, wrong)

    def test_resolved_escape_rejected(self):
        with self.assertRaises(ValueError):
            DELIVERY.contained(self.root / "outside", self.card)

    def test_module_name_is_not_fixed_magic_and_bounds_are_checked(self):
        header = bytearray(2048)
        header[0x100:0x110] = b"SEGA 32X        "
        header[0x3C0:0x3D0] = b"TEST MODULE     "
        struct.pack_into(">5I", header, 0x3D4, 0x1000, 0, 4096,
                         0x06000010, 0x06000020)
        startup_hash = hashlib.sha256(header[0x3F0:0x800]).hexdigest()
        DELIVERY.validate_rom_header(header, 8192, startup_hash)
        for offset, value in ((0x3D4, 8192), (0x3D8, 256 * 1024),
                              (0x3DC, 0), (0x3E0, 0x06001000),
                              (0x3E4, 0x06000021)):
            invalid = bytearray(header)
            struct.pack_into(">I", invalid, offset, value)
            with self.assertRaises(ValueError):
                DELIVERY.validate_rom_header(invalid, 8192, startup_hash)
        with self.assertRaises(ValueError):
            DELIVERY.validate_rom_header(header, 8192, "0" * 64)


    def test_ssf_requires_the_banked_32x_directory(self):
        size = 0x400000
        header = bytearray(2048)
        header[0x100:0x110] = DELIVERY.SSF_HEADER
        header[0x3c0:0x3d0] = b"HCE32X GAME".ljust(16, b" ")
        struct.pack_into(">I", header, 0x1a4, size - 1)
        struct.pack_into(">5I", header, 0x3d4, 0x1000, 0, 4096, 0x06000010, 0x06000020)
        start = hashlib.sha256(header[0x3f0:0x800]).hexdigest()
        directory = (struct.pack(">4s4I", b"GCP1", 2, size, 0, 6) +
                     b"".join(struct.pack(">3I", kind, 0x20000 + kind * 4, 4) for kind in range(1, 6)) +
                     struct.pack(">3I", 0x80000009, 0x380000, 16))
        DELIVERY.validate_rom_header(header, size, start, directory=directory)
        packed = directory[:-8] + struct.pack(">2I", 0x380004, 16)
        DELIVERY.validate_rom_header(header, size, start, directory=packed)
        for invalid in (None, directory[:-1], directory[:-8] + struct.pack(">2I", 0x3ffffc, 16)):
            with self.assertRaises(ValueError):
                DELIVERY.validate_rom_header(header, size, start, directory=invalid)

    def test_ssf_objective_packet_accepts_full_map_sizes_up_to_428(self):
        size = 0x400000
        header = bytearray(2048)
        header[0x100:0x110] = DELIVERY.SSF_HEADER
        header[0x3c0:0x3d0] = b"HCE32X GAME".ljust(16, b" ")
        struct.pack_into(">I", header, 0x1a4, size - 1)
        struct.pack_into(">5I", header, 0x3d4, 0x1000, 0, 4096, 0x06000010, 0x06000020)
        start = hashlib.sha256(header[0x3f0:0x800]).hexdigest()
        base = (struct.pack(">4s4I", b"GCP1", 2, size, 0, 6) +
                b"".join(struct.pack(">3I", kind, 0x20000 + kind * 4, 4) for kind in range(1, 6)))
        for valid_obj_size in (36, 316, 332, 380, 428):
            DELIVERY.validate_rom_header(
                header, size, start,
                directory=base + struct.pack(">3I", 26, 0x21000, valid_obj_size))
        for bad_obj_size in (44, 382, 444):
            with self.assertRaises(ValueError):
                DELIVERY.validate_rom_header(
                    header, size, start,
                    directory=base + struct.pack(">3I", 26, 0x21000, bad_obj_size))


if __name__ == "__main__":
    unittest.main()
