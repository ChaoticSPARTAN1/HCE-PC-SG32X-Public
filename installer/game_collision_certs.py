"""Derive outward-rounded capsule separating planes from owned collision BSP cells.

Every record is a nonnegative weighted sum of the halfspaces on one unique
root-to-solid path. Search samples select promising records; only the exact
halfspace proof can admit a record. A missing record leaves the source BSP's
conservative capsule test in effect.
"""

from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations
import hashlib
import math
import struct
import zlib

from . import inputs


ONE = 1 << 30
UNIT = 1 << 16
DOMAIN = (2048 + 5 + 8) * UNIT
SOLID = 0xffffffff
FREE = 0x80000000
PAIRS = ((1, 1), (1, 3), (3, 1), (1, 7), (7, 1), (1, 2), (2, 1), (1, 5), (5, 1))
TRIPLES = ((1, 1, 1), (2, 1, 1), (1, 2, 1), (1, 1, 2), (1, 3, 3), (3, 1, 3), (3, 3, 1))


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


@dataclass(frozen=True)
class Axis:
    normal: tuple
    norm: int
    limit: int

    def separates(self, point, radius, half):
        return _dot(self.normal, point) > self.limit + self.norm * radius + half * abs(self.normal[2])


@dataclass(frozen=True)
class Constraint:
    plane: int
    sign: int
    projection: int
    normal: tuple


def _certify(constraints, weights, planes, originals, cache):
    # The target coefficients and source IEEE floats can differ. Bound that
    # difference over every permitted center, radius and vertical spine.
    axis = tuple(sum(w * row.normal[j] for row, w in zip(constraints, weights)) for j in range(3))
    peak = max(map(abs, axis))
    if not peak:
        return None
    limit = 0
    for row, w in zip(constraints, weights):
        key = row.plane, row.sign
        if key not in cache:
            source = originals[row.plane]
            target_limit = row.sign * planes[row.plane][3] * ONE
            original_limit = Fraction(source[3]) * row.sign * ONE * UNIT
            error = sum(abs(n - Fraction(s) * row.sign * ONE) for n, s in zip(row.normal, source[:3]))
            cache[key] = target_limit + math.ceil(error * DOMAIN + max(0, original_limit - target_limit))
        limit += w * cache[key]
    divisor = max(1, Fraction(peak, ONE))
    exact = tuple(Fraction(n, divisor) for n in axis)
    axis = tuple(round(n) for n in exact)
    limit = math.ceil(Fraction(limit, divisor) + DOMAIN * sum(abs(n - v) for n, v in zip(axis, exact)))
    if abs(limit) > 1 << 60:
        return None
    square = _dot(axis, axis)
    norm = math.isqrt(square)
    if norm * norm < square:
        norm += 1
    while max(map(abs, axis)) * 2 <= ONE and norm * 2 < 1 << 31 and abs(limit) * 2 < 1 << 60:
        axis = tuple(2 * n for n in axis)
        norm *= 2
        limit *= 2
    return Axis(axis, norm, limit)


def _combined_axis(rows, weights, planes, originals):
    # Keep the two complete ancestral inequalities separate until both have
    # been projected onto one wire normal. Taking maxima per input plane can
    # overestimate the union when their coefficient errors have opposite signs.
    target = tuple(sum(w*r.normal[j] for r,w in zip(rows, weights)) for j in range(3))
    peak = max(map(abs, target))
    if not peak:
        return None
    scale = Fraction(ONE, peak)
    axis = tuple(round(n*scale) for n in target)
    target_b = sum(w*r.sign*planes[r.plane][3]*ONE for r,w in zip(rows, weights))*scale
    target_err = sum(abs(n-x*scale) for n,x in zip(axis, target))
    original = tuple(sum(w*r.sign*Fraction(originals[r.plane][j])*ONE for r,w in zip(rows, weights)) for j in range(3))
    original_b = sum(w*r.sign*Fraction(originals[r.plane][3])*ONE*UNIT for r,w in zip(rows,weights))*scale
    source_err = sum(abs(n-x*scale) for n,x in zip(axis, original))
    limit = math.ceil(max(target_b+DOMAIN*target_err, original_b+DOMAIN*source_err))
    if abs(limit)>1<<60:
        return None
    norm=math.isqrt(_dot(axis,axis)-1)+1
    return Axis(axis,norm,limit)


def _source_enclosure(planes, originals, margin, cancelled):
    # If a nominal capsule meets the source halfspace, some point inside it
    # witnesses that contact. Bound the plane error at that point, then project
    # the radius and spine onto the fixed normal as in the native broad phase.
    maximum = 0
    for fixed, original in zip(planes, originals):
        inputs._check_cancel(cancelled)
        normal = fixed[:3]
        error = sum(abs(n - ONE * Fraction(v)) for n, v in zip(normal, original[:3])) * DOMAIN
        error += abs(fixed[3] * ONE - Fraction(original[3]) * ONE * UNIT)
        square = _dot(normal, normal)
        if not square:
            return False, None
        norm = math.isqrt(square - 1) + 1
        maximum = max(maximum, math.ceil(error + 4 * UNIT * max(0, norm - ONE)))
    return maximum <= margin * ONE, maximum


def _source_axis(rows, weights, originals):
    # A nonnegative sum of the exact authored halfspaces encloses the original
    # solid cell. Round its wire normal and expand its limit over the full domain.
    def coefficient(j):
        return sum(w * r.sign * Fraction(originals[r.plane][j]) for r, w in zip(rows, weights))
    raw = tuple(coefficient(j) for j in range(3))
    peak = max(map(abs, raw))
    if not peak:
        return None
    scale = ONE / peak
    exact = tuple(v * scale for v in raw)
    axis = tuple(round(v) for v in exact)
    limit = math.ceil(coefficient(3) * scale * UNIT + DOMAIN * sum(abs(a-v) for a,v in zip(axis, exact)))
    if abs(limit) > 1 << 60:
        return None
    return Axis(axis, math.isqrt(_dot(axis, axis) - 1) + 1, limit)


def _candidate_weights(active, radius, half, refine, cancelled):
    for j, first in enumerate(active):
        inputs._check_cancel(cancelled)
        for second in active[:j]:
            for weights in PAIRS:
                yield (first, second), weights
    if refine:
        # Search over dyadic pair weights. The gap before outward rounding is
        # concave along the interval. Every resulting candidate is rechecked.
        scale = 4096
        for first, second in combinations(active, 2):
            inputs._check_cancel(cancelled)
            def gap(k):
                other = scale - k
                n = tuple(k * x + other * y for x, y in zip(first.normal, second.normal))
                return (k * first.projection + other * second.projection - half * abs(n[2])
                        - radius * math.isqrt(_dot(n, n)))
            lo, hi = 1, scale - 1
            while hi - lo > 8:
                third = (hi - lo) // 3
                a, b = lo + third, hi - third
                if gap(a) < gap(b):
                    lo = a
                else:
                    hi = b
            k = max(range(lo, hi + 1), key=gap)
            if gap(k) > 0:
                yield (first, second), (k, scale - k)
    for trio in combinations(active[:5], 3):
        for weights in TRIPLES:
            yield trio, weights


def _solve_small(matrix, target):
    """Return a proposed solution for up to four equations, or skip a singular set."""
    size = len(target)
    rows = [list(row) + [value] for row, value in zip(matrix, target)]
    for i in range(size):
        pivot = max(range(i, size), key=lambda j: abs(rows[j][i]))
        if abs(rows[pivot][i]) < 2e-13:
            return None
        rows[i], rows[pivot] = rows[pivot], rows[i]
        row = rows[i]
        divisor = row[i]
        for j in range(i, size + 1):
            row[j] /= divisor
        for k, other in enumerate(rows):
            if k != i:
                factor = other[i]
                for j in range(i, size + 1):
                    other[j] -= factor * row[j]
    return [row[-1] for row in rows]


def _active_weights(rows, half, cancelled):
    # A closest point on a 3D convex polyhedron needs at most three independent
    # active planes. Try the spine endpoints and a perpendicular interior contact.
    # The solve only proposes weights. Outward integer bounds decide acceptance.
    spine = half / UNIT
    for count in (1, 2, 3):
        for selected in combinations(rows, count):
            inputs._check_cancel(cancelled)
            normals = [tuple(v / ONE for v in row.normal) for row in selected]
            vertical = [normal[2] for normal in normals]
            gram = [[_dot(a, b) for b in normals] for a in normals]
            distances = [row.projection / (ONE * UNIT) for row in selected]
            for endpoint in (-spine, spine, None):
                if endpoint is None:
                    system = [row + [-z] for row, z in zip(gram, vertical)] + [vertical + [0.]]
                    solution = _solve_small(system, distances + [0.])
                    if solution is None or abs(solution[-1]) > spine + .000001:
                        continue
                    weights = solution[:-1]
                else:
                    weights = _solve_small(gram, [d + z * endpoint for d, z in zip(distances, vertical)])
                    if weights is None:
                        continue
                if min(weights) <= 0:
                    continue
                largest = max(weights)
                rounded = tuple(round(v / largest * 65535) for v in weights)
                if min(rounded) > 0:
                    yield selected, rounded


def _offset_shift(lo, hi):
    # Bounds round upwards. Negative INT32_MIN is available on the wire.
    shift = 16
    while -(-hi // (1 << shift)) > 2147483647 or -(-lo // (1 << shift)) < -2147483648:
        shift += 1
    return shift


def _polygon_center(vertices):
    def inside(x, y):
        count = 0
        for a, b in zip(vertices, vertices[1:] + vertices[:1]):
            if (a[1] > y) != (b[1] > y) and x < (b[0]-a[0]) * (y-a[1]) / (b[1]-a[1]) + a[0]:
                count += 1
        return count % 2
    x, y = (sum(p[i] for p in vertices)/len(vertices) for i in range(2))
    if inside(x, y):
        return x, y
    for i in range(1, len(vertices)-1):
        x, y = (sum(p[j] for p in (vertices[0], vertices[i], vertices[i+1]))/3 for j in range(2))
        if inside(x, y):
            return x, y
    return None


def _incline_samples(vertices, center, x, y, radius, point):
    # Sample bounded sections of an uphill path on the finite source polygon.
    horizontal = math.hypot(x, y)
    if horizontal < .0001:
        return
    spacing = radius / (2 * UNIT)
    for a, b in zip(vertices, vertices[1:] + vertices[:1]):
        mx, my = (a[0] + b[0]) * .5, (a[1] + b[1]) * .5
        length = math.dist((mx, my), center)
        count = min(64, math.ceil(length / spacing))
        span = min(spacing, length)
        for index in range(count):
            t = (index + .5) / count
            px = mx + t * (center[0] - mx)
            py = my + t * (center[1] - my)
            origin = point(px, py)
            end = point(px - span * x / horizontal, py - span * y / horizontal)
            yield origin, tuple(b - a for a, b in zip(origin, end))


def _incline_weights(active, step):
    # Opposing projections permit a nonnegative combination perpendicular to
    # travel. Its outward-rounded bound still has to clear the whole capsule.
    for first, second in combinations(active, 2):
        u = _dot(first.normal, step)
        v = _dot(second.normal, step)
        if u * v >= 0:
            continue
        divisor = max(abs(u), abs(v))
        weights = round(abs(v) * 65535 / divisor), round(abs(u) * 65535 / divisor)
        if min(weights) > 0:
            yield (first, second), weights


def _samples(tree, starts, biped, kind, cancelled):
    eye = biped['eye_to_center_q16']
    half = biped['halfsegment_q16']
    radius = biped['radius_q16']
    if kind == 'center':
        for start in starts:
            x, y, z = start['position']
            yield (round(x * UNIT), round(y * UNIT), round((z + biped['standing camera height']) * UNIT)), None
    for i, surface in enumerate(tree.surfaces):
        inputs._check_cancel(cancelled)
        raw = surface[0]
        sign = -1 if raw & FREE else 1
        x, y, z, d = (sign * a for a in tree.planes[raw & ~FREE])
        if z < math.sqrt(.5) - 1e-7:
            continue
        vertices = [point for _, point in tree.polygon_vertices(i, cancelled)]
        center = _polygon_center(vertices)
        if center is None:
            continue
        def point(a, b):
            top = (d-x*a-y*b)*UNIT/z + eye + half + 256 + radius*math.sqrt(x*x+y*y+z*z)/z
            return round(a * UNIT), round(b * UNIT), round(top)
        if kind == 'center':
            yield point(*center), None
            continue
        if kind == 'incline':
            yield from _incline_samples(vertices, center, x, y, radius, point)
            continue
        for a, b in zip(vertices, vertices[1:] + vertices[:1]):
            for phase in (0, .5):
                px, py = a[0]+phase*(b[0]-a[0]), a[1]+phase*(b[1]-a[1])
                dx, dy = center[0]-px, center[1]-py
                length = math.hypot(dx, dy)
                if length < .02:
                    continue
                for inset in (.05, .2, .35, .55):
                    t = min(length, inset)/length
                    yield point(px + t*dx, py + t*dy), None


def _validate_tree(tree, nodes, cancelled):
    if not 0 < len(nodes) <= 65535 or len(nodes) != len(tree.nodes3d):
        raise inputs.InputError('Invalid certificate BSP node count')
    parents = bytearray(len(nodes))
    order = [0]
    visited = 0
    while order:
        inputs._check_cancel(cancelled)
        i = order.pop()
        if parents[i]:
            raise inputs.InputError('Certificate BSP requires unique root-to-node ancestry')
        parents[i] = 1
        visited += 1
        plane, back, front = nodes[i]
        if tuple(tree.nodes3d[i]) != (plane, back, front) or not 0 <= plane < len(tree.planes):
            raise inputs.InputError('Certificate BSP and serialized node disagree')
        for child in (back, front):
            if not child & FREE:
                if not 0 <= child < len(nodes):
                    raise inputs.InputError('Invalid certificate BSP child')
                order.append(child)
    if visited != len(nodes):
        raise inputs.InputError('Certificate BSP has unreachable nodes')


def build(tree, packet, nodes, planes, starts, biped, cancelled):
    """Return complete packet, per-solid-edge axes for spawn guards, and a receipt."""
    inputs._check_cancel(cancelled)
    magic, _, n, m, no, po, total, margin = struct.unpack_from('>8I', packet)
    if (magic != 0x4e434232 or total != len(packet) or n != len(nodes) or m != len(planes)
            or n == 0 or m == 0 or no + 12*n > total or po + 16*m > total):
        raise inputs.InputError('Certificate input requires one matching NCB2 packet')
    if any(row != tuple(source) for row, source in zip(struct.iter_unpack('>3I', packet[no:no+12*n]), nodes)):
        raise inputs.InputError('Certificate node bytes disagree with the owned BSP')
    if any(row != tuple(source) for row, source in zip(struct.iter_unpack('>4i', packet[po:po+16*m]), planes)):
        raise inputs.InputError('Certificate fixed planes disagree with NCB2')
    _validate_tree(tree, nodes, cancelled)
    radius = biped['radius_q16'] + margin
    half = biped['halfsegment_q16']
    if not 0 < radius <= 5*UNIT or not 0 <= half <= 8*UNIT:
        raise inputs.InputError('Certificate capsule exceeds original proof domain')
    records = {}
    bounds = {}
    parents_digest = hashlib.sha256()
    seen = set()
    source_enclosed, enclosure_error = _source_enclosure(planes, tree.planes, margin, cancelled)
    source_record_count = 0
    passes = [('center', False, False), ('edges', False, False), ('center', True, False)]
    if source_enclosed:
        passes.append(('center', True, True))
    passes.append(('incline', True, source_enclosed))
    for kind, refine_active, source_proof in passes:
        if refine_active:
            seen.clear()
        for eye, step in _samples(tree, starts, biped, kind, cancelled):
            inputs._check_cancel(cancelled)
            if eye in seen:
                continue
            seen.add(eye)
            center = (*eye[:2], eye[2] - biped['eye_to_center_q16'])
            if any(abs(v) > 2048*UNIT for v in center):
                continue
            endpoints = (center,) if step is None else (
                tuple(a-b for a, b in zip(center, step)), center,
                tuple(a+b for a, b in zip(center, step)))
            stack = [(0, (), 0)]
            visits = 0
            while stack:
                visits += 1
                if visits % 64 == 0:
                    inputs._check_cancel(cancelled)
                child, path, edge = stack.pop()
                if child == SOLID:
                    parent = nodes[edge//2]
                    if parent[1] == parent[2]:
                        continue
                    rows = records.setdefault(edge, [])
                    if len(rows) >= 8 or any(all(axis.separates(p, radius, half) for p in endpoints) for axis in rows):
                        continue
                    active = [r for r in path if -r.projection < (radius+3500)*ONE + half*abs(r.normal[2])]
                    limit = 32 if refine_active else 14
                    if len(active) > limit:
                        active = sorted(active, key=lambda r: -r.projection)[:limit]
                    if source_proof:
                        original_rows = []
                        for row in active:
                            original = tree.planes[row.plane]
                            normal = tuple(row.sign * v * ONE for v in original[:3])
                            projection = _dot(normal, center) - row.sign * original[3] * ONE * UNIT
                            original_rows.append(Constraint(row.plane, row.sign, projection, normal))
                        active = original_rows
                    if step is not None:
                        candidates = _incline_weights(active, step)
                    elif refine_active:
                        candidates = _active_weights(active, half, cancelled)
                    else:
                        candidates = _candidate_weights(active, radius, half, kind == 'center', cancelled)
                    for selected, weights in candidates:
                        normal = tuple(sum(r.normal[j] * w for r, w in zip(selected, weights)) for j in range(3))
                        gap = sum(r.projection * w for r, w in zip(selected, weights)) - half*abs(normal[2])
                        if gap <= 0 or gap*gap <= radius*radius*_dot(normal, normal):
                            continue
                        if source_proof:
                            axis = _source_axis(selected, weights, tree.planes)
                        else:
                            axis = _certify(selected, weights, planes, tree.planes, bounds)
                            if refine_active and (axis is None or not axis.separates(center, radius, half)):
                                axis = _combined_axis(selected, weights, planes, tree.planes)
                        if axis and all(axis.separates(p, radius, half) for p in endpoints):
                            rows.append(axis)
                            source_record_count += source_proof
                            parents_digest.update(struct.pack('>IH', edge, len(selected)))
                            for r, w in zip(selected, weights):
                                parents_digest.update(struct.pack('>IbH', r.plane, r.sign, w))
                            break
                    continue
                if child & FREE:
                    continue
                plane, back, front = nodes[child]
                nx, ny, nz, d = planes[plane]
                proj = nx*center[0] + ny*center[1] + nz*center[2] - d*ONE
                support = radius*ONE + half*abs(nz)
                if proj <= support:
                    stack.append((back, path+(Constraint(plane, 1, proj, (nx,ny,nz)),), child*2))
                if proj >= -support:
                    stack.append((front, path+(Constraint(plane, -1, -proj, (-nx,-ny,-nz)),), child*2+1))
    lo = min((a.limit for rows in records.values() for a in rows), default=0)
    hi = max((a.limit for rows in records.values() for a in rows), default=0)
    shift = _offset_shift(lo, hi)
    offset_unit = 1 << shift
    index = bytearray()
    data = bytearray()
    count = 0
    for i in range(n):
        if i % 64 == 0:
            inputs._check_cancel(cancelled)
        index.extend(struct.pack('>H', count))
        for edge in (i*2, i*2+1):
            for j, axis in enumerate(records.get(edge, ())):
                upper = -((-axis.limit)//offset_unit)
                data.extend(struct.pack('>3iIi', *axis.normal, axis.norm, upper))
                records[edge][j] = Axis(axis.normal, axis.norm, upper*offset_unit)
                count += 1
        if count > 65535:
            raise inputs.InputError('Certificate lookup exceeds its native row limit')
    index.extend(struct.pack('>H', count))
    payload = struct.pack('>I', shift) + index + bytes(-len(index)%4) + data
    trailer = b'CER3' + struct.pack('>III', count, zlib.crc32(packet), zlib.crc32(payload)) + payload
    receipt = {'format':'CER3', 'records':count, 'covered_solid_branches':sum(bool(v) for v in records.values()),
               'original_ncb_sha256':hashlib.sha256(packet).hexdigest(),
               'ancestor_weight_sha256':parents_digest.hexdigest(), 'trailer_sha256':hashlib.sha256(trailer).hexdigest()}
    receipt['source_broadphase'] = {
        'encloses_nominal_source': source_enclosed, 'planes': m,
        'maximum_error_q46_ceiling': enclosure_error, 'available_margin_q46': margin * ONE,
        'coordinate_extent_q16': DOMAIN, 'maximum_nominal_radius_q16': 4 * UNIT,
        'source_only_records': source_record_count,
    }
    return packet + trailer, records, receipt
