import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.check_native_layout import check


class NativeLayoutTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)

    def write_link(self, program=516, host=1024, ram=0x900, assets=None):
        (self.path / "target.bin").write_bytes(bytes(program))
        (self.path / "host.bin").write_bytes(bytes(host))
        padded = (program + 3) & ~3
        (self.path / "target.map").write_text(
            f"  0x{0x06000000 + padded:08x} __load_end = .\n"
            f"  0x{0x06000000 + padded:08x} __bss_start = .\n"
            f"  0x{0x06000000 + ram:08x} __bss_end = .\n"
            "  0x00000001 ASSERT ((__bss_end < 0x603a000), Static storage guard)\n",
            encoding="utf-8",
        )
        receipt = {"program_bytes": padded, "static_ram_end": ram,
                   "assets": {} if assets is None else assets}
        (self.path / "candidate-receipt.json").write_text(json.dumps(receipt), encoding="utf-8")

    def test_padding_can_fill_the_exact_cartridge_window(self):
        self.write_link(program=0x1E000 - 1, host=0x800, ram=0x39FFC)
        result = check(self.path)
        self.assertTrue(result["fits"])
        self.assertTrue(all(row["headroom_bytes"] == 0 for row in result["regions"].values()))

    def test_pre_directory_reservation_sets_the_program_limit(self):
        self.write_link(program=513, assets={"later": {"offset": 0x21000},
                                             "reserved": {"offset": 0x1200}})
        result = check(self.path)
        sh2 = result["regions"]["sh2"]
        self.assertFalse(result["fits"])
        self.assertEqual(sh2["reserved_by"], "reserved")
        self.assertEqual(sh2["headroom_bytes"], -4)
        self.assertTrue(result["regions"]["m68k"]["fits"])

    def test_host_capacity_is_independent(self):
        self.write_link(host=0x801)
        result = check(self.path)
        self.assertFalse(result["fits"])
        self.assertEqual(result["regions"]["m68k"]["headroom_bytes"], -1)
        self.assertTrue(result["regions"]["sh2"]["fits"])

    def test_ram_guard_is_exclusive(self):
        self.write_link(ram=0x3A000)
        result = check(self.path)
        self.assertFalse(result["fits"])
        self.assertEqual(result["regions"]["static_sdram"]["headroom_bytes"], -4)

    def test_rejects_artifacts_with_inconsistent_load_sizes(self):
        self.write_link()
        (self.path / "target.bin").write_bytes(bytes(520))
        with self.assertRaisesRegex(ValueError, "load extent"):
            check(self.path)

    def test_rejects_stale_receipt(self):
        self.write_link()
        path = self.path / "candidate-receipt.json"
        receipt = json.loads(path.read_bytes())
        receipt["static_ram_end"] += 4
        path.write_text(json.dumps(receipt), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "static_ram_end"):
            check(self.path)
