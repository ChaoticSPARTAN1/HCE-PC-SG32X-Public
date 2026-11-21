"""Source hierarchy keeps every triangle and rounds bounds outwards."""
from dataclasses import replace
import struct
import unittest

from installer import inputs, layouts, spatial, world
from test_world import geometry_fixture


def fixture(schemas):
    bsp = world.decode_geometry(geometry_fixture(5, schemas), schemas)[0]
    positions = tuple((x + i * 2.1, y - i * 1.7, .000001 * i)
                      for i in range(12) for x, y in ((0., 0.), (1., 0.), (0., 1.)))
    triangles = tuple((i * 3, i * 3 + 1, i * 3 + 2) for i in range(12))
    material = replace(bsp.materials[0], positions=positions, surface_count=12)
    return replace(bsp, materials=(material,), surfaces=triangles)


def world_packet(bsp):
    vertices = bsp.materials[0].positions
    vertex_data = b''.join(struct.pack('>7i', *(round(v * 65536) for v in point), 0, 0, 0, 0)
                           for point in vertices)
    face_offset = 64 + len(vertex_data)
    face_data = b''.join(struct.pack('>4I', *face, 0) for face in bsp.surfaces)
    camera_offset = face_offset + len(face_data)
    palette_offset = camera_offset + 96
    total = palette_offset + 2
    header = struct.pack('>16I', 0x574c4435, 1, total, len(vertices), len(bsp.surfaces), 2, 1,
                         64, face_offset, camera_offset, palette_offset, 256, 65536, 65536, 0, 0)
    return header + vertex_data + face_data + bytes(98)


class SpatialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schemas = layouts.LayoutCatalog()

    def test_every_face_is_present_once_and_all_leaf_bounds_are_conservative(self):
        bsp = fixture(self.schemas)
        tree = spatial.build_bvh(bsp, 2)
        self.assertEqual(sorted(tree.face_indices), list(range(12)))
        for node in tree.nodes:
            if not node.second & spatial.LEAF:continue
            count = node.second & ~spatial.LEAF
            self.assertLessEqual(count, 2)
            for face in tree.face_indices[node.first:node.first + count]:
                for vertex in bsp.surfaces[face]:
                    point = bsp.materials[0].positions[vertex]
                    for axis in range(3):
                        self.assertLessEqual(node.minimum[axis] / 65536, point[axis])
                        self.assertGreaterEqual(node.maximum[axis] / 65536, point[axis])

    def test_internal_bounds_enclose_children_and_binary_is_deterministic(self):
        bsp = fixture(self.schemas)
        tree = spatial.build_bvh(bsp, 2)
        self.assertEqual(tree.binary(), spatial.build_bvh(bsp, 2).binary())
        raw = tree.binary()
        header = struct.unpack_from('>16I', raw)
        self.assertEqual(header[:4], (0x42564831, 1, len(raw), 12))
        self.assertLessEqual(tree.max_depth, 32)
        for node in tree.nodes:
            if node.second & spatial.LEAF:continue
            for child in (tree.nodes[node.first], tree.nodes[node.second]):
                self.assertTrue(all(a <= b for a, b in zip(node.minimum, child.minimum)))
                self.assertTrue(all(a >= b for a, b in zip(node.maximum, child.maximum)))

    def test_degenerate_centroids_still_balance_without_dropping_faces(self):
        bsp = fixture(self.schemas)
        bsp = replace(bsp, surfaces=((0, 0, 0),) * 12)
        tree = spatial.build_bvh(bsp, 1)
        self.assertEqual(len(tree.face_indices), 12)
        self.assertLessEqual(tree.max_depth, 5)

    def test_invalid_missing_and_duplicate_materials_and_cancellation(self):
        bsp = fixture(self.schemas)
        for invalid in (replace(bsp, materials=()), replace(bsp, materials=bsp.materials * 2)):
            with self.assertRaises(inputs.InputError):spatial.build_bvh(invalid)
        with self.assertRaises(inputs.InputCancelled):spatial.build_bvh(bsp, cancelled=lambda: True)
        with self.assertRaises(inputs.InputError):spatial.build_bvh(bsp, 0)

    def test_target_hierarchy_indexes_every_quantized_face(self):
        bsp = fixture(self.schemas)
        bsp = replace(bsp, surfaces=((0, 0, 0),) + bsp.surfaces[1:])
        packet = world_packet(bsp)
        tree = spatial.build_world_bvh(packet)
        self.assertEqual(tree.binary(), spatial.build_world_bvh(packet).binary())
        self.assertEqual(sorted(tree.face_indices), list(range(len(bsp.surfaces))))
        for node in tree.nodes:
            if not node.second & spatial.LEAF:
                continue
            count = node.second & ~spatial.LEAF
            self.assertLessEqual(count, 8)
            for face in tree.face_indices[node.first:node.first + count]:
                for vertex in bsp.surfaces[face]:
                    point = bsp.materials[0].positions[vertex]
                    for axis in range(3):
                        coordinate = round(point[axis] * 65536)
                        self.assertLessEqual(node.minimum[axis], coordinate)
                        self.assertGreaterEqual(node.maximum[axis], coordinate)

    def test_target_hierarchy_rejects_invalid_face_indices_and_checks_cancel(self):
        packet = bytearray(world_packet(fixture(self.schemas)))
        face_offset, = struct.unpack_from('>I', packet, 32)
        struct.pack_into('>I', packet, face_offset, 0xffffffff)
        with self.assertRaises(inputs.InputError):
            spatial.build_world_bvh(packet)
        with self.assertRaises(inputs.InputError):
            spatial.build_world_bvh(packet[:-1])
        with self.assertRaises(inputs.InputCancelled):
            spatial.build_world_bvh(packet, cancelled=lambda: True)


if __name__ == '__main__':
    unittest.main()
