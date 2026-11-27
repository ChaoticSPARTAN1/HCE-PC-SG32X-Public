import hashlib
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

from installer import game_pocket, inputs


def sha(data):
    return hashlib.sha256(data).hexdigest()


class PocketHostWindowTests(unittest.TestCase):
    def setUp(self):
        self.baseline = bytes.fromhex("4e754e71")
        self.pocket = bytes.fromhex("47f900a130a04e75")
        self.rom = bytearray(0x20200)
        self.rom[0x800:0x800 + len(self.baseline)] = self.baseline
        self.rom[0x1000:0x1004] = b"SH2!"
        self.rom[0x1F200:0x1F208] = b"ColdCode"
        self.rom[0x20000:] = bytes(range(256)) * 2

    def test_preserves_every_other_byte(self):
        result = game_pocket._patch_rom(self.rom, self.baseline, self.pocket)
        self.assertEqual(result[:0x18E], self.rom[:0x18E])
        self.assertEqual(result[0x190:0x800], self.rom[0x190:0x800])
        self.assertEqual(result[0x1000:], self.rom[0x1000:])
        self.assertEqual(result[0x800:0x1000], self.pocket.ljust(0x800, b"\0"))
        checksum, = struct.unpack_from(">H", result, 0x18E)
        self.assertEqual(checksum, sum(value for (value,) in struct.iter_unpack(">H", result[512:])) & 0xFFFF)

    def test_refuses_modified_baseline_or_occupied_padding(self):
        with self.assertRaisesRegex(inputs.InputError, "baseline host differs"):
            game_pocket._patch_rom(self.rom, self.baseline[::-1], self.pocket)
        self.rom[0xFFF] = 42
        with self.assertRaisesRegex(inputs.InputError, "occupied bytes"):
            game_pocket._patch_rom(self.rom, self.baseline, self.pocket)

    def test_refuses_oversized_host_or_wrong_interface(self):
        with self.assertRaisesRegex(inputs.InputError, "0x800-byte cartridge window"):
            game_pocket._patch_rom(self.rom, self.baseline, self.pocket.ljust(0x801, b"\0"))
        with self.assertRaisesRegex(inputs.InputError, "Pocket stream registers"):
            game_pocket._patch_rom(self.rom, self.baseline, self.pocket + game_pocket.EVERDRIVE_REGISTERS)


class PocketLinkTests(unittest.TestCase):
    def test_pinned_tools_rebuild_a_synthetic_launcher_host(self):
        tools = game_pocket.ROOT / "tools-local/sgdk/bin"
        if any(not (tools / name).is_file() for name in ("as.exe", "ld.exe")):
            self.skipTest("The pinned 68000 toolchain is a local build dependency")
        with TemporaryDirectory() as folder:
            root = Path(folder)
            snapshot = root / "source"
            sources = {}
            for name in (*game_pocket.INCLUDES, game_pocket.ADAPTER):
                path = snapshot / name
                path.parent.mkdir(parents=True, exist_ok=True)
                data = ((game_pocket.ROOT / name).read_bytes() if name == game_pocket.ADAPTER
                        else b"        .word 0x4e71\n")
                path.write_bytes(data)
                sources[name] = sha(data)
                if name != game_pocket.ADAPTER:
                    (root / path.name).write_bytes(data)

            host_source = (
                b"        .text\n        .global entry\nentry:\n        rts\n"
                b'        .include "pad_service.s"\n        .include "bank_host.s"\n'
                b'        .include "map_host.s"\n'
            )
            (root / "banked-host.s").write_bytes(host_source)
            baseline = game_pocket._assemble("banked-host", root, tools, lambda: False)
            (root / "host.bin").write_bytes(baseline)
            original = bytearray(0x20200)
            original[0x800:0x800 + len(baseline)] = baseline
            original[0x1000:0x1004] = b"SH2!"
            original[0x1F200:0x1F208] = b"ColdCode"
            original[0x20000:] = bytes(range(256)) * 2
            rom = root / "baseline.32x"
            rom.write_bytes(original)
            receipt = {"rom": rom.name, "sha256": sha(original), "bytes": len(original),
                       "sources": sources, "host_source_sha256": sha(host_source)}

            work = root / "pocket"
            result, metadata = game_pocket.link(rom, receipt, work)
            output = result.read_bytes()
            self.assertEqual(metadata["base_rom_sha256"], sha(original))
            self.assertEqual(metadata["sha256"], sha(output))
            self.assertEqual(output[0x1000:], original[0x1000:])
            self.assertEqual(rom.read_bytes(), original)
            self.assertEqual(json.loads((work / "candidate-receipt.json").read_bytes()), metadata)
            older_sources = dict(sources)
            del older_sources[game_pocket.ADAPTER]
            older_receipt = {**receipt, "sources": older_sources}
            with self.assertRaisesRegex(inputs.InputError, "no pinned Pocket transport"):
                game_pocket.link(rom, older_receipt, root / "missing_adapter")
            older, older_metadata = game_pocket.link(
                rom, older_receipt, root / "archived",
                adapter_source=game_pocket.ROOT / game_pocket.ADAPTER,
            )
            self.assertEqual(older.read_bytes(), output)
            self.assertEqual(older_metadata, metadata)
            with self.assertRaisesRegex(inputs.InputError, "fresh Pocket launcher output"):
                game_pocket.link(rom, receipt, work)
            with self.assertRaisesRegex(inputs.InputError, "expected hash"):
                game_pocket.link(rom, {**receipt, "host_source_sha256": "0" * 64}, root / "bad")
            self.assertFalse((root / "bad").exists())


if __name__ == "__main__":
    unittest.main()
