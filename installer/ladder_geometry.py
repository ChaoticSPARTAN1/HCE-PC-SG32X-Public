"""Pack the climbable polygons authored in the original collision BSP."""

from collections import defaultdict
from itertools import combinations
import math
import struct

from . import collision, inputs
from .game_maps_packets import NAV_COORDINATE_BOUND, fixed


HEADER = struct.Struct('>4s3I')
LADDER = struct.Struct('>iiiHHhhhBB12h')
MAX_LADDERS = 64
MAX_POINTS = 6
CLIMBABLE = 1 << 2
TWO_SIDED = 1 << 0


def _cross(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _hull(points):
    ordered = sorted(set(points))
    halves = []
    for walk in (ordered, reversed(ordered)):
        half = []
        for point in walk:
            while len(half) >= 2 and _cross(half[-2], half[-1], point) <= 0:
                half.pop()
            half.append(point)
        halves.extend(half[:-1])
    return halves


def _area(points):
    return abs(sum(a[0] * b[1] - a[1] * b[0]
                   for a, b in zip(points, (*points[1:], points[0]), strict=True)))


def _unions(parts):
    """Join adjacent pieces only if their convex union preserves their area."""
    parts = list(parts)
    while True:
        for i, j in combinations(range(len(parts)), 2):
            polygon, vertices, source_ids = parts[i]
            other, other_vertices, other_ids = parts[j]
            if len(vertices & other_vertices) < 2:
                continue
            hull = _hull(polygon + other)
            if len(hull) > MAX_POINTS or _area(hull) != _area(polygon) + _area(other):
                continue
            parts[i] = (hull, vertices | other_vertices, sorted(source_ids + other_ids))
            parts.pop(j)
            break
        else:
            return parts


def ladder_packet(tree, cancelled=lambda: False):
    """Store a bounded convex contact contour for each climbable wall segment."""
    planes = defaultdict(dict)
    for surface_id, (plane, _, flags, _, _) in enumerate(tree.surfaces):
        inputs._check_cancel(cancelled)
        if not flags & CLIMBABLE:
            continue
        points = tree.polygon_vertices(surface_id, cancelled)
        # The retail BSP emits paired, opposite directed surfaces for a two-sided sheet.
        sign = bool(plane & collision.FLAG)
        two_sided = bool(flags & TWO_SIDED)
        key = plane & ~collision.FLAG, sign and not two_sided, two_sided
        vertex_ids = frozenset(index for index, _ in points)
        record = planes[key].setdefault(vertex_ids, (points, []))
        record[1].append(surface_id)

    rows, records = [], []
    for (plane_index, reverse, two_sided), by_vertices in sorted(planes.items()):
        nx, ny, nz, distance = tree.planes[plane_index]
        if reverse:
            nx, ny, nz, distance = -nx, -ny, -nz, -distance
        horizontal = math.hypot(nx, ny)
        if horizontal < .95:
            raise inputs.InputError('Climbable source surface is outside the upright ladder profile')
        nx, ny = nx / horizontal, ny / horizontal
        slope = nz / horizontal
        parts = []
        for points, surface_ids in by_vertices.values():
            contour = [(fixed(-ny * x + nx * y, 8), fixed(z, 8)) for _, (x, y, z) in points]
            polygon = _hull(contour)
            if not 3 <= len(polygon) <= MAX_POINTS or _area(contour) != _area(polygon):
                raise inputs.InputError('Climbable source contour exceeds the convex ladder profile')
            parts.append((polygon, {index for index, _ in points}, surface_ids))

        for polygon, _, surface_ids in _unions(parts):
            u0, z0 = (min(point[i] for point in polygon) for i in range(2))
            u1, z1 = (max(point[i] for point in polygon) for i in range(2))
            if u0 == u1 or z0 == z1:
                raise inputs.InputError('Climbable source contour has no usable area')
            u_center, z_center = (u0 + u1) // 2, (z0 + z1) // 2
            plane_center = distance / horizontal - slope * z_center / 256
            cx = fixed(nx * plane_center - ny * u_center / 256)
            cy = fixed(ny * plane_center + nx * u_center / 256)
            cz = z_center * 256
            if any(abs(value) > NAV_COORDINATE_BOUND for value in (cx, cy, cz)):
                raise inputs.InputError('Climbable source position exceeds native collision bounds')
            relative = [n for u, z in polygon for n in (u - u_center, z - z_center)]
            u_extent, z_extent = u1 - u_center, z1 - z_center
            if max(u_extent, z_extent) >= 32768:
                raise inputs.InputError('Climbable source contour exceeds native ladder bounds')
            rows.append(LADDER.pack(cx, cy, cz, u_extent, z_extent,
                                    fixed(nx, 14), fixed(ny, 14), fixed(slope, 14),
                                    len(polygon), int(two_sided),
                                    *relative, *(0,) * (2 * MAX_POINTS - len(relative))))
            records.append({'surface_ids': tuple(sorted(surface_ids)), 'plane': plane_index,
                            'center_q16': (cx, cy, cz), 'two_sided': two_sided,
                            'normal_xy_q14': (fixed(nx, 14), fixed(ny, 14)),
                            'slope_q14': fixed(slope, 14), 'contour_q8': relative})
    if len(rows) > MAX_LADDERS:
        raise inputs.InputError('Map exceeds native ladder count')
    if not rows:
        return None, records
    return HEADER.pack(b'LDR1', 1, HEADER.size + LADDER.size * len(rows), len(rows)) + b''.join(rows), records
