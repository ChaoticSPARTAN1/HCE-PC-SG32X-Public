"""Chart sampling and indexing preserve opaque geometry and explicit quality error."""
import unittest

from installer import bitmaps, inputs, texturebake


def image(width, height, rgba):
    return {"width": width, "height": height, "rgba": bytes(rgba)}


class TextureBakeTests(unittest.TestCase):
    def test_repeat_clamp_and_texel_center_sampling(self):
        source = image(2, 1, (255, 0, 0, 255, 0, 255, 0, 255))
        self.assertEqual(texturebake.sample_rgba(source, .25, .5), (255, 0, 0, 255))
        self.assertEqual(texturebake.sample_rgba(source, -.25, .5), (0, 255, 0, 255))
        self.assertEqual(texturebake.sample_rgba(source, -100., .5, clamp=True), (255, 0, 0, 255))
        self.assertEqual(texturebake.sample_rgba(source, .5, .5), (128, 128, 0, 255))

    def test_static_light_bake_has_no_implicit_brightness_or_gamma_lift(self):
        source = image(1, 1, (200, 100, 50, 0))
        light = image(1, 1, (128, 255, 0, 255))
        uv = ((.5, .5),) * 3
        base, baked = texturebake.triangle_patch(source, uv, uv, 16, light)
        self.assertEqual(base, bytes((200, 100, 50, 255)) * 256)
        self.assertEqual(baked, bytes((100, 100, 0, 255)) * 256)

    def test_source_emission_only_lights_baked_opaque_texels(self):
        fields = {"map": {"dependency": {"datum": 8}}}
        fields.update({key: {"values": values} for key, values in {
            "primary on color": (1, .5, 0), "primary off color": (0, 0, 0),
            "secondary on color": (0, 0, 0), "secondary off color": (0, .5, 1),
            "plasma on color": (0, 0, 0), "plasma off color": (0, 0, 0),
            "primary animation function": (0,), "secondary animation function": (1,),
            "u animation function": (0,), "u animation scale": (.5,),
            "v animation function": (1,), "v animation scale": (.5,),
            "self illumination flags": (1,), "map scale": (.5,),
        }.items()})
        bitmap = image(2, 1, (255, 255, 255, 255, 80, 128, 255, 255))
        bindings = []

        def decode(datum, page):
            bindings.append((datum, page))
            return bitmap

        emission = texturebake.environment_emission(fields, decode)
        uv = ((.8, .5),) * 3
        base = image(1, 1, (200, 100, 50, 255))
        light = image(1, 1, (48, 240, 0, 255))
        raw, baked = texturebake.triangle_patch(base, uv, uv, 16, light, emission=emission)
        self.assertEqual(bindings, [(8, 0)])
        self.assertEqual(raw, bytes((200, 100, 50, 255)) * 256)
        self.assertEqual(baked, bytes((100, 100, 25, 255)) * 256)

        alpha = image(1, 1, (255, 255, 255, 0))
        raw, baked = texturebake.triangle_patch(base, uv, uv, 16, light,
                                                alpha_image=alpha, alpha_uv=uv, emission=emission)
        self.assertEqual(raw, bytes((200, 100, 50, 0)) * 256)
        self.assertEqual(baked, bytes((38, 94, 0, 0)) * 256)

        fields["plasma on color"]["values"] = (1, 1, 1)
        with self.assertRaisesRegex(bitmaps.BitmapUnsupported, "plasma"):
            texturebake.environment_emission(fields, decode)
        self.assertEqual(bindings, [(8, 0)])

    def test_chart_edges_remain_filled_and_source_faces_are_not_dropped(self):
        patch = bytes((0, 0, 0, 255)) * 256
        faces = ({"source_face": 0, "base_rgba": patch, "baked_rgba": patch},
                 {"source_face": 1, "unsupported_reason": "water path unfinished"})
        result = texturebake.index_patches(faces, (0, 0x7fff), 16, 8)
        self.assertEqual(len(result.face_records), 2)
        self.assertEqual(result.face_records[1]['base_offset'], texturebake.MISSING)
        self.assertEqual(result.palette_rgb555[result.face_records[0]['flat_index']], 0)
        self.assertTrue(all(value != 0 for value in result.patch_bytes))
        self.assertEqual(len(result.patch_bytes), 512)
        self.assertEqual(result.quality['palette_rgb8_rmse'], 0.)

    def test_alpha_mask_uses_bound_bump_alpha_instead_of_base_alpha(self):
        base = image(1, 1, (200, 100, 50, 255))
        bump = image(1, 1, (128, 128, 255, 0))
        uv = ((.5, .5),) * 3
        raw, _ = texturebake.triangle_patch(base, uv, (), 16, alpha_image=bump, alpha_uv=uv)
        result = texturebake.index_patches(({'source_face': 0, 'base_rgba': raw},), (1,), 16)
        self.assertEqual(result.face_records[0]['flags'], 1)
        self.assertEqual(result.patch_bytes, bytes(256))
        base = image(1, 1, (200, 100, 50, 0))
        bump = image(1, 1, (128, 128, 255, 128))
        raw, _ = texturebake.triangle_patch(base, uv, (), 16, alpha_image=bump, alpha_uv=uv)
        self.assertTrue(all(alpha == 255 for alpha in raw[3::4]))

    def test_palette_preserves_exact_flat_words_and_is_deterministic(self):
        patch = bytes((200, 40, 100, 255, 20, 250, 15, 255)) * 128
        faces = ({"source_face": 0, "base_rgba": patch},)
        first = texturebake.index_patches(faces, (0x4210,), 16, 8)
        second = texturebake.index_patches(faces, (0x4210,), 16, 8)
        self.assertEqual(first, second)
        self.assertLessEqual(len(first.palette_rgb555), 8)
        self.assertEqual(first.palette_rgb555[first.face_records[0]['flat_index']], 0x4210)

    def test_invalid_identity_palette_budget_and_cancellation(self):
        with self.assertRaises(inputs.InputError):
            texturebake.index_patches(({"source_face": 1},), (0,), 16)
        with self.assertRaises(inputs.InputError):
            texturebake.index_patches(({"source_face": 0}, {"source_face": 1}), (0, 1), 16, 2)
        with self.assertRaises(inputs.InputCancelled):
            texturebake.index_patches(({"source_face": 0},), (0,), 16, cancelled=lambda: True)


if __name__ == '__main__':
    unittest.main()
