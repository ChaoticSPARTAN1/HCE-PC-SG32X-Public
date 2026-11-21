"""Read every source model LOD and compiled vertex/index stream without reduction."""
from dataclasses import dataclass
import hashlib
import struct

from . import inputs, source_math, tagrecords, world


class ModelUnsupported(inputs.InputError):
    """The source representation needs a verified adapter before conversion."""


@dataclass(frozen=True)
class ModelPart:
    geometry: int
    part: int
    shader: int
    local_nodes: tuple
    positions: tuple
    normals: tuple
    binormals: tuple
    tangents: tuple
    texture_uv: tuple
    node_indices: tuple
    node_weights: tuple
    source_indices: tuple
    source_vertex_bytes: bytes
    source_index_bytes: bytes
    vertex_encoding: str

    def triangles(self):
        previous, parity, result = [], 0, []
        for index in self.source_indices:
            if index == 65535:
                previous, parity = [], 0
                continue
            previous.append(index)
            if len(previous) >= 3:
                a, b, c = previous[-3:]
                result.append((b, a, c) if parity else (a, b, c))
                parity ^= 1
        return tuple(result)

    def summary(self):
        triangles = self.triangles()
        return {"geometry": self.geometry, "part": self.part, "shader": self.shader,
                "vertices": len(self.positions), "strip_indices": len(self.source_indices),
                "derived_strip_triangles": len(triangles),
                "degenerate_triangles_preserved": sum(len(set(t)) != 3 for t in triangles),
                "vertex_encoding": self.vertex_encoding,
                "vertex_bytes_sha256": hashlib.sha256(self.source_vertex_bytes).hexdigest(),
                "index_bytes_sha256": hashlib.sha256(self.source_index_bytes).hexdigest()}


@dataclass(frozen=True)
class SourceModel:
    metadata: object
    parts: tuple[ModelPart, ...]
    nodes: int
    geometries: int
    shaders: int

    def summary(self):
        return {"path": self.metadata.path, "datum": self.metadata.datum, "group": self.metadata.group,
                "nodes": self.nodes, "geometries": self.geometries, "shaders": self.shaders,
                "parts": [p.summary() for p in self.parts],
                "scope": "all source LODs, hierarchy metadata and raw/decoded meshes; no sprite or animation baking"}


def _array(document, address, layout, name, schemas, maximum=65535):
    field = layout.field(name)
    item = schemas.layout(field.definition["struct"])
    count, pointer = world._reflexive(document.read_tag, address + field.offset, item.bytes, maximum)
    return item, count, pointer


def _pc_stream(document, offset, size, indices=False):
    header = document.observation.header
    base, _, vertex_bytes, total = struct.unpack_from("<4I", document.data, header["tag_offset"] + 20)
    if base < 2048 or base + total > len(document.data) or vertex_bytes > total:
        raise inputs.InputError("PC model data section exceeds its source cache")
    span = total - vertex_bytes if indices else vertex_bytes
    if offset < 0 or size < 0 or offset + size > span:
        raise inputs.InputError("PC model stream exceeds its vertex/index section")
    start = base + (vertex_bytes if indices else 0) + offset
    return document.data[start:start + size]


def _part(document, address, layout, schemas, geometry, index, nodes, shaders, use_local, cancelled):
    raw = document.read_tag(address, layout.bytes)
    get = lambda name, fmt: struct.unpack_from(fmt, raw, layout.field(name).offset)
    shader = get("shader index", "<h")[0]
    count, triangle_count = get("vertex count", "<I")[0], get("triangle count", "<I")[0]
    if shader < -1 or shader >= shaders or count > 65535 or triangle_count > 1 << 20:
        raise inputs.InputError("Model part shader or stream count exceeds its source bound")
    if get("triangle buffer type", "<H")[0] != 1:
        raise ModelUnsupported("Compiled triangle-list model requires a verified adapter")
    compressed = document.observation.header["version"] == 5
    expected_type = 5 if compressed else 4
    if count and get("vertex type", "<H")[0] != expected_type:
        raise ModelUnsupported("Compiled model vertex type is unsupported")
    local = ()
    if use_local:
        if layout.name != "GBXModelGeometryPart":
            raise ModelUnsupported("Local-node model part requires its extended layout")
        local_count = get("local node count", "<B")[0]
        field = layout.field("local node indices")
        if local_count > field.bytes:
            raise inputs.InputError("Model local-node palette exceeds its source bound")
        local = tuple(raw[field.offset:field.offset + local_count])
        if any(node >= nodes for node in local):
            raise inputs.InputError("Model local-node palette references an invalid source node")
    vertex_bytes = b""
    index_bytes = b""
    if count:
        vertex_offset = get("vertex offset", "<I")[0]
        index_offset = get("triangle offset", "<I")[0]
        if compressed:
            pointer = struct.unpack_from("<I", document.read_tag(vertex_offset, 12), 4)[0]
            vertex_bytes = document.read_tag(pointer, count * 32)
            index_bytes = document.read_tag(index_offset, (triangle_count + 2) * 2)
        else:
            vertex_bytes = _pc_stream(document, vertex_offset, count * 68)
            index_bytes = _pc_stream(document, index_offset, (triangle_count + 2) * 2, indices=True)
    elif triangle_count:
        raise inputs.InputError("Empty model vertex stream has nonempty triangle count")
    positions, normals, binormals, tangents, uv, node_indices, weights = [], [], [], [], [], [], []
    for vertex in range(count):
        inputs._check_cancel(cancelled)
        if compressed:
            row = struct.unpack_from("<3fIII2h2bH", vertex_bytes, vertex * 32)
            world._finite(row[:3])
            positions.append(row[:3])
            normals.append(source_math.vector(row[3]))
            binormals.append(source_math.vector(row[4]))
            tangents.append(source_math.vector(row[5]))
            uv.append(tuple(source_math.component(v, 16) for v in row[6:8]))
            if any(v >= 0 and v % 3 for v in row[8:10]):
                raise inputs.InputError("Compressed model node index is not a source matrix stride")
            joints = tuple(None if v < 0 else v // 3 for v in row[8:10])
            primary = source_math.component(row[10], 16)
            weights.append((primary, 1.0 - primary))
        else:
            row = struct.unpack_from("<14f2h2f", vertex_bytes, vertex * 68)
            world._finite(row[:14] + row[16:18])
            positions.append(row[:3]); normals.append(row[3:6])
            binormals.append(row[6:9]); tangents.append(row[9:12]); uv.append(row[12:14])
            joints = tuple(None if v == -1 else v for v in row[14:16])
            weights.append(row[16:18])
        limit = len(local) if use_local else nodes
        if any(v is not None and (v < 0 or v >= limit) for v in joints):
            raise inputs.InputError("Model vertex references a node outside its source palette")
        node_indices.append(tuple(local[v] if use_local and v is not None else v for v in joints))
    indices = tuple(v[0] for v in struct.iter_unpack("<H", index_bytes))
    if any(v != 65535 and v >= count for v in indices):
        raise inputs.InputError("Model strip index exceeds its source vertex array")
    return ModelPart(geometry, index, shader, local, tuple(positions), tuple(normals), tuple(binormals),
                     tuple(tangents), tuple(uv), tuple(node_indices), tuple(weights), indices,
                     vertex_bytes, index_bytes, "compressed32" if compressed else "uncompressed68")


def decode_model(document, datum, schemas, cancelled=lambda: False):
    tag = world._dependency(document, datum)
    if tag is None or tag.group not in ("mode", "mod2"):
        raise inputs.InputError("A source model tag is required")
    layout = schemas.for_group(tag.group)
    metadata = tagrecords.read_tag(document, datum, schemas, cancelled)
    node_layout, nodes, node_pointer = _array(document, tag.address, layout, "nodes", schemas, 4096)
    _, shaders, _ = _array(document, tag.address, layout, "shaders", schemas)
    parents = []
    for node in range(nodes):
        raw = document.read_tag(node_pointer + node * node_layout.bytes, node_layout.bytes)
        for name in ("next sibling node index", "first child node index", "parent node index"):
            value = struct.unpack_from("<h", raw, node_layout.field(name).offset)[0]
            if value < -1 or value >= nodes:
                raise inputs.InputError("Model hierarchy references an invalid source node")
            if name == "parent node index":
                parents.append(value)
    colors = bytearray(nodes)
    for start in range(nodes):
        chain, node = [], start
        while node != -1 and colors[node] != 2:
            inputs._check_cancel(cancelled)
            if colors[node] == 1:
                raise inputs.InputError("Model parent hierarchy contains a cycle")
            colors[node] = 1
            chain.append(node)
            node = parents[node]
        for node in chain:
            colors[node] = 2
    geometry_layout, count, pointer = _array(document, tag.address, layout, "geometries", schemas)
    flags = struct.unpack("<I", document.read_tag(tag.address + layout.field("flags").offset, 4))[0]
    parts = []
    for geometry in range(count):
        inputs._check_cancel(cancelled)
        part_layout, part_count, part_pointer = _array(document, pointer + geometry * geometry_layout.bytes,
                                                      geometry_layout, "parts", schemas)
        for index in range(part_count):
            parts.append(_part(document, part_pointer + index * part_layout.bytes, part_layout, schemas,
                               geometry, index, nodes, shaders, bool(flags & 2), cancelled))
    region_layout, region_count, region_pointer = _array(document, tag.address, layout, "regions", schemas)
    for index in range(region_count):
        perm_layout, perm_count, perm_pointer = _array(document, region_pointer + index * region_layout.bytes,
                                                       region_layout, "permutations", schemas)
        for permutation in range(perm_count):
            raw = document.read_tag(perm_pointer + permutation * perm_layout.bytes, perm_layout.bytes)
            for name in ("super low", "low", "medium", "high", "super high"):
                geometry = struct.unpack_from("<h", raw, perm_layout.field(name).offset)[0]
                if geometry < -1 or geometry >= count:
                    raise inputs.InputError("Source model LOD references an invalid geometry")
    return SourceModel(metadata, tuple(parts), nodes, count, shaders)
