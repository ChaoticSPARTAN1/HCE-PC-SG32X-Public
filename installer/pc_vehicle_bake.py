"""Compose authenticated PC vehicle color bakes with original geometry depth."""

from io import BytesIO
import hashlib
import json
import math
from pathlib import Path

from . import inputs
from .banshee_bake import CACHE_PINS, _read
from .gameplay_sprites import Sprite, VEHICLE


BAKES = (
    (4, "rwarthog", r"vehicles\rwarthog\rwarthog",
     "10f48cd77604bd30f93235ce2b6d340670f530c6f4d9715ea9036ff1a45b6e73"),
    (5, "turret", r"vehicles\c gun turret\c gun turret",
     "bc9f52b2698fe4a6213cbec9ab3e8aa42edc619ef342c2436c3765d0cdd28de4"),
)


def _project(point, yaw, pitch):
    # The bake uses -Y, Z, X of the original PC model as right, up and forward.
    x, y, z = point
    lateral = x * math.cos(yaw) - z * math.sin(yaw)
    forward = x * math.sin(yaw) + z * math.cos(yaw)
    return lateral, y * math.cos(pitch) - forward * math.sin(pitch), y * math.sin(pitch) + forward * math.cos(pitch)


def _depth(geometry, triangles, cell, pivot, cancelled):
    """Sample depth in the baked cell's orthographic camera, relative to the pivot."""
    yaw, pitch = math.radians(cell["yaw"]), math.radians(cell["pitch"])
    width, height = cell["w"], cell["h"]
    ax, ay = cell["anchor"]
    scale = cell["px_per_wu"]
    pivot_depth = _project(pivot, yaw, pitch)[2]
    points = [(ax + x * scale, ay - y * scale, depth - pivot_depth)
              for x, y, depth in (_project(point, yaw, pitch) for point in geometry)]
    depths = [-math.inf] * (width * height)
    for number, (ia, ib, ic) in enumerate(triangles):
        if number % 256 == 0:
            inputs._check_cancel(cancelled)
        a, b, c = points[ia], points[ib], points[ic]
        bx, by = b[0] - a[0], b[1] - a[1]
        cx, cy = c[0] - a[0], c[1] - a[1]
        area = bx * cy - by * cx
        if abs(area) < 1e-9:
            continue
        for row in range(max(0, math.floor(min(a[1], b[1], c[1]))), min(height, math.ceil(max(a[1], b[1], c[1])))):
            y = row + 0.5 - a[1]
            for col in range(max(0, math.floor(min(a[0], b[0], c[0]))), min(width, math.ceil(max(a[0], b[0], c[0])))):
                x = col + 0.5 - a[0]
                v = (x * cy - y * cx) / area
                w = (bx * y - by * x) / area
                if v >= 0 and w >= 0 and v + w <= 1:
                    index = row * width + col
                    depths[index] = max(depths[index], a[2] + v * (b[2] - a[2]) + w * (c[2] - a[2]))
    return depths


def _compose(hull, turret, hull_depth, turret_depth, offset, overlap):
    from PIL import Image

    hull_width, hull_height = hull.size
    turret_width, turret_height = turret.size
    shift_x, shift_y = offset
    color = bytearray(hull.tobytes())
    top = turret.tobytes()
    for row in range(turret_height):
        for col in range(turret_width):
            i = row * turret_width + col
            if top[4 * i + 3] < 128:
                continue
            x, y = col + shift_x, row + shift_y
            if not (0 <= x < hull_width and 0 <= y < hull_height):
                raise inputs.InputError("Verified turret bake exceeds the hull canvas")
            j = y * hull_width + x
            if color[4 * j + 3] >= 128:
                overlap[0] += 1
                if turret_depth[i] == hull_depth[j] == -math.inf:
                    overlap[1] += 1
                    continue
                if turret_depth[i] < hull_depth[j]:
                    continue
            color[4 * j:4 * j + 4] = top[4 * i:4 * i + 4]
    image = Image.frombytes("RGBA", hull.size, bytes(color))
    image.putalpha(image.getchannel("A").point(lambda value: 255 if value >= 128 else 0))
    return image


def load(folder, expected, cancelled):
    """Load private bake sheets only alongside their matching owned PC inputs."""
    if any(expected.get(alias) != digest for alias, digest in CACHE_PINS.items()):
        raise inputs.InputError("PC turret bakes require their verified PC maps and bitmap resource")
    from PIL import Image

    directory = Path(folder).absolute()
    results = {}
    for identity, key, model, manifest_sha in BAKES:
        raw = _read(directory / f"{key}_near.json", 2 << 20)
        if hashlib.sha256(raw).hexdigest() != manifest_sha:
            raise inputs.InputError(f"{key} manifest differs from the verified source bake")
        manifest = json.loads(raw)
        sheets = {}
        for filename, sheet in manifest["sheets"].items():
            pixels = _read(directory / filename, 4 << 20)
            if hashlib.sha256(pixels).hexdigest() != sheet["sha256"]:
                raise inputs.InputError(f"{key} sprite sheet differs from the verified bake")
            with Image.open(BytesIO(pixels), formats=("PNG",)) as source:
                if source.size != (sheet["width"], sheet["height"]) or source.n_frames != 1:
                    raise inputs.InputError(f"{key} sprite sheet dimensions differ from the verified bake")
                sheets[filename] = source.convert("RGBA")

        geometry = manifest["source"]
        if geometry["model"] != model:
            raise inputs.InputError(f"{key} bake differs from the verified PC model")
        groups = [geometry["parts"][part][0] for part in geometry["part"]]
        triangles = tuple([t["v"] for t in geometry["tris"] if groups[t["v"][0]] == group] for group in (0, 1))
        pivot = manifest["pivot"]
        cells = {}
        for cell in manifest["cells"]:
            yaw, pitch, part = cell["yaw"], cell["pitch"], cell["part"]
            if yaw % 45 or pitch != 15:
                continue
            x, y, width, height = (cell[field] for field in ("x", "y", "w", "h"))
            image = sheets[cell["sheet"]].crop((x, y, x + width, y + height))
            depth = _depth(geometry["pos"], triangles[int(part == "turret")], cell, pivot, cancelled)
            cells[part, int(yaw)] = cell, image, depth

        sprites = []
        overlap = [0, 0]
        for quadrant in range(4):
            for direction in range(8):
                inputs._check_cancel(cancelled)
                # Native camera reflects the bake's horizontal axis. A positive
                # native turret turn is negative yaw in the bake's coordinates.
                yaw = (2 - direction) % 8 * 45
                h_cell, hull, h_depth = cells["hull", yaw]
                t_cell, turret, t_depth = cells["turret", (yaw + quadrant * 90) % 360]
                offset = tuple((a - b) // 2 for a, b in zip(hull.size, turret.size, strict=True))
                image = _compose(hull, turret, h_depth, t_depth, offset, overlap)
                left, top, right, bottom = image.getchannel("A").getbbox()
                anchor_x, anchor_y = h_cell["anchor"]
                scale = 65536 / h_cell["px_per_wu"]
                dimensions = tuple(round(value * scale) for value in (
                    right - left, bottom - top, anchor_x - (left + right) / 2, anchor_y - (top + bottom) / 2))
                frame = image.crop((left, top, right, bottom)).transpose(Image.Transpose.FLIP_LEFT_RIGHT)
                frame.thumbnail((48, 48), Image.Resampling.NEAREST)
                sprites.append(Sprite(VEHICLE, identity, quadrant * 8 + direction, frame.width, frame.height,
                                      frame.tobytes(), dimensions))
        results[identity] = tuple(sprites), {
            "model": model, "manifest_sha256": manifest_sha,
            "geometry_sha256": manifest["source_geometry_sha256"],
            "sheet_sha256": {filename: row["sha256"] for filename, row in manifest["sheets"].items()},
            "cache_sha256": CACHE_PINS, "views": len(sprites), "pitch_degrees": 15,
            "turret_headings_degrees": [0, 90, 180, 270],
            "overlap_samples": overlap[0], "overlap_without_center_depth": overlap[1],
        }
    return results

def bake_native(document, reference, schemas, bound, identity, cancelled):
    """Cook the same turret heading keys from the owned PC model alone."""
    from dataclasses import replace

    from .gameplay import _dependency, _fields, _one
    from .gameplay_poses import _global_pose, _local_pose, _name_field
    from .gameplay_sprites import _render

    record = _dependency(document, reference, schemas, cancelled)
    nodes = _fields(record.fields)["nodes"]
    root_name = {4: "frame gun mount base", 5: "frame turret"}[identity]
    parents, local, moving = [], [], set()
    root = None
    for index, node in enumerate(nodes):
        fields = _fields(node)
        parent = _one(fields, "parent node index")
        parents.append(parent)
        local.append(_local_pose(fields["default rotation"], fields["default translation"], 1))
        if _name_field(node) == root_name:
            root = index
        if index == root or parent in moving:
            moving.add(index)
    if root is None:
        raise inputs.InputError("Source turret joint is absent")
    pose = _global_pose(parents, local)[root]
    if any(abs(row[2] - (axis == 2)) > 0.001 for axis, row in enumerate(pose)):
        raise inputs.InputError("Source turret joint is not upright")
    px, py, _ = (row[3] for row in pose)
    parts, textures, scale, receipt = bound
    weights = [tuple(sum(weight for joint, weight in zip(joints, blend, strict=True) if joint in moving)
                     for joints, blend in zip(part.node_indices, part.node_weights, strict=True)) for part in parts]
    if not any(any(part_weights) for part_weights in weights):
        raise inputs.InputError("Source turret joint has no skinned geometry")
    sprites = []
    for heading, (cosine, sine) in enumerate(((0, 1), (-1, 0), (0, -1)), start=1):
        posed_parts = []
        for part, part_weights in zip(parts, weights, strict=True):
            posed = []
            for (x, y, z), weight in zip(part.positions, part_weights, strict=True):
                dx, dy = x - px, y - py
                posed.append((x + weight * (cosine * dx - sine * dy - dx),
                              y + weight * (sine * dx + cosine * dy - dy), z))
            posed_parts.append(replace(part, positions=tuple(posed)))
        posed_bound = posed_parts, textures, scale, receipt
        sprites.extend(_render(posed_bound, VEHICLE, identity, heading * 8 + direction,
                               48, 32, direction * math.tau / 8, 0.15, 0, cancelled)
                       for direction in range(8))
    return tuple(sprites), {"joint": root_name, "pivot": [row[3] for row in pose],
                            "turret_headings_degrees": [0, 90, 180, 270]}
