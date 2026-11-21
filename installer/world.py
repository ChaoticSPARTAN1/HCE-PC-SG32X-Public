"""Decode original BSP geometry and bindings without visual substitutions."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import math
import struct

from . import inputs

MAX_REFLEXIVE = 1 << 20


@dataclass(frozen=True)
class BspRegion:
    document: object
    file_offset: int
    bytes: int
    base: int
    root: int
    datum: int

    def read(self, address, size):
        if type(address) is not int or type(size) is not int:
            raise inputs.InputError("BSP address and size must be integers")
        offset = address - self.base
        if offset < 0 or size < 0 or offset + size > self.bytes:
            raise inputs.InputError("BSP pointer exceeds its source region")
        start = self.file_offset + offset
        return self.document.data[start:start + size]


@dataclass(frozen=True)
class MaterialGeometry:
    lightmap_group: int
    lightmap_page: int
    source_material: int
    shader_datum: int
    shader_group: str | None
    shader_path: str | None
    first_surface: int
    surface_count: int
    positions: tuple
    texture_uv: tuple
    source_normals: tuple
    normal_encoding: str
    lightmap_uv: tuple
    lightmap_uv_encoding: str
    source_vertex_bytes: int
    source_vertex_sha256: str


@dataclass(frozen=True)
class BspGeometry:
    datum: int
    surfaces: tuple
    materials: tuple[MaterialGeometry, ...]
    lightmap_bitmap_datum: int
    cluster_count: int
    portal_count: int
    source_bytes: int
    source_sha256: str

    def summary(self):
        referenced = set()
        duplicate = set()
        for material in self.materials:
            for face in range(material.first_surface, material.first_surface + material.surface_count):
                if face in referenced:
                    duplicate.add(face)
                referenced.add(face)
        coordinates = [point for material in self.materials for point in material.positions]
        bounds = None
        if coordinates:
            bounds = {"min": [min(p[i] for p in coordinates) for i in range(3)],
                      "max": [max(p[i] for p in coordinates) for i in range(3)]}
        return {"datum": self.datum, "surfaces": len(self.surfaces),
                "render_referenced_surfaces": len(referenced),
                "unreferenced_source_surfaces": len(self.surfaces) - len(referenced),
                "multiply_referenced_surfaces": len(duplicate),
                "material_batches": len(self.materials),
                "lightmap_bitmap_datum": self.lightmap_bitmap_datum,
                "vertices": sum(len(m.positions) for m in self.materials),
                "clusters": self.cluster_count, "portals": self.portal_count,
                "source_bytes": self.source_bytes, "source_sha256": self.source_sha256,
                "source_bounds": bounds,
                "scope": "full referenced geometry and shader bindings; collision/PVS/textures not decoded"}


def _reflexive(reader, address, width, maximum=MAX_REFLEXIVE):
    count, pointer = struct.unpack("<iI", reader(address, 8))
    if count < 0 or count > maximum:
        raise inputs.InputError("Reflexive count exceeds its offline bound")
    if count:
        reader(pointer, count * width)
    return count, pointer


def _dependency(document, datum, expected_group=None):
    if datum == 0xFFFFFFFF:
        return None
    index = datum & 0xFFFF
    if index >= len(document.tags) or document.tags[index].datum != datum:
        raise inputs.InputError("Dependency datum is outside the source tag index")
    tag = document.tags[index]
    if expected_group is not None and tag.group != expected_group:
        raise inputs.InputError("Dependency tag class does not match the source field")
    return tag


def _regions(document, schemas):
    scenario = document.tags[document.scenario_datum & 0xFFFF]
    layout = schemas.layout("Scenario")
    refs = layout.field("structure bsps")
    entry = schemas.layout(refs.definition["struct"])
    count, pointer = _reflexive(document.read_tag, scenario.address + refs.offset,
                               entry.bytes, maximum=64)
    if count == 0:
        raise inputs.InputError("Multiplayer source contains no structure BSP")
    regions = []
    for index in range(count):
        raw = document.read_tag(pointer + index * entry.bytes, entry.bytes)
        offset = struct.unpack_from("<I", raw, entry.field("bsp start").offset)[0]
        length = struct.unpack_from("<I", raw, entry.field("bsp size").offset)[0]
        base = struct.unpack_from("<I", raw, entry.field("bsp address").offset)[0]
        datum = struct.unpack_from("<I", raw, entry.field("structure bsp").offset + 12)[0]
        if (offset < 2048 or length < 24 + schemas.layout("ScenarioStructureBSP").bytes or
                offset + length > len(document.data) or base + length > 1 << 32):
            raise inputs.InputError("BSP file or memory extent is invalid")
        if _dependency(document, datum, "sbsp") is None:
            raise inputs.InputError("Structure BSP reference has no source tag")
        root = struct.unpack_from("<I", document.data, offset)[0]
        region = BspRegion(document, offset, length, base, root, datum)
        region.read(root, schemas.layout("ScenarioStructureBSP").bytes)
        regions.append(region)
    return tuple(regions)


def _finite(values):
    if any(not math.isfinite(value) for value in values):
        raise inputs.InputError("Non-finite source vertex coordinate")


def _material(region, schemas, raw, group, page, index, surfaces, cancelled):
    layout = schemas.layout("ScenarioStructureBSPMaterial")
    value = lambda name, fmt: struct.unpack_from(fmt, raw, layout.field(name).offset)
    datum = value("shader", "<4I")[3]
    shader = _dependency(region.document, datum)
    first, count = value("surfaces", "<i")[0], value("surface count", "<i")[0]
    rendered = value("rendered vertices count", "<I")[0]
    lightmapped = value("lightmap vertices count", "<I")[0]
    if first < 0 or count < 0 or first + count > len(surfaces):
        raise inputs.InputError("Material surface range exceeds the BSP")
    if rendered > 65535 or lightmapped > 65535 or (count and not rendered):
        raise inputs.InputError("Material vertex count is invalid")
    if value("rendered vertices offset", "<I")[0] or value("lightmap vertices offset", "<I")[0]:
        raise inputs.InputError("Nonzero source vertex sub-offset requires a verified adapter")
    compressed = region.document.observation.header["version"] == 5
    expected_type = 1 if compressed else 0
    if value("rendered vertices type", "<H")[0] != expected_type and rendered:
        raise inputs.InputError("Unsupported source rendered-vertex encoding")
    blob_field = "compressed vertices" if compressed else "uncompressed vertices"
    blob_size, _, _, pointer, _ = value(blob_field, "<5I")
    render_stride, light_stride = (32, 8) if compressed else (56, 20)
    required = rendered * render_stride + lightmapped * light_stride
    if blob_size < required or (required and not pointer):
        raise inputs.InputError("Source vertex blob is incomplete")
    blob = region.read(pointer, blob_size) if blob_size else b""
    positions, texture_uv, normals, light_uv = [], [], [], []
    for vertex in range(rendered):
        inputs._check_cancel(cancelled)
        if compressed:
            row = struct.unpack_from("<3fIII2f", blob, vertex * render_stride)
            positions.append(row[:3])
            normals.append(row[3:6])
            texture_uv.append(row[6:8])
            _finite(row[:3] + row[6:8])
        else:
            row = struct.unpack_from("<14f", blob, vertex * render_stride)
            _finite(row)
            positions.append(row[:3])
            normals.append(row[3:12])
            texture_uv.append(row[12:14])
    for vertex in range(lightmapped):
        inputs._check_cancel(cancelled)
        offset = rendered * render_stride + vertex * light_stride
        if compressed:
            normal, u, v = struct.unpack_from("<Ihh", blob, offset)
            light_uv.append((normal, u, v))
        else:
            row = struct.unpack_from("<5f", blob, offset)
            _finite(row)
            light_uv.append(row)
    for surface in surfaces[first:first + count]:
        if any(vertex >= rendered for vertex in surface):
            raise inputs.InputError("Surface references a vertex outside its source material")
    return MaterialGeometry(group, page, index, datum,
                            shader.group if shader else None, shader.path if shader else None,
                            first, count, tuple(positions), tuple(texture_uv), tuple(normals),
                            "packed_11_11_10" if compressed else "float3_vectors",
                            tuple(light_uv), "packed_normal_snorm16" if compressed else "float3_normal_float2_uv",
                            blob_size, hashlib.sha256(blob).hexdigest())


def decode_geometry(document, schemas, cancelled=lambda: False):
    layout = schemas.layout("ScenarioStructureBSP")
    light_layout = schemas.layout("ScenarioStructureBSPLightmap")
    material_layout = schemas.layout("ScenarioStructureBSPMaterial")
    geometries = []
    for region in _regions(document, schemas):
        inputs._check_cancel(cancelled)
        sf = layout.field("surfaces")
        sc, sp = _reflexive(region.read, region.root + sf.offset, 6)
        raw_surfaces = region.read(sp, sc * 6) if sc else b""
        surfaces = tuple(struct.iter_unpack("<3H", raw_surfaces))
        lf = layout.field("lightmaps")
        lc, lp = _reflexive(region.read, region.root + lf.offset, light_layout.bytes, maximum=65535)
        materials = []
        bitmap_field = layout.field("lightmaps bitmap")
        bitmap_datum = struct.unpack("<I", region.read(region.root + bitmap_field.offset + 12, 4))[0]
        _dependency(document, bitmap_datum, "bitm")
        for lightmap in range(lc):
            inputs._check_cancel(cancelled)
            address = lp + lightmap * light_layout.bytes
            page = struct.unpack("<h", region.read(address + light_layout.field("bitmap").offset, 2))[0]
            mc, mp = _reflexive(region.read, address + light_layout.field("materials").offset,
                                material_layout.bytes, maximum=65535)
            for index in range(mc):
                inputs._check_cancel(cancelled)
                raw = region.read(mp + index * material_layout.bytes, material_layout.bytes)
                materials.append(_material(region, schemas, raw, lightmap, page, index,
                                           surfaces, cancelled))
        counts = []
        for name in ("clusters", "cluster portals"):
            field = layout.field(name)
            record = schemas.layout(field.definition["struct"])
            count, _ = _reflexive(region.read, region.root + field.offset, record.bytes)
            counts.append(count)
        raw = document.data[region.file_offset:region.file_offset + region.bytes]
        geometries.append(BspGeometry(region.datum, surfaces, tuple(materials), bitmap_datum,
                                      counts[0], counts[1], region.bytes,
                                      hashlib.sha256(raw).hexdigest()))
    return tuple(geometries)
