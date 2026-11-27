"""Pack authored multiplayer objective positions for the native rules."""

import math
import struct

from . import game_maps_packets, gameplay, inputs

OBJECTIVE_HEADER = struct.Struct(">4s3I6iHH")
BALL_START = struct.Struct(">3ihH")
HILL_RECORD = struct.Struct(">3iHH")
ODDBALL_TYPES = frozenset((3, 12, 13, 14))
KOTH_TYPES = frozenset((4, 12, 13, 14))
BALL_SPRITE_ID = 15
MAX_HILLS = 8


def ball_weapon(document, schemas, cancelled):
    globals_ = gameplay._record(document, r"globals\globals", "matg", schemas, cancelled)
    info, = gameplay._fields(globals_.fields)["multiplayer information"]
    reference = gameplay._fields(info)["ball"]
    if reference["group"] != "weap":
        raise inputs.InputError("Original multiplayer ball requires a weapon dependency")
    return gameplay._dependency(document, reference, schemas, cancelled)


def koth_hills(objectives):
    """Group source hill flag markers (type 8) by usage_id into hill centers and radii."""
    grouped = {}
    for row in objectives:
        if row["type"] != 8:
            continue
        grouped.setdefault(row["usage_id"], []).append(row["position"])
    hills = []
    for usage_id in sorted(grouped)[:MAX_HILLS]:
        points = grouped[usage_id]
        cx = sum(p[0] for p in points) / len(points)
        cy = sum(p[1] for p in points) / len(points)
        cz = sum(p[2] for p in points) / len(points)
        radius = max((math.hypot(p[0] - cx, p[1] - cy) for p in points), default=2.0)
        radius = max(1.5, min(16.0, radius))
        hills.append((usage_id, (cx, cy, cz), radius))
    return hills


def objectives_packet(objectives, starts, document, schemas, cancelled):
    ctf = game_maps_packets.ctf_packet(objectives, starts)
    oddball_starts = sum(bool(ODDBALL_TYPES.intersection(row["game_types"])) for row in starts)
    koth_starts = sum(bool(KOTH_TYPES.intersection(row["game_types"])) for row in starts)
    balls = [(index, row) for index, row in enumerate(objectives) if row["type"] == 2]
    if not 1 <= len(balls) <= 16 or oddball_starts < 4:
        raise inputs.InputError("Oddball requires source ball homes and four validated player starts")
    # Preserve duplicate usage IDs and source order. These IDs are authored
    # labels rather than a unique identifier for a ball position.
    homes = struct.unpack_from(">6i", ctf, 12)
    hills = koth_hills(objectives) if koth_starts >= 4 else []
    weapon = ball_weapon(document, schemas, cancelled)
    fields = gameplay._fields(weapon.fields)
    if fields["triggers"]:
        raise inputs.InputError("Original Oddball source unexpectedly has ranged triggers")
    melee = gameplay._dependency(document, fields["player melee damage"], schemas, cancelled)
    damage, _ = gameplay._damage(melee)
    if not damage:
        raise inputs.InputError("Original Oddball melee damage is missing")
    ball_rows = [BALL_START.pack(*map(game_maps_packets.fixed, row["position"]), row["usage_id"], index)
                 for index, row in balls]
    if hills:
        hill_rows = [HILL_RECORD.pack(*map(game_maps_packets.fixed, center),
                                      max(1, min(65535, round(radius * 256))), usage_id & 0xFFFF)
                     for usage_id, center, radius in hills]
        total = OBJECTIVE_HEADER.size + BALL_START.size * len(balls) + HILL_RECORD.size * len(hills)
        header = OBJECTIVE_HEADER.pack(b"OBJ3", 3, total, len(balls), *homes, damage, len(hills))
        return header + b"".join(ball_rows) + b"".join(hill_rows)
    total = OBJECTIVE_HEADER.size + BALL_START.size * len(balls)
    header = OBJECTIVE_HEADER.pack(b"OBJ2", 2, total, len(balls), *homes, damage, 0)
    return header + b"".join(ball_rows)
