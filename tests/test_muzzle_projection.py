"""Exercise source sprite pivots and directional projection with generated pixels."""

from pathlib import Path
import unittest

from PIL import Image, ImageDraw

from installer import inputs, muzzle_fx


class MuzzleProjectionTests(unittest.TestCase):
    def setUp(self):
        self.marker = {"basis": ((1, 0, 0), (0, 1, 0), (0, 0, 1))}
        self.particle = {"relative direction vector": (0, -1, 0), "radius": (0.2, 0.2)}
        self.frame = {"source_rectangle": (128, 128, 256, 192),
                      "source_uv": (0.5, 0.5, 1.0, 0.75),
                      "source_registration_point": (0.125, 0.125)}
        self.settings = {"orientation": (0,), "minimum size": (0,)}
        self.image = Image.new("RGBA", (32, 16))
        ImageDraw.Draw(self.image).rectangle((7, 7, 8, 8), fill=(255, 128, 0, 255))

    def project(self, position=(1.0, 0.0, 0.0)):
        return muzzle_fx._project_layer(self.image, self.marker, self.particle,
                                        self.frame, self.settings, position)

    def test_registration_is_relative_to_rectangle_origin(self):
        image = self.project()
        bounds = image.getbbox()
        self.assertIsNotNone(bounds)
        center = ((bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2)
        self.assertAlmostEqual(center[0], 160, delta=2)
        self.assertAlmostEqual(center[1], 112, delta=2)

    def test_projection_preserves_off_axis_marker_position(self):
        image = self.project((1.0, 0.1, -0.1))
        left, top, right, bottom = image.getbbox()
        self.assertAlmostEqual((left + right) / 2, 160 - 0.1 * muzzle_fx.FOCAL * 4, delta=2)
        self.assertAlmostEqual((top + bottom) / 2, 112 + 0.1 * muzzle_fx.FOCAL * 4, delta=2)

    def test_parallel_sprite_tracks_direction(self):
        self.image = Image.new("RGBA", (32, 16))
        ImageDraw.Draw(self.image).rectangle((4, 6, 30, 9), fill=(255, 128, 0, 255))
        self.settings["orientation"] = (1,)
        horizontal = self.project().getbbox()
        self.particle["relative direction vector"] = (0, 0, 1)
        vertical = self.project().getbbox()
        self.assertGreater(horizontal[2] - horizontal[0], horizontal[3] - horizontal[1])
        self.assertGreater(vertical[3] - vertical[1], vertical[2] - vertical[0])

    def test_end_on_parallel_sprite_has_no_projected_area(self):
        self.settings["orientation"] = (1,)
        self.particle["relative direction vector"] = (1, 0, 0)
        self.assertIsNone(self.project())

    def test_parallel_texture_vertical_axis_uses_registered_source_direction(self):
        self.settings['orientation'] = (1,)
        self.image = Image.new('RGBA', (32, 16), (255, 0, 0, 255))
        ImageDraw.Draw(self.image).rectangle((0, 8, 31, 15), fill=(0, 0, 255, 255))
        image = self.project()
        red = image.getchannel('R').getbbox()
        blue = image.getchannel('B').getbbox()
        self.assertGreater(red[1] + red[3], blue[1] + blue[3])

    def test_behind_camera_samples_are_transparent(self):
        image = self.project((-1, 0, 0))
        self.assertTrue(image is None or image.getbbox() is None)
        self.assertTrue(image is None or image.convert('RGB').getbbox() is None)

    def test_additive_rgb_survives_zero_texture_alpha(self):
        self.image = Image.new('RGBA', (32, 16), (255, 0, 0, 0))
        ImageDraw.Draw(self.image).rectangle((16, 0, 31, 15), fill=(0, 0, 255, 255))
        image = self.project()
        self.assertTrue(any(red > 200 and alpha == 0 for red, green, blue, alpha in image.get_flattened_data()))

    def test_missing_registration_is_explicit(self):
        self.frame.pop("source_registration_point")
        with self.assertRaisesRegex(inputs.InputError, "registration"):
            self.project()

    def test_radius_animation_uses_normalized_particle_lifetime(self):
        self.image = Image.new('RGBA', (32, 16), (255, 255, 255, 255))
        self.settings['radius animation'] = (1.0, 1.8)
        sizes = []
        for age in (0.0, 0.5, 1.0):
            image = muzzle_fx._project_layer(self.image, self.marker, self.particle,
                self.frame, self.settings, (1, 0, 0), normalized_age=age)
            left, top, right, bottom = image.getbbox()
            sizes.append((right - left, bottom - top))
        self.assertAlmostEqual(sizes[1][0] / sizes[0][0], 1.4, delta=0.04)
        self.assertAlmostEqual(sizes[2][0] / sizes[0][0], 1.8, delta=0.04)
        self.assertAlmostEqual(sizes[2][1] / sizes[0][1], 1.8, delta=0.08)


if __name__ == "__main__":
    unittest.main()
