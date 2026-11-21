from pathlib import Path
import hashlib
import json
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
from installer import banshee_bake, inputs


class BansheeBakeTests(unittest.TestCase):
    def test_pinned_sheet_rebases_crop_and_rejects_tampering(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            image = Image.new("RGBA", (8, 8))
            image.paste((100, 0, 80, 255), (1, 2, 4, 6))
            image.putpixel((1, 2), (0, 200, 80, 255))
            sheet = folder / banshee_bake.IMAGE_NAME
            image.save(sheet)
            digest = hashlib.sha256(sheet.read_bytes()).hexdigest()
            manifest = {"sheets": {sheet.name: {"sha256": digest, "width": 8, "height": 8}},
                        "source_geometry_sha256": "0" * 64, "cells": [
                            {"x": 0, "y": 0, "w": 8, "h": 8, "anchor": [4, 4],
                             "yaw": yaw, "pitch": pitch, "px_per_wu": 4}
                            for yaw in range(0, 360, 45) for pitch in (0, -15, 15)]}
            data = json.dumps(manifest).encode()
            (folder / "banshee_near.json").write_bytes(data)
            with patch.object(banshee_bake, "MANIFEST_SHA256", hashlib.sha256(data).hexdigest()):
                frames, receipt = banshee_bake.load(directory, banshee_bake.CACHE_PINS, lambda: False)
                self.assertEqual([frame.angle for frame in frames], list(range(24)))
                self.assertEqual((frames[0].width, frames[0].height), (3, 4))
                self.assertEqual(frames[0].dimensions, (49152, 65536, 24576, 0))
                self.assertEqual(frames[0].rgba[8:12], bytes((0, 200, 80, 255)))
                self.assertEqual(receipt["sheet_sha256"], digest)
                sheet.write_bytes(b"changed")
                with self.assertRaisesRegex(inputs.InputError, "sheet differs"):
                    banshee_bake.load(directory, banshee_bake.CACHE_PINS, lambda: False)

    def test_unmatched_owned_inputs_fail_before_loading_any_bake(self):
        with self.assertRaisesRegex(inputs.InputError, "verified PC"):
            banshee_bake.load("unused", {}, lambda: False)
