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

    def test_extended_world_shader_samplers_swat_sgla_sotr_schi_scex(self):
        from types import SimpleNamespace

        bitmaps_by_datum = {
            1: image(1, 1, (200, 200, 200, 255)),
            2: image(1, 1, (255, 255, 255, 128)),
            3: image(1, 1, (100, 100, 100, 255)),
            4: image(1, 1, (0, 0, 0, 200)),  # alpha-only mask for alpha_replicate
            5: image(1, 1, (120, 180, 240, 255)),
        }
        decode = lambda datum, page: bitmaps_by_datum[datum]

        # swat: base map tinted by perpendicular/parallel water tint colors
        swat = SimpleNamespace(group="swat", fields=(
            {"name": "base map", "dependency": {"datum": 1}},
            {"name": "view perpendicular tint color", "values": (0.2, 0.5, 1.0)},
            {"name": "view parallel tint color", "values": (0.2, 0.5, 1.0)},
        ))
        fn, self_lit, alpha_mask = texturebake._build_shader_sampler(swat, decode)
        self.assertFalse(self_lit)
        self.assertFalse(alpha_mask)
        self.assertEqual(fn(0.5, 0.5), (40, 100, 200, 255))

        # sgla: diffuse RGB blended with background tint color by diffuse alpha
        sgla = SimpleNamespace(group="sgla", fields=(
            {"name": "diffuse map", "dependency": {"datum": 2}},
            {"name": "diffuse map scale", "values": (1.0,)},
            {"name": "background tint color", "values": (0.0, 0.5, 1.0)},
            {"name": "tint color", "values": (0.0, 0.0, 0.0)},
            {"name": "perpendicular tint color", "values": (0.0, 0.0, 0.0)},
        ))
        fn, self_lit, alpha_mask = texturebake._build_shader_sampler(sgla, decode)
        self.assertFalse(self_lit)
        self.assertFalse(alpha_mask)
        r, g, b, a = fn(0.5, 0.5)
        self.assertEqual(a, 255)
        self.assertGreater(b, g)
        self.assertGreater(g, r)

        # sotr: additive light panel tinted by tint color, self-lit
        sotr = SimpleNamespace(group="sotr", fields=(
            {"name": "framebuffer blend function", "values": (3,)},
            {"name": "tint color", "values": (1.0, 0.5, 0.0)},
            {"name": "color of emitted light", "values": (0.0, 0.0, 0.0)},
            {"name": "maps", "records": ((
                {"name": "map", "dependency": {"datum": 1}},
                {"name": "map u scale", "values": (1.0,)},
                {"name": "map v scale", "values": (1.0,)},
                {"name": "map u offset", "values": (0.0,)},
                {"name": "map v offset", "values": (0.0,)},
                {"name": "flags", "values": (0,)},
            ),)},
        ))
        fn, self_lit, alpha_mask = texturebake._build_shader_sampler(sotr, decode)
        self.assertTrue(self_lit)
        self.assertTrue(alpha_mask)
        self.assertEqual(fn(0.5, 0.5), (200, 100, 0, 255))
        # Dark background texels on additive shaders stay transparent (a=0) instead of solid black walls.
        sotr_dark = SimpleNamespace(group="sotr", fields=(
            {"name": "framebuffer blend function", "values": (3,)},
            {"name": "tint color", "values": (0.0, 0.0, 0.0)},
            {"name": "color of emitted light", "values": (0.0, 0.0, 0.0)},
            {"name": "maps", "records": ((
                {"name": "map", "dependency": {"datum": 4}},
                {"name": "map u scale", "values": (1.0,)},
                {"name": "map v scale", "values": (1.0,)},
                {"name": "map u offset", "values": (0.0,)},
                {"name": "map v offset", "values": (0.0,)},
                {"name": "flags", "values": (0,)},
            ),)},
        ))
        fn_d, sl_d, am_d = texturebake._build_shader_sampler(sotr_dark, decode)
        self.assertTrue(sl_d and am_d)
        self.assertEqual(fn_d(0.5, 0.5), (0, 0, 0, 0))
        uv = ((0.5, 0.5),) * 3
        raw_d, _ = texturebake.triangle_patch_sampler(fn_d, uv, (), 16, alpha_mask=am_d, self_lit=sl_d)
        self.assertTrue(all(a == 0 for a in raw_d[3::4]))

        # scex: multi-stage waterfall with alpha_replicate stage 0 + multiply stage 1
        scex = SimpleNamespace(group="scex", fields=(
            {"name": "framebuffer blend function", "values": (0,)},
            {"name": "tint color", "values": (0.0, 0.0, 0.0)},
            {"name": "color of emitted light", "values": (0.0, 0.0, 0.0)},
            {"name": "maps 4 stage", "records": (
                (
                    {"name": "map", "dependency": {"datum": 4}},
                    {"name": "map u scale", "values": (1.0,)},
                    {"name": "map v scale", "values": (1.0,)},
                    {"name": "map u offset", "values": (0.0,)},
                    {"name": "map v offset", "values": (0.0,)},
                    {"name": "color function", "values": (2,)},
                    {"name": "alpha function", "values": (2,)},
                    {"name": "flags", "values": (2,)},  # alpha replicate
                ),
                (
                    {"name": "map", "dependency": {"datum": 5}},
                    {"name": "map u scale", "values": (1.0,)},
                    {"name": "map v scale", "values": (1.0,)},
                    {"name": "map u offset", "values": (0.0,)},
                    {"name": "map v offset", "values": (0.0,)},
                    {"name": "color function", "values": (0,)},
                    {"name": "alpha function", "values": (0,)},
                    {"name": "flags", "values": (0,)},
                ),
            )},
        ))
        fn, self_lit, alpha_mask = texturebake._build_shader_sampler(scex, decode)
        self.assertFalse(self_lit)
        self.assertTrue(alpha_mask)
        uv = ((0.5, 0.5),) * 3
        raw, baked = texturebake.triangle_patch_sampler(fn, uv, (), 16, alpha_mask=alpha_mask, self_lit=self_lit)
        self.assertEqual(len(raw), 16 * 16 * 4)
        self.assertEqual(raw, baked)
        self.assertEqual(raw[3], 255)
        self.assertGreater(raw[2], raw[0])

    def test_neutral_world_faces_omits_zero_rgb_and_unbound_additive_only(self):
        from types import SimpleNamespace
        from unittest import mock
        from installer import game_sky, teleporter_materials

        def make_shader(datum, group, blend, map_datum):
            maps = ([{"name": "map", "dependency": {"group": "bitm" if map_datum != texturebake.MISSING else None,
                                                    "datum": map_datum}}],)
            return SimpleNamespace(
                datum=datum, group=group, path=f"test/{datum}", source_records_sha256="0" * 64,
                fields=(
                    {"name": "framebuffer blend function", "values": (blend,)},
                    {"name": "extra layers", "records": ()},
                    {"name": "lens flare", "dependency": {"group": None, "datum": texturebake.MISSING}},
                    {"name": "maps", "records": maps},
                    {"name": "stages", "records": ()},
                ),
            )

        shaders = {
            10: make_shader(10, "sotr", 3, 100),  # zero-RGB additive -> neutral
            11: make_shader(11, "schi", 3, texturebake.MISSING),  # unbound additive -> neutral
            12: make_shader(12, "sotr", 3, 101),  # visible additive -> NOT neutral
            13: make_shader(13, "schi", 0, 100),  # alpha blend (not additive) -> NOT neutral
        }
        bsp = SimpleNamespace(materials=(
            SimpleNamespace(shader_group="sotr", shader_datum=10, first_surface=0, surface_count=2),
            SimpleNamespace(shader_group="schi", shader_datum=11, first_surface=2, surface_count=3),
            SimpleNamespace(shader_group="sotr", shader_datum=12, first_surface=5, surface_count=2),
            SimpleNamespace(shader_group="schi", shader_datum=13, first_surface=7, surface_count=1),
        ))
        planes = {
            100: {"rgba": bytes((0, 0, 0, 255)) * 4, "rgba_sha256": "a" * 64},
            101: {"rgba": bytes((255, 200, 100, 255)) * 4, "rgba_sha256": "b" * 64},
        }
        rec100, rec101 = SimpleNamespace(index=0, mipmaps=0), SimpleNamespace(index=1, mipmaps=0)
        with mock.patch("installer.materials.read_shader", side_effect=lambda d, datum, s, c: shaders[datum]), \
             mock.patch("installer.bitmaps.records", side_effect=lambda d, datum, s, c: (rec100 if datum == 100 else rec101,)), \
             mock.patch("installer.bitmaps.decode_plane", side_effect=lambda d, r, l, e, c: planes[100 if r is rec100 else 101]):
            records, neutral = teleporter_materials.find_neutral_world_faces(None, bsp, None, None)
        self.assertEqual(neutral, frozenset((0, 1, 2, 3, 4)))
        self.assertEqual(len(records), 2)

        # Multi-sky maps pick the primary non-None sky tag cleanly instead of rejecting len(tags) > 1.
        sky0 = SimpleNamespace(datum=77, path="sky/primary")
        sky1 = SimpleNamespace(datum=78, path="sky/secondary")
        sky_tag = SimpleNamespace(datum=77, path="sky/primary", source_records_sha256="c" * 64,
                                  fields=({"name": "model", "dependency": {"group": None, "datum": texturebake.MISSING}},))
        with mock.patch("installer.game_sky._sky_tags", return_value=(sky0, sky1)), \
             mock.patch("installer.tagrecords.read_tag", return_value=sky_tag):
            packet, receipt = game_sky.bake_sky(None, None, None, (0,), lambda: False)
        self.assertIsNone(packet)
        self.assertEqual(receipt["reason"], "Source sky has no visual model")
        self.assertEqual(receipt["selected_sky_index"], 0)
        self.assertEqual(receipt["skies"], ["sky/primary", "sky/secondary"])

    def test_xbox_dxt_subblock_zero_rgb_classified_neutral(self):
        from types import SimpleNamespace
        from unittest import mock
        from installer import teleporter_materials

        def make_dxt1_rec(offset, mipmaps=2):
            return bitmaps.BitmapRecord(
                datum=42, index=0, width=4, height=4, depth=1, type=0,
                format=14, flags=0, registration=(0, 0),
                mipmaps=mipmaps, offset=offset, bytes=24,
            )

        # 4x4 mip (8B) + 2x2 mip (8B) + 1x1 mip (8B), all zero RGB endpoints at offset 2048.
        data_zero = bytearray(2048 + 24)
        doc_zero = SimpleNamespace(
            observation=SimpleNamespace(header={"version": 5}),
            data=bytes(data_zero),
        )
        # Non-zero color0 endpoint in 2x2 sub-block (offset 2048 + 8) must reject neutrality.
        data_lit = bytearray(data_zero)
        data_lit[2048 + 8:2048 + 10] = b"\xff\xff"
        doc_lit = SimpleNamespace(
            observation=SimpleNamespace(header={"version": 5}),
            data=bytes(data_lit),
        )
        rec = make_dxt1_rec(2048, mipmaps=2)
        plane_zero = {"rgba": bytes((0, 0, 0, 255)) * 16, "rgba_sha256": "0" * 64}

        def decode_only_4x4(doc, r, level, ext, cancel):
            if level > 0:
                raise bitmaps.BitmapUnsupported("Xbox DXT mip smaller than 4x4")
            return plane_zero

        with mock.patch("installer.bitmaps.records", return_value=(rec,)), \
             mock.patch("installer.bitmaps.decode_plane", side_effect=decode_only_4x4):
            digests_zero = teleporter_materials._all_zero_rgb_mips(doc_zero, 42, None, None, {}, lambda: False)
            digests_lit = teleporter_materials._all_zero_rgb_mips(doc_lit, 42, None, None, {}, lambda: False)
        self.assertEqual(digests_zero, ("0" * 64,))
        self.assertEqual(digests_lit, ())


if __name__ == '__main__':
    unittest.main()
