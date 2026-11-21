"""Bake source vehicle seats, mounted weapons and scenario placements."""

from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import struct

from . import cache, inputs, layouts, placements, sandbox
from .gameplay import TICKS, _blast, _damage, _dependency, _fields, _global_records, _one, _q16, _record, _source
from .gameplay_poses import _compose, _global_pose, _local_pose, _name_field

VEHICLE_ID = {path: i for i, (_, path) in enumerate(sandbox.VEHICLES)}
RULE = struct.Struct(">I5i3H2B3i6H")
SEAT = struct.Struct(">3iI2H")
MUZZLES = struct.Struct(">2B2x15i")
SECONDARY = struct.Struct(">7H2B4i6i")
PLACEMENT = struct.Struct(">3i3IHHBbH")
SECONDARY_VEHICLES = (2, 3)


def _text(fields, name):
    encoded = next(field["text_bytes_hex"] for field in fields if field["name"] == name)
    return bytes.fromhex(encoded).decode("ascii")


def _model_pose(record):
    fields = _fields(record.fields)
    nodes = [_fields(node) for node in fields["nodes"]]
    transforms = _global_pose([_one(node, "parent node index") for node in nodes],
                              [_local_pose(node["default rotation"], node["default translation"], 1)
                               for node in nodes])
    return fields, transforms


def _markers(fields, transforms):
    result = {}
    for marker in fields["markers"]:
        instances = _fields(marker)["instances"]
        name = _name_field(marker)
        if not instances or name in result:
            continue
        row = _fields(instances[0])
        node = _one(row, "node index")
        if not 0 <= node < len(transforms):
            raise inputs.InputError("Source vehicle marker references missing model node")
        result[name] = tuple(axis[3] for axis in _compose(transforms[node],
                              _local_pose(row["rotation"], row["translation"], 1)))
    return result


def _muzzles(model_fields, transforms, vehicle_path, name):
    marker = next((row for row in model_fields["markers"] if _name_field(row) == name), None)
    if marker is None:
        raise inputs.InputError("Source mounted trigger marker is absent: " + vehicle_path)
    node_names = [_name_field(row) for row in model_fields["nodes"]]
    pivot_name = None
    if vehicle_path.endswith(("warthog", "rwarthog")):
        pivot_name = "frame gun mount base"
    elif vehicle_path.endswith("c gun turret_mp"):
        pivot_name = "frame turret"
    elif vehicle_path.endswith("scorpion_mp"):
        pivot_name = "frame turret"
    pivot = (0, 0, 0)
    if pivot_name:
        if pivot_name not in node_names:
            raise inputs.InputError("Source mounted yaw joint is absent: " + vehicle_path)
        pivot = tuple(row[3] for row in transforms[node_names.index(pivot_name)])
    markers = []
    for instance in _fields(marker)["instances"]:
        row = _fields(instance)
        node = _one(row, "node index")
        if not 0 <= node < len(transforms):
            raise inputs.InputError("Source mounted muzzle node is invalid")
        matrix = _compose(transforms[node], _local_pose(row["rotation"], row["translation"], 1))
        if any(abs(axis[0] - (i == 0)) > 0.003 for i, axis in enumerate(matrix)):
            raise inputs.InputError("Source mounted muzzle is not forward aligned")
        point = tuple(axis[3] for axis in matrix)
        markers.append({"node": node_names[node], "position": point})
    if not 1 <= len(markers) <= 4:
        raise inputs.InputError("Source mounted muzzle count exceeds the runtime bound")
    relative = [tuple(value - base for value, base in zip(row["position"], pivot, strict=True)) for row in markers]
    return relative, {"marker": name, "instances": markers, "yaw_joint": pivot_name,
                      "pivot": pivot, "selection": "One compiled marker instance per successful trigger, in source order"}


def _gun(document, vehicle_fields, schemas, cancelled, *, trigger_index=0):
    for row in vehicle_fields["weapons"]:
        reference = _fields(row)["weapon"]
        if reference["group"] != "weap":
            continue
        gun = _dependency(document, reference, schemas, cancelled)
        fields = _fields(gun.fields)
        if trigger_index >= len(fields["triggers"]):
            continue
        trigger = _fields(fields["triggers"][trigger_index])
        projectile = _dependency(document, trigger["projectile"], schemas, cancelled)
        projectile_fields = _fields(projectile.fields)
        impact_ref = projectile_fields["impact damage"]
        blast = _blast(document, projectile, schemas, cancelled)
        if blast is not None:
            damage, radius, damage_record = blast
        elif impact_ref["group"] == "jpt!":
            damage_record = _dependency(document, impact_ref, schemas, cancelled)
            damage, _ = _damage(damage_record)
            radius = 0
        else:
            continue
        if not damage:
            continue
        reach = _one(projectile_fields, "maximum range") or projectile_fields["air damage range"][1]
        rate = _one(trigger, "maximum rate of fire")
        step = _one(projectile_fields, "initial velocity")
        if reach <= 0 or step <= 0:
            continue
        magazine = _one(trigger, "magazine")
        ammunition = (0, 0, 0, 0, 0)
        chamber = 0
        if magazine >= 0 and _one(trigger, "rounds per shot"):
            source = _fields(fields["magazines"][magazine])
            capacity = _one(source, "rounds loaded maximum")
            reserve = _one(source, "rounds total initial") - capacity
            reload_ticks = max(1, round(_one(source, "reload time") * TICKS))
            ammunition = (capacity, reserve, _one(trigger, "rounds per shot"), reload_ticks,
                          _one(source, "rounds reloaded"))
            if _one(source, "flags") & 2:
                chamber = math.ceil(_one(source, "chamber time") * TICKS)
        interval = max(chamber, math.ceil(TICKS / rate) if rate else 1)
        return (damage, interval, int(not (_one(trigger, "flags") & 8)),
                _q16(reach), _q16(step) if step < 2 or radius else 0, _q16(radius), *ammunition), {
                    "weapon": _source(gun), "projectile": _source(projectile), "damage": _source(damage_record),
                    "ammunition": ammunition, "compiled_rate": trigger["maximum rate of fire"],
                    "source_trigger": trigger_index, "chamber_ticks": chamber,
                    "secondary_overrides_grenades": bool(_one(fields, "weapon flags") & (1 << 12)),
                    "air_gravity_scale": _one(projectile_fields, "air gravity scale")}
    return (0,) * 11, None


def _rule(document, path, schemas, cancelled, eye):
    record = _record(document, path, "vehi", schemas, cancelled)
    fields = _fields(record.fields)
    model = _dependency(document, fields["model"], schemas, cancelled)
    model_fields, transforms = _model_pose(model)
    markers = _markers(model_fields, transforms)
    seats = []
    seat_receipts = []
    for source_index, raw in enumerate(fields["seats"]):
        values = _fields(raw)
        mount = _text(raw, "marker name")
        view = _text(raw, "camera marker name")
        if view and view in markers:
            position = markers[view]
            policy = "compiled seat camera marker"
        elif mount in markers:
            x, y, z = markers[mount]
            position = x, y, z + eye
            policy = "compiled seat marker plus source standing eye height"
        else:
            seat_receipts.append({"index": source_index, "label": _text(raw, "label"), "status": "missing source marker"})
            continue
        yaw = _one(values, "yaw rate")
        yaw_policy = "source seat yaw rate in degrees per second"
        if not yaw and _one(fields, "aiming velocity maximum") > 0:
            yaw = math.degrees(_one(fields, "aiming velocity maximum"))
            yaw_policy = "compiled unit aiming velocity fallback"
        yaw_tick = round(abs(yaw) / (TICKS * 360) * (1 << 32))
        seats.append(SEAT.pack(*map(_q16, position), yaw_tick, _one(values, "flags"), 0))
        seat_receipts.append({"index": source_index, "label": _text(raw, "label"), "flags": _one(values, "flags"),
                              "marker": mount, "camera_marker": view, "camera_position": position,
                              "camera_policy": policy, "yaw_policy": yaw_policy})
    if not 1 <= len(seats) <= 6:
        raise inputs.InputError("Source vehicle seat bindings exceed native prototype capacity: " + path)
    gun, gun_receipt = _gun(document, fields, schemas, cancelled)
    damage, interval, automatic, reach, step, blast, *ammunition = gun
    motion = [_one(fields, name) for name in ("bounding radius", "maximum forward speed", "maximum reverse speed",
                                             "speed acceleration", "speed deceleration")]
    data = RULE.pack(_one(fields, "vehicle type"), *map(_q16, motion), len(seats), damage, interval,
                     automatic, 0, reach, step, blast, *ammunition, 0)
    data += b"".join(seats) + bytes((6 - len(seats)) * SEAT.size)
    primary, muzzle_receipt = _muzzles(model_fields, transforms, path, "primary trigger")
    coordinates = [_q16(value) for point in [muzzle_receipt["pivot"], *primary] for value in point]
    data += MUZZLES.pack(len(primary), int(muzzle_receipt["yaw_joint"] is not None),
                        *coordinates, *([0] * (15 - len(coordinates))))
    secondary, secondary_receipt = _gun(document, fields, schemas, cancelled, trigger_index=1)
    secondary_data = b""
    if secondary_receipt is not None:
        points, binding = _muzzles(model_fields, transforms, path, "secondary trigger")
        if (not secondary_receipt["secondary_overrides_grenades"] or len(points) > 2 or
                binding["pivot"] != muzzle_receipt["pivot"] or binding["yaw_joint"] != muzzle_receipt["yaw_joint"]):
            raise inputs.InputError("Source secondary trigger needs a distinct mounted adapter: " + path)
        damage, interval, automatic, reach, step, blast, *ammunition = secondary
        # Use the target's world acceleration and preserve the source's gravity multiplier.
        gravity = _q16(3.0 * secondary_receipt["air_gravity_scale"] / (TICKS * TICKS)) if step else 0
        points_q16 = [_q16(value) for point in points for value in point]
        secondary_data = SECONDARY.pack(damage, interval, *ammunition, automatic, len(points),
                                        reach, step, blast, gravity, *points_q16,
                                        *([0] * (6 - len(points_q16))))
        secondary_receipt.update(muzzles=binding, target_air_gravity_q16=gravity)
    return data, secondary_data, {"vehicle": _source(record), "model": _source(model), "seats": seat_receipts,
                                  "motion_source_scalars": motion, "mounted_gun": gun_receipt,
                                  "mounted_primary_muzzles": muzzle_receipt,
                                  "mounted_secondary": secondary_receipt}


def _turn(angle):
    return round(angle * (1 << 32) / math.tau) & 0xffffffff


def _placements(document, schemas, cancelled):
    scenario = placements.decode_placements(document, schemas, cancelled)
    rows, omitted = [], []
    modes = {"slayer": 1, "ctf": 2, "king": 4, "oddball": 8}
    default_counts = {mode: 0 for mode in modes}
    allowed_counts = dict(default_counts)
    for index, row in enumerate(scenario.vehicles):
        if row["palette_index"] < 0:
            omitted.append({"index": index, "reason": "source palette entry absent"})
            continue
        reference = scenario.vehicle_palette[row["palette_index"]]
        identity = VEHICLE_ID.get(reference["path"])
        if identity is None:
            omitted.append({"index": index, "source": reference, "reason": "source vehicle variant not bound"})
            continue
        rows.append(PLACEMENT.pack(*map(_q16, row["position"]), *map(_turn, row["rotation"]),
                                   row["not_placed_flags"], row["spawn_flags"], identity, row["team"], index))
        if not row["not_placed_flags"] & 1:
            for mode, bit in modes.items():
                flags = row["spawn_flags"]
                default_counts[mode] += int(not flags or bool(flags & bit))
                allowed_counts[mode] += int(bool(flags & (bit << 8)))
    if len(rows) > 64:
        raise inputs.InputError("Source vehicle placements exceed the runtime record bound")
    data = struct.pack(">4s3I", b"GVP1", 1, 16 + PLACEMENT.size * len(rows), len(rows)) + b"".join(rows)
    return data, {"source_records_sha256": scenario.source_records_sha256, "placements": len(rows),
                  "default_counts": default_counts, "allowed_flag_counts": allowed_counts, "unbound": omitted}


@dataclass(frozen=True)
class VehicleBake:
    rules: bytes
    maps: dict
    receipt: dict


def bake_vehicles(observations, expected_hashes, schemas=None, cancelled=lambda: False):
    schemas = schemas or layouts.LayoutCatalog()
    sources = {observation.file.alias: observation for observation in observations}
    baseline = "xbox/beavercreek.map"
    player_cache = cache.read_cache(sources[baseline], expected_hashes[baseline], cancelled)
    _, _, biped, fields, _ = _global_records(player_cache, schemas, cancelled)
    eye = _one(fields, "standing camera height")
    del player_cache
    previous = None
    rows, secondary_rows, rules_receipt = [], [], []
    for identity, (alias, path) in enumerate(sandbox.VEHICLES):
        if alias not in sources:
            raise inputs.InputError("Verified source vehicle cache is required: " + alias)
        if previous != alias:
            document = cache.read_cache(sources[alias], expected_hashes[alias], cancelled)
            previous = alias
        row, secondary, receipt = _rule(document, path, schemas, cancelled, eye)
        if bool(secondary) != (identity in SECONDARY_VEHICLES):
            raise inputs.InputError("Source secondary trigger differs from the runtime registry: " + path)
        rows.append(row)
        if secondary:
            secondary_rows.append(secondary)
        rules_receipt.append({"id": identity, "alias": alias, "cache_sha256": expected_hashes[alias], **receipt})
    data = b"".join((*rows, *secondary_rows))
    rules = struct.pack(">4s3I", b"GVR3", 3, 16 + len(data), len(rows)) + data
    outputs, map_receipts = {}, {}
    for name, _, edition in inputs.MAPS:
        alias = f"{edition}/{name}.map"
        if alias not in sources:
            continue
        document = cache.read_cache(sources[alias], expected_hashes[alias], cancelled)
        data, receipt = _placements(document, schemas, cancelled)
        outputs[name] = data
        map_receipts[name] = {"alias": alias, "cache_sha256": expected_hashes[alias],
                              "packet_sha256": hashlib.sha256(data).hexdigest(), **receipt}
    return VehicleBake(rules, outputs, {
        "rules_sha256": hashlib.sha256(rules).hexdigest(), "vehicle_rules": rules_receipt,
        "maps": map_receipts, "standing_eye": {"alias": baseline, "biped": _source(biped), "value": eye},
        "scope": "Source scenario placements, source seat cameras and mounted primary/secondary weapons. "
                 "Horizontal drive uses compiled movement scalars as per-tick steps and bounded obstruction checks. "
                 "Driver/gunner seats, local exit clearance and line-of-sight mounted combat are a first prototype. "
                 "Physical suspension/flight, melee ram effects, turret articulation, rider composition and full respawn settings remain pending.",
    })


def write_vehicles(bake, output):
    output = Path(output)
    (output / "gameplay-vehicles.gvr").write_bytes(bake.rules)
    for name, data in bake.maps.items():
        directory = output / "maps" / name
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "vehicles.gvp").write_bytes(data)
    (output / "gameplay-vehicle-receipt.json").write_text(json.dumps(bake.receipt, indent=2) + "\n", encoding="utf-8")
