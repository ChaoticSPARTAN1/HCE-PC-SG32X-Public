"""Exercise the badge decoder's limits with ordinary generated images."""

import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

from installer import inputs, title_badge


class TitleBadgeTests(unittest.TestCase):
    def test_static_png_converts_and_records_its_digest(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "badge.png"
            Image.new("RGBA", (16, 8), (75, 30, 20, 255)).save(path)
            packet, receipt = title_badge.bake(path)
            self.assertEqual(packet[:8], b"TBD1\x00\x60\x00\x2c")
            self.assertEqual(receipt["source_sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
            self.assertEqual(receipt["sha256"], hashlib.sha256(packet).hexdigest())

    def test_rejects_unsupported_inputs_before_opening_them(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "badge.png"
            Image.new("RGB", (16, 8), "red").save(path)
            truncated = path.read_bytes()[:-1]
            for source, message in (
                ("oversized", "dimensions"),
                ("animated", "static"),
                ("truncated", "readable PNG"),
            ):
                with self.subTest(source=source):
                    if source == "oversized":
                        Image.new("RGB", (2049, 1)).save(path)
                    elif source == "animated":
                        first = Image.new("RGB", (16, 8), "red")
                        first.save(path, save_all=True, append_images=[Image.new("RGB", first.size, "blue")])
                    else:
                        path.write_bytes(truncated)
                    with patch.object(Image, "open") as open_image:
                        with self.assertRaisesRegex(inputs.InputError, message):
                            title_badge.bake(path)
                        open_image.assert_not_called()


if __name__ == "__main__":
    unittest.main()
