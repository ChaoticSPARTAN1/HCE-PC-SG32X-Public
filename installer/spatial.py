"""Deterministic conservative source-triangle hierarchy; every face is retained."""
from dataclasses import dataclass
import math
import struct

from . import inputs

LEAF = 0x80000000


@dataclass(frozen=True)
class SpatialNode:
    minimum: tuple
    maximum: tuple
    first: int
    second: int


@dataclass(frozen=True)
class SourceBvh:
    nodes: tuple[SpatialNode, ...]
    face_indices: tuple
    max_depth: int
    leaf_size: int

    def binary(self):
        index_offset = 64 + len(self.nodes) * 32
        size = index_offset + len(self.face_indices) * 4
        header = struct.pack('>16I', 0x42564831, 1, size, len(self.face_indices), len(self.nodes),
                             len(self.face_indices), 64, index_offset, self.max_depth, self.leaf_size,
                             0, 0, 0, 0, 0, 0)
        nodes = b''.join(struct.pack('>6i2I', *n.minimum, *n.maximum, n.first, n.second) for n in self.nodes)
        return header + nodes + struct.pack('>' + str(len(self.face_indices)) + 'I', *self.face_indices)


def compact_bvh(data, cancelled=lambda: False):
    """Narrow the hierarchy indexes while preserving the original bounds and order."""
    if len(data) < 64:
        raise inputs.InputError("Hierarchy header is truncated")
    header = list(struct.unpack_from(">16I", data))
    magic, version, size, faces, nodes, indices, node_offset, index_offset, _, leaf_size = header[:10]
    if (magic != 0x42564831 or version != 1 or size != len(data) or not faces or not nodes or
            indices != faces or node_offset != 64 or index_offset != 64 + nodes * 32 or
            size != index_offset + faces * 4 or not 1 <= leaf_size <= 64):
        raise inputs.InputError("Hierarchy dimensions are invalid before packing")
    if faces > 0xffff or nodes > 0x8000:
        return data
    packed_nodes = bytearray()
    for i, raw in enumerate(struct.iter_unpack(">6i2I", memoryview(data)[64:index_offset])):
        if not i & 255:
            inputs._check_cancel(cancelled)
        first, second = raw[6:]
        if second & LEAF:
            count = second ^ LEAF
            if not 1 <= count <= leaf_size or first + count > faces:
                raise inputs.InputError("Hierarchy leaf range is invalid before packing")
            second = count | 0x8000
        elif not i < first < nodes or not i < second < nodes:
            raise inputs.InputError("Hierarchy child index is invalid before packing")
        packed_nodes.extend(struct.pack(">6i2H", *raw[:6], first, second))
    packed_indices = bytearray()
    for i, (index,) in enumerate(struct.iter_unpack(">I", memoryview(data)[index_offset:])):
        if not i & 255:
            inputs._check_cancel(cancelled)
        if index >= faces:
            raise inputs.InputError("Hierarchy face index is invalid before packing")
        packed_indices.extend(struct.pack(">H", index))
    header[0:3] = 0x42564832, 2, 64 + len(packed_nodes) + len(packed_indices)
    header[7] = 64 + len(packed_nodes)
    return struct.pack(">16I", *header) + packed_nodes + packed_indices


def build_bvh(bsp, leaf_size=8, cancelled=lambda: False):
    if type(leaf_size) is not int or not 1 <= leaf_size <= 64 or not 0 < len(bsp.surfaces) <= 1 << 20:
        raise inputs.InputError("Source hierarchy requires bounded faces and a leaf batch size 1..64")
    points = [None] * len(bsp.surfaces)
    for material in bsp.materials:
        inputs._check_cancel(cancelled)
        if material.first_surface < 0 or material.first_surface + material.surface_count > len(points):
            raise inputs.InputError("Source hierarchy material range is invalid")
        for face in range(material.first_surface, material.first_surface + material.surface_count):
            if points[face] is not None:
                raise inputs.InputError("Source hierarchy face has multiple material owners")
            indices = bsp.surfaces[face]
            if any(v < 0 or v >= len(material.positions) for v in indices):
                raise inputs.InputError("Source hierarchy vertex reference is invalid")
            triangle = tuple(material.positions[index] for index in indices)
            if any(len(p) != 3 or any(not math.isfinite(c) for c in p) for p in triangle):
                raise inputs.InputError("Source hierarchy position is not finite XYZ")
            points[face] = triangle
    if any(triangle is None for triangle in points):
        raise inputs.InputError("Source hierarchy cannot omit faces with no resolved source vertices")
    bounds, centers = [], []
    for triangle in points:
        low = tuple(math.floor(min(p[c] for p in triangle) * 65536) for c in range(3))
        high = tuple(math.ceil(max(p[c] for p in triangle) * 65536) for c in range(3))
        if any(v < -(1 << 31) or v >= 1 << 31 for v in (*low, *high)):
            raise inputs.InputError("Source hierarchy bound exceeds Q16.16 storage")
        bounds.append((low, high))
        centers.append(tuple(sum(p[c] for p in triangle) / 3 for c in range(3)))
    return _tree([lo + hi for lo, hi in bounds], centers, leaf_size, cancelled, area_split=False)


_BINS = 12
_MAX_AREA_SPLIT_DEPTH = 20


def _union(a, b):
    if a is None:
        return b
    return (min(a[0], b[0]), min(a[1], b[1]), min(a[2], b[2]),
            max(a[3], b[3]), max(a[4], b[4]), max(a[5], b[5]))


def _area(box):
    x, y, z = (box[i + 3] - box[i] for i in range(3))
    return x * y + y * z + x * z


def _best_surface_split(faces, bounds, centers):
    """Minimize child box area multiplied by face count in twelve bins."""
    count = len(faces)
    minimum_side = count // 16
    best = None
    for axis in range(3):
        first = min(centers[face][axis] for face in faces)
        span = max(centers[face][axis] for face in faces) - first + 1
        if span == 1:
            continue
        boxes, counts = [None] * _BINS, [0] * _BINS
        for face in faces:
            slot = (centers[face][axis] - first) * _BINS // span
            boxes[slot] = _union(boxes[slot], bounds[face])
            counts[slot] += 1

        right_cost = [0] * (_BINS - 1)
        right_box, right_count = None, 0
        for slot in range(_BINS - 1, 0, -1):
            if counts[slot]:
                right_box = _union(right_box, boxes[slot])
                right_count += counts[slot]
            if right_box is not None:
                right_cost[slot - 1] = _area(right_box) * right_count

        left_box, left_count = None, 0
        for slot in range(_BINS - 1):
            if counts[slot]:
                left_box = _union(left_box, boxes[slot])
                left_count += counts[slot]
            if not minimum_side < left_count < count - minimum_side:
                continue
            cost = _area(left_box) * left_count + right_cost[slot]
            if best is None or cost < best[0]:
                best = (cost, axis, first, span, slot)

    if best is None:
        return None
    _, axis, first, span, split = best
    left, right = [], []
    for face in faces:
        child = left if (centers[face][axis] - first) * _BINS // span <= split else right
        child.append(face)
    return left, right


def _median_split(faces, centers):
    spans = tuple(max(centers[face][axis] for face in faces) -
                  min(centers[face][axis] for face in faces) for axis in range(3))
    axis = max(range(3), key=lambda i: spans[i])
    faces.sort(key=lambda face: (centers[face][axis], face))
    middle = len(faces) // 2
    return faces[:middle], faces[middle:]


def _tree(bounds, centers, leaf_size, cancelled, *, area_split=True):
    nodes, ordered = [], []
    max_depth = 0

    def add(faces, depth):
        nonlocal max_depth
        inputs._check_cancel(cancelled)
        if depth > 32:
            raise inputs.InputError("Source hierarchy exceeds its bounded traversal depth")
        max_depth = max(max_depth, depth)
        box = None
        for face in faces:
            box = _union(box, bounds[face])
        index = len(nodes)
        nodes.append(None)
        if len(faces) <= leaf_size:
            first, second = len(ordered), LEAF | len(faces)
            ordered.extend(sorted(faces))
        else:
            children = None
            # Reserve enough levels for a balanced finish within the runtime stack.
            if (area_split and depth <= _MAX_AREA_SPLIT_DEPTH and
                    (len(faces) - 1) // leaf_size < (1 << (31 - depth))):
                children = _best_surface_split(faces, bounds, centers)
            left, right = children or _median_split(faces, centers)
            first, second = add(left, depth + 1), add(right, depth + 1)
        nodes[index] = SpatialNode(box[:3], box[3:], first, second)
        return index

    add(list(range(len(bounds))), 1)
    if sorted(ordered) != list(range(len(bounds))):
        raise inputs.InputError("Source hierarchy coverage differs from the full original face set")
    return SourceBvh(tuple(nodes), tuple(ordered), max_depth, leaf_size)


def build_world_bvh(data, cancelled=lambda: False):
    """Index the exact quantized target triangles, retaining every source face ID."""
    if len(data) < 64:
        raise inputs.InputError("World header is truncated before hierarchy construction")
    magic, version, size, vertices, faces, _, _, vertex_offset, face_offset, camera_offset =         struct.unpack_from(">10I", data)
    if (magic != 0x574c4435 or version != 1 or size != len(data) or not vertices or
            not 0 < faces <= 65535 or vertex_offset != 64 or face_offset != 64 + 28 * vertices or
            camera_offset != face_offset + faces * 16 or camera_offset > size):
        raise inputs.InputError("World envelope is invalid before hierarchy construction")
    points = []
    for vertex in range(vertices):
        if not vertex & 255:
            inputs._check_cancel(cancelled)
        points.append(struct.unpack_from(">3i", data, vertex_offset + vertex * 28))
    bounds, centers = [], []
    for face in range(faces):
        if not face & 255:
            inputs._check_cancel(cancelled)
        indices = struct.unpack_from(">3I", data, face_offset + face * 16)
        if max(indices) >= vertices:
            raise inputs.InputError("World face index exceeds hierarchy vertex storage")
        axes = tuple(zip(*(points[index] for index in indices)))
        bounds.append(tuple(map(min, axes)) + tuple(map(max, axes)))
        centers.append(tuple(map(sum, axes)))
    return _tree(bounds, centers, 8, cancelled)
