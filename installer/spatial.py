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
    if magic == 0x42564832:
        if (version != 2 or size != len(data) or not faces or not nodes or indices != faces or
                node_offset != 64 or index_offset != 64 + nodes * 28 or size != index_offset + faces * 2 or
                not 1 <= leaf_size <= 64):
            raise inputs.InputError("Compact BVH2 dimensions are invalid")
        return bytes(data)
    if magic == 0x42564833:
        cone_off, node_pvs_off, cluster_pvs_off, cluster_count, max_leaf, meta_off = header[9:15]
        core_end = (index_offset + faces * 2 + 3) & ~3
        expected_size = core_end
        if cone_off:
            if cone_off != expected_size:
                raise inputs.InputError("BVH3 cone offset is invalid")
            expected_size = cone_off + nodes * 4
        if cluster_count:
            if node_pvs_off != expected_size or cluster_pvs_off != node_pvs_off + nodes * 8:
                raise inputs.InputError("BVH3 PVS offsets are invalid")
            expected_size = cluster_pvs_off + cluster_count * 8
        elif node_pvs_off or cluster_pvs_off:
            raise inputs.InputError("BVH3 PVS offsets must be zero without clusters")
        if meta_off:
            if meta_off != expected_size:
                raise inputs.InputError("BVH3 metadata offset is invalid")
            expected_size = (meta_off + nodes * 2 + 3) & ~3
        if (version not in (2, 3) or size != len(data) or not faces or not nodes or indices != faces or
                node_offset != 64 or index_offset != 64 + nodes * 28 or size != expected_size or
                (max_leaf and not 1 <= max_leaf <= 64) or header[15]):
            raise inputs.InputError("BVH3 dimensions are invalid")
        return bytes(data)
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


def _world_face_triangles(world_packet, expected_faces, cancelled):
    """Extract per-face Q16 vertex triples and any WLD9 uncullable face flags."""
    if len(world_packet) < 64:
        raise inputs.InputError("World packet is truncated before BVH3 culling attachment")
    header = struct.unpack_from(">16I", world_packet)
    magic, version, size, vertices, faces = header[:5]
    vertex_off, face_off = header[7], header[8]
    if version != 1 or size != len(world_packet) or faces != expected_faces:
        raise inputs.InputError("World packet disagrees with BVH face count")
    uncullable = set()
    if magic == 0x574C4435:
        points = [struct.unpack_from(">3i", world_packet, vertex_off + i * 28) for i in range(vertices)]
        triangles = []
        for idx, (a, b, c, _) in enumerate(
                struct.iter_unpack(">4I", memoryview(world_packet)[face_off:face_off + faces * 16])):
            if not idx & 255:
                inputs._check_cancel(cancelled)
            triangles.append((points[a], points[b], points[c]))
        return triangles, uncullable
    if magic in (0x574C4436, 0x574C4437, 0x574C4438):
        pos_count = header[14]
        points = list(struct.iter_unpack(">3i", memoryview(world_packet)[64:64 + pos_count * 12]))
        triangles = []
        for idx, (a, b, c, _) in enumerate(
                struct.iter_unpack(">4I", memoryview(world_packet)[face_off:face_off + faces * 16])):
            if not idx & 255:
                inputs._check_cancel(cancelled)
            triangles.append((points[a >> 16], points[b >> 16], points[c >> 16]))
        return triangles, uncullable
    if magic == 0x574C4439:
        points = list(struct.iter_unpack(">3i", memoryview(world_packet)[64:64 + vertices * 12]))
        triangles = []
        for idx, row in enumerate(
                struct.iter_unpack(">3HBBbbbBi", memoryview(world_packet)[face_off:face_off + faces * 16])):
            if not idx & 255:
                inputs._check_cancel(cancelled)
            p0, p1, p2, _, flags = row[:5]
            triangles.append((points[p0], points[p1], points[p2]))
            if flags & 1:
                uncullable.add(idx)
        return triangles, uncullable
    raise inputs.InputError("Unsupported world packet magic before BVH3 culling attachment")


def _texture_face_colors(texture_packet, expected_faces, cancelled):
    """Extract per-face mean RGB555 color from TXP5 baked charts and opaque palette RGB555."""
    if texture_packet is None:
        return None, None, frozenset()
    if not isinstance(texture_packet, (bytes, bytearray, memoryview)) or len(texture_packet) < 64:
        raise inputs.InputError("Texture packet header is truncated before BVH3 metadata attachment")
    header = struct.unpack_from(">10I", texture_packet)
    magic, _, length, faces, size, palette, face_off, pal_off, pix_off, _ = header
    if length != len(texture_packet) or faces != expected_faces or not 1 <= palette <= 252:
        raise inputs.InputError("Texture packet disagrees with BVH face count or palette bounds")
    pal_words = struct.unpack_from(f">{palette}H", texture_packet, pal_off)
    pal_rgb = tuple(((w & 31), ((w >> 5) & 31), ((w >> 10) & 31)) for w in pal_words)
    uncullable = set()
    face_rgb = [None] * faces
    if magic == 0x54585035:  # TXP5
        if size not in (16, 32):
            raise inputs.InputError("TXP5 patch size is invalid")
        chart_bytes = size * size
        step = 2 if size == 16 else 4
        sample_offsets = tuple(y * size + x for y in range(0, size, step) for x in range(0, size - y, step))
        mv = memoryview(texture_packet)
        chart_cache = {}
        for idx, (face, flags, flat, base_off, baked_off) in enumerate(
                struct.iter_unpack(">5I", mv[face_off:face_off + faces * 20])):
            if not idx & 255:
                inputs._check_cancel(cancelled)
            if face != idx:
                raise inputs.InputError("TXP5 face index order is invalid")
            if (flags & 1) or base_off == 0xFFFFFFFF or baked_off == 0xFFFFFFFF:
                uncullable.add(idx)
                continue
            cached = chart_cache.get(baked_off)
            if cached is None:
                if baked_off < pix_off or baked_off + chart_bytes > length:
                    raise inputs.InputError("TXP5 baked chart offset is out of range")
                sr = sg = sb = cnt = 0
                for off in sample_offsets:
                    c = mv[baked_off + off]
                    if 0 < c < palette:
                        r, g, b = pal_rgb[c]
                        sr += r
                        sg += g
                        sb += b
                        cnt += 1
                if cnt:
                    cached = (sr / cnt, sg / cnt, sb / cnt)
                elif 0 < flat < palette:
                    cached = pal_rgb[flat]
                chart_cache[baked_off] = cached
            face_rgb[idx] = cached
        return face_rgb, pal_rgb, frozenset(uncullable)
    if magic == 0x42545831:  # BTX1 (directory only)
        mv = memoryview(texture_packet)
        for idx, (flags, flat, base_chart, baked_chart) in enumerate(
                struct.iter_unpack(">BBHH", mv[face_off:face_off + faces * 6])):
            if not idx & 255:
                inputs._check_cancel(cancelled)
            if (flags & 1) or base_chart == 0xFFFF or baked_chart == 0xFFFF:
                uncullable.add(idx)
                continue
            if 0 < flat < palette:
                face_rgb[idx] = pal_rgb[flat]
        return face_rgb, pal_rgb, frozenset(uncullable)
    raise inputs.InputError("Unsupported texture packet magic before BVH3 metadata attachment")


def _face_size_q8(v0, v1, v2):
    """Quantize 3D maximum edge length (Q16 vertices) into 1..255 (16 = 1.0 world unit)."""
    e1x, e1y, e1z = v2[0] - v0[0], v2[1] - v0[1], v2[2] - v0[2]
    e2x, e2y, e2z = v1[0] - v0[0], v1[1] - v0[1], v1[2] - v0[2]
    e3x, e3y, e3z = v2[0] - v1[0], v2[1] - v1[1], v2[2] - v1[2]
    max_edge_sq = max(
        e1x * e1x + e1y * e1y + e1z * e1z,
        e2x * e2x + e2y * e2y + e2z * e2z,
        e3x * e3x + e3y * e3y + e3z * e3z,
    )
    return min(255, max(1, math.ceil(math.sqrt(max_edge_sq) / 4096.0)))


def attach_bvh3_culling(bvh_packet, world_packet, vis_pvs_rows=None, face_clusters=None,
                        masked_faces=frozenset(), cancelled=lambda: False, *, texture_packet=None):
    """Upgrade a BVH1/BVH2/BVH3 packet to BVH3 with normal cones, PVS masks, and per-node metadata."""
    base = compact_bvh(bvh_packet, cancelled)
    if base[:4] == b"BVH1":
        return base
    header = list(struct.unpack_from(">16I", base))
    faces, nodes, _, _, index_offset, max_depth = header[3:9]
    max_leaf = header[13] if base[:4] == b"BVH3" else header[9]
    packed_nodes_bytes = bytes(base[64:index_offset])
    packed_indices_bytes = bytes(base[index_offset:index_offset + faces * 2])
    raw_nodes = list(struct.iter_unpack(">6i2H", packed_nodes_bytes))
    face_indices = list(struct.unpack(f">{faces}H", packed_indices_bytes))

    triangles, wld_uncullable = _world_face_triangles(world_packet, faces, cancelled)
    face_sizes = [_face_size_q8(v0, v1, v2) for v0, v1, v2 in triangles]
    for n in range(nodes):
        if not n & 255:
            inputs._check_cancel(cancelled)
        first, second = raw_nodes[n][6], raw_nodes[n][7]
        if second & 0x8000:
            count = second & 0x7FFF
            face_indices[first:first + count] = sorted(
                face_indices[first:first + count],
                key=lambda f: (-face_sizes[f], f),
            )
    packed_indices_bytes = struct.pack(f">{faces}H", *face_indices)
    face_rgb, pal_rgb, tex_uncullable = _texture_face_colors(texture_packet, faces, cancelled)
    uncullable = set(masked_faces) | wld_uncullable
    splat_blocked = uncullable | tex_uncullable

    # Precompute outward front-facing unit normals N = normalize((v2 - v0) x (v1 - v0)) and 2*area.
    face_normals = [None] * faces
    face_areas = [0.0] * faces
    for idx, (v0, v1, v2) in enumerate(triangles):
        if not idx & 255:
            inputs._check_cancel(cancelled)
        if idx in uncullable:
            continue
        e1x, e1y, e1z = v2[0] - v0[0], v2[1] - v0[1], v2[2] - v0[2]
        e2x, e2y, e2z = v1[0] - v0[0], v1[1] - v0[1], v1[2] - v0[2]
        cx = e1y * e2z - e1z * e2y
        cy = e1z * e2x - e1x * e2z
        cz = e1x * e2y - e1y * e2x
        length = math.sqrt(cx * cx + cy * cy + cz * cz)
        if length > 0.0:
            face_normals[idx] = (cx / length, cy / length, cz / length)
            face_areas[idx] = length

    # Bottom-up normal cone computation.
    node_spans = [None] * nodes
    node_uncullable = [False] * nodes
    node_normal_sum = [(0.0, 0.0, 0.0)] * nodes
    cones = [(0, 0, 0, 127)] * nodes

    for n in range(nodes - 1, -1, -1):
        if not n & 255:
            inputs._check_cancel(cancelled)
        first, second = raw_nodes[n][6], raw_nodes[n][7]
        if second & 0x8000:
            count = second & 0x7FFF
            span = (first, first + count)
            node_spans[n] = span
            sx = sy = sz = 0.0
            bad = False
            for pos in range(first, first + count):
                nf = face_normals[face_indices[pos]]
                if nf is None:
                    bad = True
                    break
                sx += nf[0]
                sy += nf[1]
                sz += nf[2]
            node_uncullable[n] = bad
            node_normal_sum[n] = (sx, sy, sz)
        else:
            sa, sb = node_spans[first], node_spans[second]
            if (isinstance(sa, tuple) and len(sa) == 2 and isinstance(sb, tuple) and len(sb) == 2 and
                    sa[1] == sb[0]):
                node_spans[n] = (sa[0], sb[1])
            elif (isinstance(sa, tuple) and len(sa) == 2 and isinstance(sb, tuple) and len(sb) == 2 and
                    sb[1] == sa[0]):
                node_spans[n] = (sb[0], sa[1])
            else:
                list_a = list(range(sa[0], sa[1])) if isinstance(sa, tuple) else sa
                list_b = list(range(sb[0], sb[1])) if isinstance(sb, tuple) else sb
                node_spans[n] = list_a + list_b
            bad = node_uncullable[first] or node_uncullable[second]
            node_uncullable[n] = bad
            if not bad:
                a_sum, b_sum = node_normal_sum[first], node_normal_sum[second]
                node_normal_sum[n] = (a_sum[0] + b_sum[0], a_sum[1] + b_sum[1], a_sum[2] + b_sum[2])

        if node_uncullable[n]:
            cones[n] = (0, 0, 0, 127)
            continue
        sx, sy, sz = node_normal_sum[n]
        slen = math.sqrt(sx * sx + sy * sy + sz * sz)
        if slen < 1e-9:
            cones[n] = (0, 0, 0, 127)
            continue
        cx = max(-127, min(127, round((sx / slen) * 127.0)))
        cy = max(-127, min(127, round((sy / slen) * 127.0)))
        cz = max(-127, min(127, round((sz / slen) * 127.0)))
        qlen = math.sqrt(cx * cx + cy * cy + cz * cz)
        if qlen < 1.0:
            cones[n] = (0, 0, 0, 127)
            continue
        qnx, qny, qnz = cx / qlen, cy / qlen, cz / qlen
        span = node_spans[n]
        positions = range(span[0], span[1]) if isinstance(span, tuple) else span
        min_dot = 1.0
        for pos in positions:
            nf = face_normals[face_indices[pos]]
            dot = qnx * nf[0] + qny * nf[1] + qnz * nf[2]
            if dot < min_dot:
                min_dot = dot
        if min_dot <= 0.1:
            cones[n] = (0, 0, 0, 127)
            continue
        sin_half = math.sqrt(max(0.0, 1.0 - min_dot * min_dot))
        if sin_half + 0.04 >= 0.96:
            cones[n] = (0, 0, 0, 127)
            continue
        sin_q7 = math.ceil(max(qlen, 127.0) * (sin_half + 0.04))
        if sin_q7 >= 127:
            cones[n] = (0, 0, 0, 127)
        else:
            cones[n] = (cx, cy, cz, sin_q7)

    # 64-bit Cluster PVS bucket masks.
    cluster_count = 0
    node_pvs_bytes = b""
    cluster_pvs_bytes = b""
    if vis_pvs_rows is not None and len(vis_pvs_rows) > 0 and face_clusters is not None:
        if len(face_clusters) != faces:
            raise inputs.InputError("Visibility face cluster table disagrees with BVH face count")
        cluster_count = len(vis_pvs_rows)

        def bucket(cluster_id):
            return (cluster_id * 64) // cluster_count if cluster_count > 64 else cluster_id

        cluster_masks = []
        for c in range(cluster_count):
            inputs._check_cancel(cancelled)
            row = vis_pvs_rows[c] | (1 << c)
            cmask = 0
            bits = row
            while bits:
                lsb = bits & -bits
                v = lsb.bit_length() - 1
                if v < cluster_count:
                    cmask |= 1 << bucket(v)
                bits ^= lsb
            cluster_masks.append(cmask)

        face_masks = [0] * faces
        for idx, owners in enumerate(face_clusters):
            if not idx & 255:
                inputs._check_cancel(cancelled)
            if isinstance(owners, int):
                if owners == 0:
                    face_masks[idx] = 0xFFFFFFFFFFFFFFFF
                else:
                    fmask = 0
                    bits = owners
                    while bits:
                        lsb = bits & -bits
                        c = lsb.bit_length() - 1
                        if c < cluster_count:
                            fmask |= 1 << bucket(c)
                        bits ^= lsb
                    face_masks[idx] = fmask if fmask else 0xFFFFFFFFFFFFFFFF
            else:
                fmask = 0
                for c in owners:
                    if 0 <= c < cluster_count:
                        fmask |= 1 << bucket(c)
                face_masks[idx] = fmask if fmask else 0xFFFFFFFFFFFFFFFF

        node_pvs = [0] * nodes
        for n in range(nodes - 1, -1, -1):
            first, second = raw_nodes[n][6], raw_nodes[n][7]
            if second & 0x8000:
                count = second & 0x7FFF
                mask = 0
                for pos in range(first, first + count):
                    mask |= face_masks[face_indices[pos]]
                node_pvs[n] = mask
            else:
                node_pvs[n] = node_pvs[first] | node_pvs[second]

        node_pvs_bytes = struct.pack(f">{nodes}Q", *node_pvs)
        cluster_pvs_bytes = struct.pack(f">{cluster_count}Q", *cluster_masks)
    elif base[:4] == b"BVH3" and header[12]:
        cluster_count = header[12]
        node_pvs_bytes = bytes(base[header[10]:header[10] + nodes * 8])
        cluster_pvs_bytes = bytes(base[header[11]:header[11] + cluster_count * 8])

    # Per-node 2-byte metadata: (dom_color, flags).
    # Branch flags: bits 0..1 = split axis (0=X,1=Y,2=Z), bit 2 = 1 if center_left > center_right,
    #               bit 3 (0x08) = solid opaque cohesive subtree (<= 48 faces, spread <= 12) for <= 2x2 splat,
    #               bit 4 (0x10) = strictly uniform subtree (<= 48 opaque faces, zero masked, spread <= 6) for <= 3x3 splat.
    # Leaf flags: bit 3 (0x08) = solid opaque leaf eligible for distant <= 2x2 splat,
    #             bit 4 (0x10) = strictly uniform leaf (<= 48 opaque faces, zero masked, spread <= 6) for <= 3x3 splat.
    meta_bytes = bytearray(nodes * 2)
    nearest_cache = {}
    pal_count = len(pal_rgb) if pal_rgb is not None else 0

    def nearest_palette(mr, mg, mb):
        key = (round(mr * 2.0), round(mg * 2.0), round(mb * 2.0))
        best = nearest_cache.get(key)
        if best is None:
            best = 1
            best_d = 1e9
            for ci in range(1, pal_count):
                pr, pg, pb = pal_rgb[ci]
                dr = mr - pr
                dg = mg - pg
                db = mb - pb
                d = dr * dr + dg * dg + db * db
                if d < best_d:
                    best_d = d
                    best = ci
            nearest_cache[key] = best
        return best

    node_face_count = [0] * nodes
    node_solid = [False] * nodes
    node_rgb_stats = [(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)] * nodes

    for n in range(nodes - 1, -1, -1):
        if not n & 255:
            inputs._check_cancel(cancelled)
        first, second = raw_nodes[n][6], raw_nodes[n][7]
        if second & 0x8000:
            count = second & 0x7FFF
            node_face_count[n] = count
            dom_color = 0xFF
            flags = 0
            if face_rgb is not None and pal_count > 1 and count:
                sr = sg = sb = sw = sr2 = sg2 = sb2 = 0.0
                solid = True
                for pos in range(first, first + count):
                    f = face_indices[pos]
                    if f in splat_blocked or face_normals[f] is None or face_rgb[f] is None:
                        solid = False
                        break
                    w = face_areas[f]
                    if w <= 0.0:
                        solid = False
                        break
                    r, g, b = face_rgb[f]
                    sr += r * w
                    sg += g * w
                    sb += b * w
                    sw += w
                    sr2 += r * r * w
                    sg2 += g * g * w
                    sb2 += b * b * w
                if solid and sw > 0.0:
                    node_solid[n] = True
                    node_rgb_stats[n] = (sr, sg, sb, sw, sr2, sg2, sb2)
                    mr, mg, mb = sr / sw, sg / sw, sb / sw
                    best = nearest_palette(mr, mg, mb)
                    if 1 <= best <= 251:
                        dom_color = best
                        flags = 0x08
                        if count <= 48:
                            var = (max(0.0, sr2 / sw - mr * mr) +
                                   max(0.0, sg2 / sw - mg * mg) +
                                   max(0.0, sb2 / sw - mb * mb))
                            if var <= 36.0:
                                flags |= 0x10
            meta_bytes[n * 2] = dom_color
            meta_bytes[n * 2 + 1] = flags
        else:
            left = raw_nodes[first]
            right = raw_nodes[second]
            d0 = (right[0] + right[3]) - (left[0] + left[3])
            d1 = (right[1] + right[4]) - (left[1] + left[4])
            d2 = (right[2] + right[5]) - (left[2] + left[5])
            a0, a1, a2 = abs(d0), abs(d1), abs(d2)
            if a0 >= a1 and a0 >= a2:
                axis, delta = 0, d0
            elif a1 >= a2:
                axis, delta = 1, d1
            else:
                axis, delta = 2, d2
            flip = 1 if delta < 0 else 0
            dom_color = 0xFF
            flags = axis | (flip << 2)
            fc = node_face_count[first] + node_face_count[second]
            node_face_count[n] = fc
            if fc <= 48 and node_solid[first] and node_solid[second]:
                a_st = node_rgb_stats[first]
                b_st = node_rgb_stats[second]
                sr = a_st[0] + b_st[0]
                sg = a_st[1] + b_st[1]
                sb = a_st[2] + b_st[2]
                sw = a_st[3] + b_st[3]
                sr2 = a_st[4] + b_st[4]
                sg2 = a_st[5] + b_st[5]
                sb2 = a_st[6] + b_st[6]
                if sw > 0.0:
                    node_solid[n] = True
                    node_rgb_stats[n] = (sr, sg, sb, sw, sr2, sg2, sb2)
                    mr, mg, mb = sr / sw, sg / sw, sb / sw
                    var = (max(0.0, sr2 / sw - mr * mr) +
                           max(0.0, sg2 / sw - mg * mg) +
                           max(0.0, sb2 / sw - mb * mb))
                    if var <= 144.0:
                        best = nearest_palette(mr, mg, mb)
                        if 1 <= best <= 251:
                            dom_color = best
                            flags |= 0x08
                            if var <= 36.0:
                                flags |= 0x10
            meta_bytes[n * 2] = dom_color
            meta_bytes[n * 2 + 1] = flags

    core_raw_end = index_offset + len(packed_indices_bytes)
    cone_offset = (core_raw_end + 3) & ~3
    pad0 = bytes(cone_offset - core_raw_end)
    cone_bytes = b"".join(struct.pack(">4b", *cone) for cone in cones)
    if cluster_count:
        node_pvs_offset = cone_offset + len(cone_bytes)
        cluster_pvs_offset = node_pvs_offset + len(node_pvs_bytes)
        meta_offset = cluster_pvs_offset + len(cluster_pvs_bytes)
    else:
        node_pvs_offset = 0
        cluster_pvs_offset = 0
        meta_offset = cone_offset + len(cone_bytes)
    meta_end = (meta_offset + len(meta_bytes) + 3) & ~3
    pad_meta = bytes(meta_end - (meta_offset + len(meta_bytes)))
    total = meta_end

    out_header = struct.pack(
        ">16I", 0x42564833, 3, total, faces, nodes, faces, 64, index_offset, max_depth,
        cone_offset, node_pvs_offset, cluster_pvs_offset, cluster_count, max_leaf, meta_offset, 0,
    )
    return (out_header + packed_nodes_bytes + packed_indices_bytes + pad0 +
            cone_bytes + node_pvs_bytes + cluster_pvs_bytes + bytes(meta_bytes) + pad_meta)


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


def _tree(bounds, centers, leaf_size, cancelled, *, area_split=True, face_sizes=None):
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
            if face_sizes is not None:
                ordered.extend(sorted(faces, key=lambda f: (-face_sizes[f], f)))
            else:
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


def build_world_bvh(data, cancelled=lambda: False, *, leaf_size=8):
    """Index the exact quantized target triangles, retaining every source face ID."""
    if type(leaf_size) is not int or not 1 <= leaf_size <= 64:
        raise inputs.InputError("Source hierarchy requires a leaf batch size 1..64")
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
    bounds, centers, face_sizes = [], [], []
    for face in range(faces):
        if not face & 255:
            inputs._check_cancel(cancelled)
        indices = struct.unpack_from(">3I", data, face_offset + face * 16)
        if max(indices) >= vertices:
            raise inputs.InputError("World face index exceeds hierarchy vertex storage")
        p0, p1, p2 = points[indices[0]], points[indices[1]], points[indices[2]]
        axes = tuple(zip(p0, p1, p2))
        bounds.append(tuple(map(min, axes)) + tuple(map(max, axes)))
        centers.append(tuple(map(sum, axes)))
        face_sizes.append(_face_size_q8(p0, p1, p2))
    return _tree(bounds, centers, leaf_size, cancelled, face_sizes=face_sizes)
