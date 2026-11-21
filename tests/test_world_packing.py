import struct
import unittest

from installer import inputs
from installer.game_maps_packets import WORLD_GROUP_FACES, compact_world, group_world, pack_world_groups


def world_packet(vertices, face, *, more_faces=()):
    faces = (face, *more_faces)
    vertices = b"".join(struct.pack(">7i", *row) for row in vertices)
    triangle = 64 + len(vertices)
    camera = triangle + len(faces) * 16
    palette = camera + 96
    header = struct.pack(">16I", 0x574C4435, 1, palette + 2, len(vertices) // 28, len(faces), 2, 1,
                         64, triangle, camera, palette, 256, 65536, 65536, 0, 0)
    face_bytes = b"".join(struct.pack(">4I", *row, 0) for row in faces)
    return header + vertices + face_bytes + bytes(range(96)) + b"\x12\x34"


class CompactWorldTests(unittest.TestCase):
    vertices = ((1, 2, 3, 4, 5, 6, 7), (1, 2, 3, 8, 9, 10, 11), (3, 2, 1, 12, 13, 14, 15))

    def test_shared_position_keeps_distinct_attributes_and_source_face_order(self):
        old = world_packet(self.vertices, (2, 1, 0))
        packed = compact_world(old)
        self.assertEqual(packed[:4], b"WLD6")
        self.assertEqual(len(old) - len(packed), 12)
        self.assertEqual(struct.unpack_from(">I", packed, 56), (2,))
        attrs, faces, cameras = struct.unpack_from(">3I", packed, 28)
        self.assertEqual(struct.unpack_from(">6i", packed, 64), (1, 2, 3, 3, 2, 1))
        self.assertEqual(struct.unpack_from(">12i", packed, attrs), tuple(range(4, 16)))
        self.assertEqual(struct.unpack_from(">4I", packed, faces), (65538, 1, 0, 0))
        self.assertEqual(packed[cameras:], old[-98:])

    def test_no_duplicate_positions_retain_original_packet(self):
        old = world_packet((self.vertices[0], self.vertices[2]), (0, 1, 0))
        self.assertEqual(compact_world(old), old)

    def test_invalid_layout_and_reference_are_rejected(self):
        with self.assertRaises(inputs.InputError):
            compact_world(world_packet(self.vertices, (0, 1, 3)))
        with self.assertRaises(inputs.InputError):
            compact_world(world_packet(self.vertices, (0, 1, 2))[:-1])
        with self.assertRaises(inputs.InputCancelled):
            compact_world(world_packet(self.vertices, (0, 1, 2)), lambda: True)


class GroupedWorldTests(unittest.TestCase):
    def test_group_bounds_preserve_packet_body_and_cover_final_partial_group(self):
        vertices = CompactWorldTests.vertices
        packet = world_packet(vertices, (0, 0, 1),
                              more_faces=((0, 0, 1),) * (WORLD_GROUP_FACES - 1) + ((2, 0, 2),))
        compact = compact_world(packet)
        grouped = group_world(compact)
        start, = struct.unpack_from(">I", grouped, 60)
        self.assertEqual(grouped[:4], b"WLD7")
        self.assertEqual(start, (len(compact) + 3) & ~3)
        self.assertEqual(grouped[64:len(compact)], compact[64:])
        self.assertEqual(grouped[len(compact):start], bytes(start - len(compact)))
        self.assertEqual(tuple(struct.iter_unpack(">6i", grouped[start:])),
                         ((1, 2, 3, 1, 2, 3), (1, 2, 1, 3, 2, 3)))

    def test_packed_group_rounds_outward_without_changing_geometry(self):
        vertices = ((-65537, 0, 0, 1, 2, 3, 4), (-65537, 0, 0, 5, 6, 7, 8),
                    (65537, -1, 1, 9, 10, 11, 12))
        world = compact_world(world_packet(vertices, (0, 1, 2)))
        grouped = group_world(world)
        packed = pack_world_groups(grouped)
        offset, = struct.unpack_from(">I", grouped, 60)
        self.assertEqual(packed[:4], b"WLD8")
        self.assertEqual(struct.unpack_from(">I", packed, 8), (len(packed),))
        self.assertEqual(packed[12:offset], grouped[12:offset])
        self.assertEqual(struct.unpack_from(">I6h", packed, offset),
                         (2, -16385, -1, 0, 16385, 0, 1))
        with self.assertRaises(inputs.InputCancelled):
            pack_world_groups(grouped, lambda: True)

    def test_missing_or_out_of_range_groups_retain_legacy_world(self):
        plain = world_packet(CompactWorldTests.vertices, (0, 1, 2))
        self.assertIs(group_world(plain), plain)
        vertices = tuple((-(1 << 29), *v[1:]) for v in CompactWorldTests.vertices)
        compact = compact_world(world_packet(vertices, (0, 1, 2)))
        self.assertIs(group_world(compact), compact)
        with self.assertRaises(inputs.InputError):
            group_world(b"WLD6")
        with self.assertRaises(inputs.InputCancelled):
            group_world(compact_world(plain), lambda: True)
