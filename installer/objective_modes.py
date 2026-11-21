"""Pack authored multiplayer objective positions for the native rules."""

import struct

from . import game_maps_packets, gameplay, inputs

OBJECTIVE_HEADER = struct.Struct(">4s3I6iHH")
BALL_START = struct.Struct(">3ihH")
ODDBALL_TYPES = frozenset((3, 12, 13, 14))
BALL_SPRITE_ID = 15


def ball_weapon(document, schemas, cancelled):
    globals_ = gameplay._record(document, r"globals\globals", "matg", schemas, cancelled)
    info, = gameplay._fields(globals_.fields)["multiplayer information"]
    reference = gameplay._fields(info)["ball"]
    if reference["group"] != "weap":
        raise inputs.InputError("Original multiplayer ball requires a weapon dependency")
    return gameplay._dependency(document, reference, schemas, cancelled)


def objectives_packet(objectives, starts, document, schemas, cancelled):
    ctf = game_maps_packets.ctf_packet(objectives, starts)
    oddball_starts = sum(bool(ODDBALL_TYPES.intersection(row["game_types"])) for row in starts)
    balls = [(index, row) for index, row in enumerate(objectives) if row["type"] == 2]
    if not 1 <= len(balls) <= 16 or oddball_starts < 4:
        raise inputs.InputError("Oddball requires source ball homes and four validated player starts")
    # Preserve duplicate usage IDs and source order. These IDs are authored
    # labels rather than a unique identifier for a ball position.
    homes = struct.unpack_from(">6i", ctf, 12)
    total = OBJECTIVE_HEADER.size + BALL_START.size * len(balls)
    weapon = ball_weapon(document, schemas, cancelled)
    fields = gameplay._fields(weapon.fields)
    if fields["triggers"]:
        raise inputs.InputError("Original Oddball source unexpectedly has ranged triggers")
    melee = gameplay._dependency(document, fields["player melee damage"], schemas, cancelled)
    damage, _ = gameplay._damage(melee)
    if not damage:
        raise inputs.InputError("Original Oddball melee damage is missing")
    header = OBJECTIVE_HEADER.pack(b"OBJ2", 2, total, len(balls), *homes, damage, 0)
    rows = [BALL_START.pack(*map(game_maps_packets.fixed, row["position"]), row["usage_id"], index)
            for index, row in balls]
    return header + b"".join(rows)
