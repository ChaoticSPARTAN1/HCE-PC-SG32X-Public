"""Bounded source collision records; no physics approximations are baked here."""
from dataclasses import dataclass
import math
import struct

from . import inputs, world

FLAG = 0x80000000
NULL = 0xFFFFFFFF


def _index(value, count, label, nullable=False):
    if nullable and value == NULL:
        return
    if value >= count:
        raise inputs.InputError("Collision " + label + " index exceeds its source array")


def _child(value, nodes, terminals):
    if value != NULL:
        _index(value & ~FLAG, terminals if value & FLAG else nodes, "tree child")


def _acyclic(nodes, children, cancelled):
    colors = bytearray(len(nodes))
    for start in range(len(nodes)):
        if colors[start]:
            continue
        stack = [(start, False)]
        while stack:
            inputs._check_cancel(cancelled)
            index, leaving = stack.pop()
            if leaving:
                colors[index] = 2
                continue
            if colors[index] == 1:
                raise inputs.InputError("Collision tree contains a cycle")
            if colors[index] == 2:
                continue
            colors[index] = 1
            stack.append((index, True))
            for child in children(nodes[index]):
                if child != NULL and not child & FLAG:
                    stack.append((child, False))


@dataclass(frozen=True)
class CollisionTree:
    nodes3d: tuple
    planes: tuple
    leaves: tuple
    references2d: tuple
    nodes2d: tuple
    surfaces: tuple
    edges: tuple
    vertices: tuple

    def polygon_vertices(self, surface_index, cancelled=lambda: False):
        """Return source-order (vertex ID, XYZ) pairs without rewinding a surface.

        Left ownership follows start/forward; right follows end/reverse. This
        only validates the directed boundary cycle, not convexity or physics.
        """
        inputs._check_cancel(cancelled)
        if type(surface_index) is not int or not 0 <= surface_index < len(self.surfaces):
            raise inputs.InputError("Collision surface index is invalid")
        first = self.surfaces[surface_index][1]
        cursor, seen, result = first, set(), []
        previous_end = None
        while True:
            inputs._check_cancel(cancelled)
            if type(cursor) is not int or not 0 <= cursor < len(self.edges):
                raise inputs.InputError("Collision surface edge reference is invalid")
            if cursor in seen:
                if cursor != first:
                    raise inputs.InputError("Collision surface enters a non-first edge cycle")
                if previous_end != result[0][0]:
                    raise inputs.InputError("Collision surface edge cycle does not close")
                break
            seen.add(cursor)
            start, end, forward, reverse, left, right = self.edges[cursor]
            if (left == surface_index) == (right == surface_index):
                raise inputs.InputError("Collision edge has missing or ambiguous surface ownership")
            if right == surface_index:
                start, end, following = end, start, reverse
            else:
                following = forward
            if (type(start) is not int or type(end) is not int or
                    not 0 <= start < len(self.vertices) or not 0 <= end < len(self.vertices)):
                raise inputs.InputError("Collision surface vertex reference is invalid")
            if previous_end is not None and start != previous_end:
                raise inputs.InputError("Collision surface edge chain is disconnected")
            result.append((start, tuple(self.vertices[start][:3])))
            previous_end, cursor = end, following
        if len({vertex for vertex, _ in result}) < 3 or len({point for _, point in result}) < 3:
            raise inputs.InputError("Collision surface boundary has fewer than three distinct vertices")
        return tuple(result)

    def leaf_for_point(self, point):
        if (not isinstance(point, (tuple, list)) or len(point) != 3 or
                any(type(v) not in (int, float) or not math.isfinite(v) for v in point)):
            raise inputs.InputError("A finite source-space XYZ point is required")
        if not self.nodes3d:
            raise inputs.InputError("Source collision tree has no root")
        cursor = 0
        for _ in range(len(self.nodes3d) + 1):
            if cursor == NULL:
                return None
            if cursor & FLAG:
                return cursor & ~FLAG
            plane, back, front = self.nodes3d[cursor]
            x, y, z, distance = self.planes[plane]
            cursor = front if x * point[0] + y * point[1] + z * point[2] >= distance else back
        raise inputs.InputError("Collision point traversal exceeded its node bound")

    def summary(self):
        return {name: len(getattr(self, name)) for name in
                ("nodes3d", "planes", "leaves", "references2d", "nodes2d", "surfaces", "edges", "vertices")}


@dataclass(frozen=True)
class BspCollision:
    datum: int
    materials: tuple
    trees: tuple[CollisionTree, ...]
    render_leaf_clusters: tuple

    def cluster_for_point(self, point):
        if len(self.trees) != 1:
            raise inputs.InputError("Point-to-cluster lookup requires one verified source collision tree")
        leaf = self.trees[0].leaf_for_point(point)
        if leaf is None:
            return None
        if leaf >= len(self.render_leaf_clusters):
            raise inputs.InputError("Collision leaf has no corresponding source render leaf")
        cluster = self.render_leaf_clusters[leaf]
        return cluster if cluster >= 0 else None

    def summary(self):
        return {"datum": self.datum, "materials": len(self.materials),
                "trees": [t.summary() for t in self.trees],
                "render_leaves": len(self.render_leaf_clusters),
                "scope": "source collision topology only; movement and swept-volume collision unfinished"}


ARRAYS = (("bsp3d nodes", "ModelCollisionGeometryBSP3DNode", "<3I"),
          ("planes", "ModelCollisionGeometryBSPPlane", "<4f"),
          ("leaves", "ModelCollisionGeometryBSPLeaf", "<HHI"),
          ("bsp2d references", "ModelCollisionGeometryBSP2DReference", "<2I"),
          ("bsp2d nodes", "ModelCollisionGeometryBSP2DNode", "<3f2I"),
          ("surfaces", "ModelCollisionGeometryBSPSurface", "<IIBbh"),
          ("edges", "ModelCollisionGeometryBSPEdge", "<6I"),
          ("vertices", "ModelCollisionGeometryBSPVertex", "<3fI"))


def _tree(region, address, schemas, material_count, cancelled):
    layout = schemas.layout("ModelCollisionGeometryBSP")
    arrays = []
    for name, structure, fmt in ARRAYS:
        inputs._check_cancel(cancelled)
        width = schemas.layout(structure).bytes
        if width != struct.calcsize(fmt):
            raise inputs.InputError("Collision record layout does not match its pinned size")
        count, pointer = world._reflexive(region.read, address + layout.field(name).offset, width)
        arrays.append(tuple(struct.iter_unpack(fmt, region.read(pointer, count * width))) if count else ())
    tree = CollisionTree(*arrays)
    for plane, back, front in tree.nodes3d:
        _index(plane, len(tree.planes), "plane")
        _child(back, len(tree.nodes3d), len(tree.leaves))
        _child(front, len(tree.nodes3d), len(tree.leaves))
    for _, count, first in tree.leaves:
        if count and first + count > len(tree.references2d):
            raise inputs.InputError("Collision leaf reference range exceeds its source array")
    for plane, node in tree.references2d:
        _index(plane & ~FLAG, len(tree.planes), "reference plane")
        _child(node, len(tree.nodes2d), len(tree.surfaces))
    for x, y, d, left, right in tree.nodes2d:
        world._finite((x, y, d))
        _child(left, len(tree.nodes2d), len(tree.surfaces))
        _child(right, len(tree.nodes2d), len(tree.surfaces))
    for plane, edge, _, _, material in tree.surfaces:
        _index(plane & ~FLAG, len(tree.planes), "surface plane")
        _index(edge, len(tree.edges), "surface edge")
        if material < -1 or material >= material_count:
            raise inputs.InputError("Collision material index exceeds its source palette")
    for start, end, forward, reverse, left, right in tree.edges:
        _index(start, len(tree.vertices), "edge vertex")
        _index(end, len(tree.vertices), "edge vertex")
        for edge in (forward, reverse):
            _index(edge, len(tree.edges), "edge link", nullable=True)
        for surface in (left, right):
            _index(surface, len(tree.surfaces), "edge surface", nullable=True)
    for x, y, z, edge in tree.vertices:
        world._finite((x, y, z))
        _index(edge, len(tree.edges), "vertex edge", nullable=True)
    for plane in tree.planes:
        world._finite(plane)
    _acyclic(tree.nodes3d, lambda node: node[1:3], cancelled)
    _acyclic(tree.nodes2d, lambda node: node[3:5], cancelled)
    return tree


def decode_collision(document, schemas, cancelled=lambda: False):
    layout = schemas.layout("ScenarioStructureBSP")
    collision_layout = schemas.layout("ModelCollisionGeometryBSP")
    material_layout = schemas.layout("ScenarioStructureBSPCollisionMaterial")
    leaf_layout = schemas.layout("ScenarioStructureBSPLeaf")
    results = []
    for region in world._regions(document, schemas):
        inputs._check_cancel(cancelled)
        count, pointer = world._reflexive(region.read, region.root + layout.field("collision materials").offset,
                                         material_layout.bytes, maximum=65535)
        materials = []
        for index in range(count):
            raw = region.read(pointer + index * material_layout.bytes, material_layout.bytes)
            datum = struct.unpack_from("<I", raw, material_layout.field("shader").offset + 12)[0]
            tag = world._dependency(document, datum)
            material = struct.unpack_from("<H", raw, material_layout.field("material").offset)[0]
            materials.append((datum, tag.group if tag else None, tag.path if tag else None, material))
        count, pointer = world._reflexive(region.read, region.root + layout.field("collision bsp").offset,
                                         collision_layout.bytes, maximum=64)
        trees = tuple(_tree(region, pointer + i * collision_layout.bytes, schemas, len(materials), cancelled)
                      for i in range(count))
        count, pointer = world._reflexive(region.read, region.root + layout.field("leaves").offset,
                                         leaf_layout.bytes)
        cluster_count, _ = world._reflexive(region.read, region.root + layout.field("clusters").offset,
                                           schemas.layout("ScenarioStructureBSPCluster").bytes)
        clusters = []
        for index in range(count):
            cluster = struct.unpack("<h", region.read(pointer + index * leaf_layout.bytes +
                                                       leaf_layout.field("cluster").offset, 2))[0]
            if cluster < -1 or cluster >= cluster_count:
                raise inputs.InputError("Render leaf cluster exceeds its source cluster array")
            clusters.append(cluster)
        results.append(BspCollision(region.datum, tuple(materials), trees, tuple(clusters)))
    return tuple(results)
