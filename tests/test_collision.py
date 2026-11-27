"""Synthetic collision trees prove bounds, cycles and plane boundary behavior."""
import struct
import unittest

from installer import cache, collision, inputs, layouts
from test_world import geometry_fixture


def collision_fixture(schemas):
    source = geometry_fixture(5, schemas)
    data = bytearray(source.data)
    base, root, file_offset = 0x50000000, 0x50000020, 2048

    def put(address, fmt, *values):
        struct.pack_into(fmt, data, file_offset + address - base, *values)

    bsp = schemas.layout("ScenarioStructureBSP")
    tree = schemas.layout("ModelCollisionGeometryBSP")
    put(root + bsp.field("collision bsp").offset, "<iI", 1, base + 3000)
    for name, count, offset in (("bsp3d nodes", 1, 3200), ("planes", 1, 3220),
                                 ("leaves", 1, 3240)):
        put(base + 3000 + tree.field(name).offset, "<iI", count, base + offset)
    put(base + 3200, "<3I", 0, collision.NULL, collision.FLAG)
    put(base + 3220, "<4f", 1., 0., 0., 2.)
    return cache.CacheDocument(source.observation, bytes(data), source.tag_base,
                               source.scenario_datum, source.tags)


class CollisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schemas = layouts.LayoutCatalog()

    def test_plane_boundary_front_leaf_and_empty_back(self):
        tree = collision.decode_collision(collision_fixture(self.schemas), self.schemas)[0].trees[0]
        self.assertEqual(tree.leaf_for_point((2., 0., 0.)), 0)
        self.assertEqual(tree.leaf_for_point((3., 0., 0.)), 0)
        self.assertIsNone(tree.leaf_for_point((1., 0., 0.)))
        for point in ((float("nan"), 0, 0), (0, 0), (True, 0, 0)):
            with self.assertRaises(inputs.InputError):
                tree.leaf_for_point(point)

    def test_invalid_plane_leaf_cycle_and_reference_range(self):
        source = collision_fixture(self.schemas)
        for offset, value in ((3200, 1), (3208, collision.FLAG + 1), (3208, 0), (3244, 1)):
            data = bytearray(source.data)
            struct.pack_into("<I", data, 2048 + offset, value)
            if offset == 3244:
                struct.pack_into("<H", data, 2048 + 3242, 1)
            changed = cache.CacheDocument(source.observation, bytes(data), source.tag_base,
                                          source.scenario_datum, source.tags)
            with self.assertRaises(inputs.InputError):
                collision.decode_collision(changed, self.schemas)

    def test_tree_cycle_in_disconnected_component_is_rejected(self):
        nodes = ((0, collision.NULL, collision.FLAG), (0, 1, collision.NULL))
        with self.assertRaises(inputs.InputError):
            collision._acyclic(nodes, lambda node: node[1:3], lambda: False)

    def test_cluster_lookup_preserves_missing_regions(self):
        tree = collision.decode_collision(collision_fixture(self.schemas), self.schemas)[0].trees[0]
        bsp = collision.BspCollision(1, (), (tree,), (3,))
        self.assertEqual(bsp.cluster_for_point((2., 0., 0.)), 3)
        self.assertIsNone(bsp.cluster_for_point((1., 0., 0.)))
        self.assertIsNone(collision.BspCollision(1, (), (tree,), (-1,)).cluster_for_point((2., 0., 0.)))
        with self.assertRaises(inputs.InputError):
            collision.BspCollision(1, (), (tree,), ()).cluster_for_point((2., 0., 0.))

    @staticmethod
    def polygon_tree(edges=None, vertices=None, surfaces=None):
        return collision.CollisionTree((), (), (), (), (),
            surfaces or ((0, 0, 0, 0, -1), (0, 0, 0, 0, -1)),
            edges or ((0, 1, 1, 2, 0, 1), (1, 2, 2, 0, 0, 1), (2, 0, 0, 1, 0, 1)),
            vertices or ((0., 0., 0., 0), (1., 0., 0., 0), (0., 1., 0., 0)))

    def test_polygon_preserves_both_directions_and_shared_edges(self):
        tree = self.polygon_tree()
        self.assertEqual(tree.polygon_vertices(0),
                         ((0, (0., 0., 0.)), (1, (1., 0., 0.)), (2, (0., 1., 0.))))
        self.assertEqual(tree.polygon_vertices(1),
                         ((1, (1., 0., 0.)), (0, (0., 0., 0.)), (2, (0., 1., 0.))))
        self.assertEqual(tree.edges[0], (0, 1, 1, 2, 0, 1))

    def test_polygon_bad_references_ownership_and_cycles(self):
        tree = self.polygon_tree()
        for surface in (-1, 2, True, "0"):
            with self.assertRaises(inputs.InputError):
                tree.polygon_vertices(surface)
        for edge_id, field, value in ((0, 0, 7), (0, 2, collision.NULL),
                                     (0, 4, collision.NULL), (0, 5, 0),
                                     (1, 2, 1), (1, 0, 0), (2, 1, 1)):
            edges = [list(edge) for edge in tree.edges]
            edges[edge_id][field] = value
            with self.assertRaises(inputs.InputError):
                self.polygon_tree(tuple(tuple(edge) for edge in edges)).polygon_vertices(0)
        surfaces = ((0, collision.NULL, 0, 0, -1),)
        with self.assertRaises(inputs.InputError):
            self.polygon_tree(surfaces=surfaces).polygon_vertices(0)

    def test_polygon_degenerate_and_cancelled(self):
        edges = ((0, 1, 1, 1, 0, collision.NULL), (1, 0, 0, 0, 0, collision.NULL))
        with self.assertRaises(inputs.InputError):
            self.polygon_tree(edges=edges).polygon_vertices(0)
        vertices = ((0., 0., 0., 0), (0., 0., 0., 0), (0., 0., 0., 0))
        with self.assertRaises(inputs.InputError):
            self.polygon_tree(vertices=vertices).polygon_vertices(0)
        calls = []
        def cancelled():
            calls.append(1)
            return len(calls) == 3
        with self.assertRaises(inputs.InputCancelled):
            self.polygon_tree().polygon_vertices(0, cancelled)

    def test_cancelled_collision_decode(self):
        with self.assertRaises(inputs.InputCancelled):
            collision.decode_collision(collision_fixture(self.schemas), self.schemas, lambda: True)

    def test_nav_collision_los_clear_matches_zero_margin_sweep(self):
        import ctypes as C
        import os
        import random
        import shutil
        import subprocess
        import tempfile
        from pathlib import Path

        cc = os.environ.get("CC") or shutil.which("gcc")
        if cc is None:
            self.skipTest("Host GCC is unavailable")

        class Tree(C.Structure):
            _fields_ = [("data", C.POINTER(C.c_uint8))] + [
                (name, C.c_uint32) for name in
                ("bytes", "nodes", "planes", "node_offset", "plane_offset", "margin", "tag", "material_offset")
            ]

        class Hit(C.Structure):
            _fields_ = [(name, C.c_uint32) for name in ("blocked", "fraction_q16", "initial_overlap", "visited")] + [
                ("entry_plane", C.c_int32)
            ]

        ONE, FREE, SOLID = 1 << 30, 0x80000000, 0xFFFFFFFF

        def make_ncb(nodes, planes):
            po = 32 + 12 * len(nodes)
            sz = po + 16 * len(planes)
            return (struct.pack(">8I", 0x4E434231, 1, len(nodes), len(planes), 32, po, sz, 4) +
                    b"".join(struct.pack(">3I", *n) for n in nodes) +
                    b"".join(struct.pack(">4i", *p) for p in planes))

        src = Path(__file__).resolve().parents[1] / "runtime/navigation_collision/navigation_collision.c"
        with tempfile.TemporaryDirectory() as td:
            dll_path = Path(td) / "nav_los.dll"
            env = dict(os.environ)
            cc_dir = str(Path(cc).parent)
            if cc_dir and cc_dir != ".":
                env["PATH"] = cc_dir + os.pathsep + env.get("PATH", "")
            subprocess.run([cc, "-shared", "-O2", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            str(src), "-o", str(dll_path)], check=True, env=env)
            lib = C.CDLL(str(dll_path))
            try:
                lib.nav_collision_open.argtypes = [C.POINTER(C.c_uint8), C.c_uint32, C.POINTER(Tree)]
                lib.nav_collision_open.restype = C.c_int
                lib.nav_collision_sweep.argtypes = [C.POINTER(Tree), C.POINTER(C.c_int32), C.POINTER(C.c_int32),
                                                    C.c_uint32, C.c_uint32, C.POINTER(Hit)]
                lib.nav_collision_sweep.restype = C.c_int
                lib.nav_collision_los_clear.argtypes = [C.POINTER(Tree), C.POINTER(C.c_int32), C.POINTER(C.c_int32)]
                lib.nav_collision_los_clear.restype = C.c_bool

                rng = random.Random(2026)
                for _ in range(25):
                    planes, nodes = [], []
                    for i in range(15):
                        normal = [0, 0, 0]
                        normal[rng.randrange(3)] = rng.choice((-ONE, ONE))
                        planes.append((*normal, rng.randrange(-3 * 65536, 3 * 65536)))
                        children = (2 * i + 1, 2 * i + 2) if i < 7 else (rng.choice((FREE, SOLID)), rng.choice((FREE, SOLID)))
                        nodes.append((i, *children))
                    raw = make_ncb(nodes, planes)
                    buf = (C.c_uint8 * len(raw)).from_buffer_copy(raw)
                    tree = Tree()
                    self.assertEqual(lib.nav_collision_open(buf, len(raw), C.byref(tree)), 0)
                    tree.margin = 0
                    for _ in range(40):
                        a = (C.c_int32 * 3)(*(rng.randrange(-5 * 65536, 5 * 65536) for _ in range(3)))
                        b = (C.c_int32 * 3)(*(rng.randrange(-5 * 65536, 5 * 65536) for _ in range(3)))
                        hit = Hit()
                        self.assertEqual(lib.nav_collision_sweep(C.byref(tree), a, b, 0, 0, C.byref(hit)), 0)
                        self.assertEqual(lib.nav_collision_los_clear(C.byref(tree), a, b), not bool(hit.blocked))

                # Cyclic tree and invalid arguments fail closed (return False).
                cyc_raw = make_ncb([(0, 0, FREE)], [(ONE, 0, 0, 0)])
                cyc_buf = (C.c_uint8 * len(cyc_raw)).from_buffer_copy(cyc_raw)
                cyc_tree = Tree()
                self.assertEqual(lib.nav_collision_open(cyc_buf, len(cyc_raw), C.byref(cyc_tree)), 0)
                neg = (C.c_int32 * 3)(-65536, 0, 0)
                pos = (C.c_int32 * 3)(65536, 0, 0)
                self.assertFalse(lib.nav_collision_los_clear(C.byref(cyc_tree), neg, neg))
                self.assertTrue(lib.nav_collision_los_clear(C.byref(cyc_tree), pos, pos))
                self.assertFalse(lib.nav_collision_los_clear(None, pos, pos))
            finally:
                if os.name == "nt":
                    import _ctypes
                    _ctypes.FreeLibrary(lib._handle)


if __name__ == "__main__":
    unittest.main()
