"""Check startup selection with generated files and a synthetic identity."""

from contextlib import redirect_stdout
from dataclasses import replace
import hashlib
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from installer import __main__, core, game_cartridge, inputs


class StartupBinaryTests(unittest.TestCase):
    def test_selected_path_and_default_check_the_same_identity(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            selected = root / "custom directory" / "startup.bin"
            default = root / "assets-local" / "32x-startup.bin"
            source = bytes(game_cartridge.STARTUP_BYTES)
            for path in (selected, default):
                path.parent.mkdir()
                path.write_bytes(source)
            with (patch.object(game_cartridge, "ROOT", root),
                  patch.object(game_cartridge, "STARTUP_SHA256", hashlib.sha256(source).hexdigest())):
                self.assertEqual(game_cartridge.startup_input(str(selected)), selected)
                self.assertEqual(game_cartridge.startup_input(), default)
                selected.write_bytes(b"a" * len(source))
                with self.assertRaisesRegex(inputs.InputError, "SHA-256"):
                    game_cartridge.startup_input(selected)
                selected.write_bytes(b"short")
                with self.assertRaisesRegex(inputs.InputError, "regular file"):
                    game_cartridge.startup_input(selected)
                with self.assertRaisesRegex(inputs.InputError, "readable"):
                    game_cartridge.startup_input(root / "missing.bin")

    def test_plan_rejects_blank_startup_path(self):
        plan = core.Plan("source1", "source2", "output")
        self.assertEqual(core.validate_plan(plan).status, core.Status.OK)
        self.assertEqual(core.validate_plan(replace(plan, startup_binary=" ")).status,
                         core.Status.INVALID_ARGUMENT)

    def test_cli_forwards_startup_path_without_building(self):
        path = "local files/startup.bin"
        argv = ["installer", "--xbox-input", "source1", "--pc-input", "source2",
                "--output", "output", "--startup-binary", path]
        result = core.Result(core.Status.OK, "mock", "mock")
        with (patch("sys.argv", argv),
              patch.object(__main__, "prepare_game", return_value=result) as prepare,
              redirect_stdout(StringIO())):
            self.assertEqual(__main__.main(), 0)
        self.assertEqual(prepare.call_args.args[0].startup_binary, path)


if __name__ == "__main__":
    unittest.main()
