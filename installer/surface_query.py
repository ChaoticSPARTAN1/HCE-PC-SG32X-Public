"""Exact offline polygon-crossing oracle; not engine collision or capsule physics."""
from dataclasses import dataclass
from fractions import Fraction
import math

from . import collision, inputs


@dataclass(frozen=True)
class SurfaceCrossing:
    surface_index: int
    plane_word: int
    flags: int
    breakable_surface: int
    material: int
    fraction: Fraction
    position: tuple


def _number(value):
    if (type(value) not in (int, float) or
            type(value) is float and not math.isfinite(value) or
            type(value) is int and value.bit_length() > 1024):
        raise inputs.InputError("A finite bounded source coordinate is required")
    return Fraction(value)


def _point(point):
    if not isinstance(point, (tuple, list)) or len(point) != 3:
        raise inputs.InputError("A source XYZ point is required")
    return tuple(_number(value) for value in point)


def _contains(polygon, point):
    """Even/odd crossing supports concave boundaries and includes edge contacts."""
    x, y = point
    inside = False
    for index, a in enumerate(polygon):
        b = polygon[(index + 1) % len(polygon)]
        cross = (b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])
        if not cross and min(a[0], b[0]) <= x <= max(a[0], b[0]) and min(a[1], b[1]) <= y <= max(a[1], b[1]):
            return True
        if (a[1] > y) != (b[1] > y):
            crossing_x = a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            if x < crossing_x:
                inside = not inside
    return inside


def segment_crossings(tree, start, end, cancelled=lambda: False):
    """Return all source polygon crossings sorted by exact fraction then source ID.

    Binary floating-point values are represented exactly as rational numbers.
    Both directions and endpoint/edge contacts are included. Coplanar segments
    have no unique plane crossing and are explicitly excluded. Source flags,
    breakable and material identity are retained, not interpreted as a hit mask.
    This exhaustive offline oracle has no BSP broad phase, capsule radius,
    sidedness, material filtering, step-up or retail boundary ownership policy.
    """
    inputs._check_cancel(cancelled)
    start, end = _point(start), _point(end)
    delta = tuple(b - a for a, b in zip(start, end))
    hits = []
    for surface_index, surface in enumerate(tree.surfaces):
        inputs._check_cancel(cancelled)
        plane_word, _, flags, breakable, material = surface
        plane_index = plane_word & ~collision.FLAG
        if not 0 <= plane_index < len(tree.planes):
            raise inputs.InputError("Surface plane reference exceeds the source array")
        plane = tuple(_number(value) for value in tree.planes[plane_index])
        normal, distance = plane[:3], plane[3]
        if not any(normal):
            raise inputs.InputError("Surface plane has no normal")
        denominator = sum(n * d for n, d in zip(normal, delta))
        if not denominator:
            continue
        fraction = (distance - sum(n * p for n, p in zip(normal, start))) / denominator
        if not 0 <= fraction <= 1:
            continue
        point = tuple(p + fraction * d for p, d in zip(start, delta))
        drop = max(range(3), key=lambda axis: abs(normal[axis]))
        axes = tuple(axis for axis in range(3) if axis != drop)
        polygon = tuple(tuple(_number(position[axis]) for axis in axes)
                        for _, position in tree.polygon_vertices(surface_index, cancelled))
        if _contains(polygon, tuple(point[axis] for axis in axes)):
            hits.append(SurfaceCrossing(surface_index, plane_word, flags, breakable,
                                        material, fraction, point))
    return tuple(sorted(hits, key=lambda hit: (hit.fraction, hit.surface_index)))
