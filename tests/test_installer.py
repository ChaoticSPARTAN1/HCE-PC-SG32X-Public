"""Contract tests use synthetic identifiers; no owned media is read."""
import ast
import json
from pathlib import Path
import unittest
from installer import core

ROOT = Path(__file__).resolve().parents[1]

class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.plan = core.Plan("owned-xbox", "owned-pc", "private-output")

    def test_default_scope(self):
        self.assertEqual(core.validate_plan(self.plan).status, core.Status.OK)
        self.assertEqual(self.plan.maps, tuple(range(19)))

    def test_invalid_shape(self):
        for maps in ((), (19,), (-1,), (True,), (0, 0), [0]):
            self.assertEqual(core.validate_plan(core.Plan("x", "p", "o", maps)).status,
                             core.Status.INVALID_ARGUMENT)
        for p in (None, core.Plan("", "p", "o"), core.Plan("x", " ", "o")):
            self.assertEqual(core.validate_plan(p).status, core.Status.INVALID_ARGUMENT)

    def test_subset_is_explicit_diagnostic(self):
        self.assertEqual(core.validate_plan(core.Plan("x", "p", "o", (0,))).status,
                         core.Status.INVALID_ARGUMENT)
        self.assertEqual(core.validate_plan(core.Plan("x", "p", "o", (0,), True)).status,
                         core.Status.OK)

    def test_physical_cd_deferred(self):
        self.assertEqual(core.validate_plan(core.Plan("x", "p", "o", physical_cd=True)).status,
                         core.Status.NOT_IMPLEMENTED)

    def test_pipeline_fail_closed(self):
        result = core.run_pipeline(self.plan, core.Cancellation())
        self.assertEqual(result.status, core.Status.INPUT_ERROR)
        self.assertEqual(result.stage, "preflight")
        self.assertFalse((ROOT / "private-output").exists())

    def test_cancel_before_start(self):
        token = core.Cancellation()
        self.assertFalse(token.is_cancelled())
        token.cancel()
        self.assertEqual(core.run_pipeline(self.plan, token).status, core.Status.CANCELLED)

    def test_all_stage_stubs_and_cancellation(self):
        manifest = json.loads((ROOT / "scaffold-manifest.json").read_text())
        context = core.StageContext(self.plan)
        for item in manifest["functions"]:
            if item["domain"] == "installer" and item["status"] == "NOT_IMPLEMENTED":
                fn = getattr(core, item["function"])
                token = core.Cancellation()
                self.assertEqual(fn(context, token).status, core.Status.NOT_IMPLEMENTED)
                token.cancel()
                self.assertEqual(fn(context, token).status, core.Status.CANCELLED)

    def test_key_order_and_invalidation(self):
        d, t, r = "a" * 64, "b" * 64, "c" * 64
        key = core.dag_key((d,), t, r, {"maps": [0, 1], "seed": 0})
        self.assertEqual(key, core.dag_key((d,), t, r, {"seed": 0, "maps": [0, 1]}))
        for args in ((("d" * 64,), t, r, {"maps": [0, 1], "seed": 0}),
                     ((d,), "e" * 64, r, {"maps": [0, 1], "seed": 0}),
                     ((d,), t, "f" * 64, {"maps": [0, 1], "seed": 0}),
                     ((d,), t, r, {"maps": [0, 1], "seed": 1})):
            self.assertNotEqual(key, core.dag_key(*args))

    def test_key_rejects_bad_digest_and_nan(self):
        for d in ("short", "A" * 64, "z" * 64):
            with self.assertRaises(ValueError):
                core.dag_key((d,), "b" * 64, "c" * 64, {})
        with self.assertRaises(ValueError):
            core.dag_key(("a" * 64,), "b" * 64, "c" * 64, {"x": float("nan")})

    def test_gui_and_cli_parse_without_launch(self):
        for name in ("gui.py", "__main__.py"):
            ast.parse((ROOT / "installer" / name).read_text())

if __name__ == "__main__":
    unittest.main()
