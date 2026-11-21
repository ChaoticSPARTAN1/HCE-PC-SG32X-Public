"""Source-independent BSP fixtures exercise both supported vertex encodings."""
from pathlib import Path
import shutil
import struct
import tempfile
import unittest

from installer import cache, inputs, layouts, world

ROOT = Path(__file__).resolve().parents[1]


def geometry_fixture(version, schemas):
    data = bytearray(16384)
    tag_base, bsp_base, bsp_file, root = cache.BASES[version], 0x50000000, 2048, 0x50000020
    scenario_address = tag_base + 128
    scenario = schemas.layout("Scenario")
    struct.pack_into("<iI", data, 12288 + 128 + scenario.field("structure bsps").offset,
                     1, tag_base + 1800)
    struct.pack_into("<3I", data, 12288 + 1800, bsp_file, 8192, bsp_base)
    struct.pack_into("<I", data, 12288 + 1800 + 28, 1)
    struct.pack_into("<I", data, bsp_file, root)

    def put(address, fmt, *values):
        struct.pack_into(fmt, data, bsp_file + address - bsp_base, *values)

    bsp = schemas.layout("ScenarioStructureBSP")
    put(root + bsp.field("surfaces").offset, "<iI", 1, bsp_base + 1024)
    put(bsp_base + 1024, "<3H", 0, 1, 2)
    put(root + bsp.field("lightmaps").offset, "<iI", 1, bsp_base + 1040)
    put(root + bsp.field("lightmaps bitmap").offset + 12, "<I", 0xFFFFFFFF)
    lightmap = schemas.layout("ScenarioStructureBSPLightmap")
    put(bsp_base + 1040 + lightmap.field("bitmap").offset, "<h", -1)
    put(bsp_base + 1040 + lightmap.field("materials").offset, "<iI", 1, bsp_base + 1100)
    material = schemas.layout("ScenarioStructureBSPMaterial")

    def mat(name, fmt, *values):
        put(bsp_base + 1100 + material.field(name).offset, fmt, *values)

    mat("shader", "<4I", 0, 0, 0, 0xFFFFFFFF)
    mat("surfaces", "<i", 0)
    mat("surface count", "<i", 1)
    mat("rendered vertices type", "<H", 1 if version == 5 else 0)
    mat("rendered vertices count", "<I", 3)
    mat("lightmap vertices count", "<I", 3)
    stride, light_stride = (32, 8) if version == 5 else (56, 20)
    mat("compressed vertices" if version == 5 else "uncompressed vertices", "<5I",
        3 * (stride + light_stride), 0, 0, bsp_base + 2048, 0)
    for index, (x, y, z) in enumerate(((0., 0., 0.), (1., 0., 0.), (0., 1., 0.))):
        address = bsp_base + 2048 + index * stride
        if version == 5:
            put(address, "<3fIII2f", x, y, z, 0x12345678, 0, 0, x, y)
            put(bsp_base + 2048 + 3 * stride + index * light_stride, "<Ihh", 0, index, index)
        else:
            put(address, "<14f", x, y, z, 0., 0., 1., 0., 1., 0., 1., 0., 0., x, y)
            put(bsp_base + 2048 + 3 * stride + index * light_stride, "<5f", 0., 0., 1., x, y)
    file = inputs.InputFile("fixture.map", Path("fixture.map"), version, "fixture", 1)
    observation = inputs.InputObservation(file, {"version": version, "tag_offset": 12288,
                                                "tag_bytes": 4096}, ())
    tags = (cache.TagEntry(0, "scnr", 0, "fixture/scenario", scenario_address, 0),
            cache.TagEntry(1, "sbsp", 1, "fixture/bsp", 0, 0))
    return cache.CacheDocument(observation, bytes(data), tag_base, 0, tags)


class WorldTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schemas = layouts.LayoutCatalog()

    def test_every_pinned_structure_size_is_consistent(self):
        structures = [name for name, value in self.schemas.definitions.items() if value["type"] == "struct"]
        self.assertEqual(len(structures), 361)
        for name in structures:
            self.assertEqual(self.schemas.layout(name).bytes, self.schemas.definitions[name]["size"])

    def test_both_encodings_preserve_geometry_winding_and_source_channels(self):
        for version in (5, 7):
            result = world.decode_geometry(geometry_fixture(version, self.schemas), self.schemas)
            self.assertEqual(len(result), 1)
            self.assertEqual(result[0].surfaces, ((0, 1, 2),))
            material = result[0].materials[0]
            self.assertEqual(material.positions, ((0., 0., 0.), (1., 0., 0.), (0., 1., 0.)))
            self.assertEqual(material.texture_uv, ((0., 0.), (1., 0.), (0., 1.)))
            self.assertEqual(len(material.lightmap_uv), 3)
            self.assertIsNone(material.shader_path)
            self.assertEqual(result[0].summary()["unreferenced_source_surfaces"], 0)
            if version == 5:
                self.assertEqual(material.source_normals[0][0], 0x12345678)

    def test_malformed_region_vertex_reference_and_nan_are_rejected(self):
        original = geometry_fixture(5, self.schemas)
        cases = ((12288 + 1800, "<I", 16380),
                 (2048 + 1024, "<H", 3),
                 (2048 + 2048, "<f", float("nan")))
        for offset, fmt, value in cases:
            data = bytearray(original.data)
            struct.pack_into(fmt, data, offset, value)
            changed = cache.CacheDocument(original.observation, bytes(data), original.tag_base,
                                          original.scenario_datum, original.tags)
            with self.assertRaises(inputs.InputError):
                world.decode_geometry(changed, self.schemas)

    def test_decoder_honors_cancellation(self):
        with self.assertRaises(inputs.InputCancelled):
            world.decode_geometry(geometry_fixture(5, self.schemas), self.schemas, lambda: True)

    def test_tampered_layout_is_rejected(self):
        parent = ROOT / "build/test-fixtures"
        parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=parent) as temporary:
            folder = Path(temporary).resolve()
            assert folder.is_relative_to(parent.resolve())
            component = folder / "component"
            shutil.copytree(layouts.COMPONENT, component)
            file = component / "src/tag/hek/definition/actor.json"
            file.write_bytes(file.read_bytes() + b" ")
            with self.assertRaises(inputs.InputError):
                layouts.LayoutCatalog(component)


if __name__ == "__main__":
    unittest.main()
