"""Preserve source cluster visibility and every surface's complete owner set."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import math
import struct

from . import inputs, world


@dataclass(frozen=True)
class Subcluster:
    bounds: tuple
    surfaces: tuple[int, ...]


@dataclass(frozen=True)
class Cluster:
    index: int
    surfaces: tuple[int, ...]
    subclusters: tuple[Subcluster, ...]
    portals: tuple[int, ...]


@dataclass(frozen=True)
class Portal:
    front: int
    back: int
    plane: int
    flags: int
    vertices: tuple


@dataclass(frozen=True)
class VisibilityBsp:
    datum: int
    clusters: tuple[Cluster, ...]
    portals: tuple[Portal, ...]
    pvs_rows: tuple[int, ...] | None
    surface_owners: tuple[int, ...]
    source_pvs_sha256: str | None

    def visible_surfaces(self, eye_cluster):
        if type(eye_cluster) is not int or not 0 <= eye_cluster < len(self.clusters):
            raise inputs.InputError("Eye cluster is outside the source visibility table")
        if self.pvs_rows is None:
            raise inputs.InputError("Source PVS is absent; no implicit visibility replacement")
        row = self.pvs_rows[eye_cluster]
        return tuple(index for index, owners in enumerate(self.surface_owners)
                     if owners == 0 or owners & row)

    def summary(self):
        groups = set(self.surface_owners)
        return {"datum": self.datum, "clusters": len(self.clusters),
                "portals": len(self.portals), "surfaces": len(self.surface_owners),
                "owner_groups": len(groups),
                "unlisted_surfaces_preserved": self.surface_owners.count(0),
                "shared_surfaces": sum(mask.bit_count() > 1 for mask in self.surface_owners),
                "pvs_present": self.pvs_rows is not None,
                "source_pvs_sha256": self.source_pvs_sha256,
                "scope": "source PVS, portals and owner union; eye-cluster lookup not implemented"}


def _surface_list(region, address, schemas, field, surface_count):
    entry = schemas.layout(field.definition["struct"])
    if entry.bytes != 4:
        raise inputs.InputError("Unexpected source surface-index record")
    count, pointer = world._reflexive(region.read, address + field.offset, entry.bytes)
    raw = region.read(pointer, count * 4) if count else b""
    indices = tuple(row[0] for row in struct.iter_unpack("<i", raw))
    if any(index < 0 or index >= surface_count for index in indices):
        raise inputs.InputError("Cluster surface index exceeds the source geometry")
    return indices


def _pvs(region, bsp, cluster_count):
    field = bsp.field("cluster data")
    size, _, _, pointer, _ = struct.unpack("<5I", region.read(region.root + field.offset, 20))
    if size == 0 and pointer == 0:
        return None, None
    words = (cluster_count + 31) // 32
    required = cluster_count * words * 4
    if size < required or not pointer or size > 16 << 20:
        raise inputs.InputError("Source PVS descriptor is incomplete or exceeds its bound")
    data = region.read(pointer, size)
    rows = []
    mask = (1 << cluster_count) - 1
    for cluster in range(cluster_count):
        offset = cluster * words * 4
        rows.append(int.from_bytes(data[offset:offset + words * 4], "little") & mask)
    return tuple(rows), hashlib.sha256(data).hexdigest()


def decode_visibility(document, schemas, cancelled=lambda: False):
    bsp = schemas.layout("ScenarioStructureBSP")
    cl = schemas.layout("ScenarioStructureBSPCluster")
    sub = schemas.layout("ScenarioStructureBSPSubcluster")
    portal_layout = schemas.layout("ScenarioStructureBSPClusterPortal")
    result = []
    for region in world._regions(document, schemas):
        inputs._check_cancel(cancelled)
        sc, _ = world._reflexive(region.read, region.root + bsp.field("surfaces").offset, 6)
        cc, cp = world._reflexive(region.read, region.root + bsp.field("clusters").offset,
                                  cl.bytes, maximum=4096)
        pc, pp = world._reflexive(region.read, region.root + bsp.field("cluster portals").offset,
                                  portal_layout.bytes, maximum=65535)
        owners, clusters = [0] * sc, []
        for index in range(cc):
            inputs._check_cancel(cancelled)
            address = cp + index * cl.bytes
            members = set(_surface_list(region, address, schemas, cl.field("surface indices"), sc))
            sub_field = cl.field("subclusters")
            nc, np = world._reflexive(region.read, address + sub_field.offset, sub.bytes, maximum=65535)
            subclusters = []
            for child in range(nc):
                inputs._check_cancel(cancelled)
                child_address = np + child * sub.bytes
                bounds = tuple(struct.unpack("<2f", region.read(child_address + sub.field(name).offset, 8))
                               for name in ("world bounds x", "world bounds y", "world bounds z"))
                if any(not math.isfinite(v) for pair in bounds for v in pair) or any(a > b for a, b in bounds):
                    raise inputs.InputError("Invalid source subcluster bounds")
                indices = _surface_list(region, child_address, schemas, sub.field("surface indices"), sc)
                members.update(indices)
                subclusters.append(Subcluster(bounds, indices))
            portal_field = cl.field("portals")
            portal_record = schemas.layout(portal_field.definition["struct"])
            if portal_record.bytes != 2:
                raise inputs.InputError("Unexpected source portal-index record")
            count, pointer = world._reflexive(region.read, address + portal_field.offset, 2, maximum=65535)
            raw = region.read(pointer, count * 2) if count else b""
            portal_indices = tuple(value[0] for value in struct.iter_unpack("<h", raw))
            if any(portal < 0 or portal >= pc for portal in portal_indices):
                raise inputs.InputError("Cluster references an invalid source portal")
            for surface in members:
                owners[surface] |= 1 << index
            clusters.append(Cluster(index, tuple(sorted(members)), tuple(subclusters), portal_indices))
        portals = []
        for index in range(pc):
            inputs._check_cancel(cancelled)
            address = pp + index * portal_layout.bytes
            front = struct.unpack("<h", region.read(address + portal_layout.field("front cluster").offset, 2))[0]
            back = struct.unpack("<h", region.read(address + portal_layout.field("back cluster").offset, 2))[0]
            if any(value < -1 or value >= cc for value in (front, back)):
                raise inputs.InputError("Portal cluster reference is invalid")
            plane = struct.unpack("<i", region.read(address + portal_layout.field("plane index").offset, 4))[0]
            flags = struct.unpack("<I", region.read(address + portal_layout.field("flags").offset, 4))[0]
            field = portal_layout.field("vertices")
            vertex = schemas.layout(field.definition["struct"])
            if vertex.bytes != 12:
                raise inputs.InputError("Unexpected portal vertex record")
            count, pointer = world._reflexive(region.read, address + field.offset, vertex.bytes, maximum=1024)
            raw = region.read(pointer, count * 12) if count else b""
            vertices = tuple(struct.iter_unpack("<3f", raw))
            if any(not math.isfinite(v) for point in vertices for v in point):
                raise inputs.InputError("Portal vertex is non-finite")
            portals.append(Portal(front, back, plane, flags, vertices))
        rows, digest = _pvs(region, bsp, cc)
        result.append(VisibilityBsp(region.datum, tuple(clusters), tuple(portals), rows,
                                    tuple(owners), digest))
    return tuple(result)
