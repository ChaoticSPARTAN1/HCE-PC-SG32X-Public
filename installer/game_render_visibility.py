"""Build optional source-cluster visibility data for renderer experiments."""
from collections import defaultdict
import hashlib
import struct

from . import inputs


MAGIC = 0x50565331
TERMINAL = 0x80000000
UNKNOWN = 0xFFFFFFFF
HEADER_BYTES = 32
MAX_PACKET_BYTES = 4 << 20


def bake_source_visibility(geometry, visibility, collision, cancelled=lambda: False):
    """Return (packet, receipt). A map without source PVS returns (None, receipt)."""
    if geometry.datum != visibility.datum or geometry.datum != collision.datum or len(collision.trees) != 1:
        raise inputs.InputError('Visibility requires one matching geometry, cluster and partition source')
    faces = len(geometry.surfaces)
    clusters = len(visibility.clusters)
    if len(visibility.surface_owners) != faces or not 0 < faces <= 65535 or not 0 < clusters <= 4096:
        raise inputs.InputError('Visibility surface or cluster array exceeds its target bound')
    if visibility.pvs_rows is None:
        return None, {'included': False, 'reason': 'Source PVS absent'}
    if len(visibility.pvs_rows) != clusters:
        raise inputs.InputError('Source PVS does not have one row per cluster')

    tree = collision.trees[0]
    node_count, plane_count = len(tree.nodes3d), len(tree.planes)
    row_bytes = (faces + 7) // 8
    row_offset = HEADER_BYTES + node_count * 12 + plane_count * 16
    total = row_offset + clusters * row_bytes
    if not 0 < node_count <= 65535 or not 0 < plane_count <= 65535 or total > MAX_PACKET_BYTES:
        raise inputs.InputError('Visibility partition or packet exceeds its target bound')

    def child_target(child):
        if child == UNKNOWN:
            return UNKNOWN
        if not child & TERMINAL:
            if child >= node_count:
                raise inputs.InputError('Visibility partition has an invalid child node')
            return child
        leaf = child & ~TERMINAL
        if leaf >= len(collision.render_leaf_clusters):
            return UNKNOWN
        cluster = collision.render_leaf_clusters[leaf]
        if cluster < 0:
            return UNKNOWN
        if cluster >= clusters:
            raise inputs.InputError('Visibility leaf cluster exceeds the source cluster array')
        return TERMINAL | cluster

    data = bytearray(struct.pack('>8I', MAGIC, total, faces, clusters, node_count, plane_count, row_offset, 0))
    for plane, back, front in tree.nodes3d:
        inputs._check_cancel(cancelled)
        if not 0 <= plane < plane_count:
            raise inputs.InputError('Visibility partition has an invalid plane index')
        data.extend(struct.pack('>3I', plane, child_target(back), child_target(front)))

    for x, y, z, distance in tree.planes:
        inputs._check_cancel(cancelled)
        normal = tuple(round(value * (1 << 30)) for value in (x, y, z))
        fixed_distance = round(distance * 65536)
        if (any(abs(value) > 1 << 30 for value in normal) or
                sum(map(abs, normal)) > 0x7FFFFFFF or abs(fixed_distance) > 1 << 27):
            raise inputs.InputError('Visibility plane exceeds its fixed-point arithmetic bound')
        data.extend(struct.pack('>4i', *normal, fixed_distance))

    groups = defaultdict(int)
    cluster_mask = (1 << clusters) - 1
    for face, owners in enumerate(visibility.surface_owners):
        inputs._check_cancel(cancelled)
        if not 0 <= owners <= cluster_mask:
            raise inputs.InputError('Surface owner mask refers to an invalid source cluster')
        groups[owners] |= 1 << face
    unlisted = groups.pop(0, 0)
    retained = []
    for cluster, row in enumerate(visibility.pvs_rows):
        inputs._check_cancel(cancelled)
        if not 0 <= row <= cluster_mask:
            raise inputs.InputError('Source PVS row exceeds its cluster domain')
        visible = row | (1 << cluster)
        included = unlisted
        for owners, group_faces in groups.items():
            if owners & visible:
                included |= group_faces
        data.extend(included.to_bytes(row_bytes, 'little'))
        retained.append(included.bit_count())
    if len(data) != total:
        raise inputs.InputError('Visibility packet extent differs from its header')
    packet = bytes(data)
    return packet, {
        'included': True, 'format': 'PVS1', 'bytes': total,
        'packet_sha256': hashlib.sha256(packet).hexdigest(),
        'source_pvs_sha256': visibility.source_pvs_sha256,
        'source_bsp_datum': geometry.datum, 'faces': faces, 'clusters': clusters,
        'source_unlisted_faces_preserved': unlisted.bit_count(),
        'min_candidates': min(retained), 'max_candidates': max(retained),
        'scope': 'Conservative source PVS candidate rows. Runtime portal/occlusion and visual parity require separate tests.',
    }
