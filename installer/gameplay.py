"""Bake source-bound combat rules and placements for the native match loop."""

from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import struct

from . import cache, inputs, layouts, placements, sandbox, tagrecords

TICKS = 30
# Bit order follows the native match modes. The remaining three bits retain
# source eligibility for Oddball, King and Race.
PICKUP_TYPES = ({2, 12, 13, 14}, {1, 12}, {3, 12, 13, 14}, {4, 12, 13, 14}, {5, 12, 13})
PROFILE = struct.Struct(">4sI4B6H2I")
WEAPON = struct.Struct(">17H2B4i")
WEAPON_ENERGY = struct.Struct(">2Hi")
GRENADE = struct.Struct(">2H3iB3x")
GRENADE_TIMING = struct.Struct(">2H3Bx")
GRENADE_RESPONSE = struct.Struct(">2H")
GRENADE_MATERIALS = 33
PICKUP = struct.Struct(">3iHBB")
WEAPON_ID = {path: i for i, (_, path) in enumerate(sandbox.WEAPONS)}
PC_NEEDLER = r"weapons\needler\mp_needler"
WEAPON_ID[PC_NEEDLER] = 4
GRENADE_ID = {"weapons\\frag grenade\\frag grenade": 10,
              "weapons\\plasma grenade\\plasma grenade": 11}
OVERSHIELD_ID = 12
OVERSHIELD_PATH = r"powerups\over shield"
CAMO_ID = 16
CAMO_PATH = r"powerups\active camouflage"
HEALTH_ID = 17
HEALTH_PATH = r"powerups\health pack"


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _fields(record):
    return {field["name"]: field.get("values", field.get("dependency", field.get("records")))
            for field in record}


def _record(document, path, group, schemas, cancelled):
    tag = next((tag for tag in document.tags if tag.path == path and tag.group == group), None)
    if tag is None:
        raise inputs.InputError("Gameplay source binding missing: " + path)
    return tagrecords.read_tag(document, tag.datum, schemas, cancelled)


def _dependency(document, dependency, schemas, cancelled):
    if not dependency or dependency["group"] is None:
        raise inputs.InputError("Gameplay source dependency is empty")
    return tagrecords.read_tag(document, dependency["datum"], schemas, cancelled)


def _references(fields, group):
    for field in fields:
        ref = field.get("dependency")
        if ref and ref["group"] == group:
            yield ref
        for record in field.get("records", ()):
            yield from _references(record, group)


def _one(fields, key):
    return fields[key][0]


def _q16(value):
    value = round(value * 65536)
    if not -(1 << 28) <= value <= 1 << 28:
        raise inputs.InputError("Source coordinate or range exceeds native Q16 bound")
    return value


def _u16(value):
    if not 0 <= value <= 65535:
        raise inputs.InputError("Source rule exceeds native unsigned 16-bit bound")
    return value


def _fraction(value):
    return _u16(round(value * 65535))


def _source(record):
    return {"path": record.path, "datum": record.datum, "sha256": record.source_records_sha256}


def _damage(record):
    fields = _fields(record.fields)
    return _u16(round(_one(fields, "damage lower bound") * 256)), fields["radius"]


def _blast(document, projectile, schemas, cancelled):
    effect = _fields(projectile.fields).get("effect")
    if effect is None or effect["group"] != "effe":
        return None
    record = _dependency(document, effect, schemas, cancelled)
    damage = []
    for ref in _references(record.fields, "jpt!"):
        detail = _dependency(document, ref, schemas, cancelled)
        amount, radius = _damage(detail)
        if amount and radius[1] > 0:
            damage.append((amount, radius[1], detail))
    if len(damage) > 1:
        raise inputs.InputError("Multiple damaging blast layers need a distinct native adapter")
    return damage[0] if damage else None


def _weapon(document, path, schemas, cancelled):
    record = _record(document, path, "weap", schemas, cancelled)
    weapon = _fields(record.fields)
    trigger = _fields(weapon["triggers"][0])
    magazine = _fields(weapon["magazines"][_one(trigger, "magazine")])
    projectile = _dependency(document, trigger["projectile"], schemas, cancelled)
    projectile_fields = _fields(projectile.fields)
    melee = _dependency(document, weapon["player melee damage"], schemas, cancelled)
    melee_damage, _ = _damage(melee)
    blast = _blast(document, projectile, schemas, cancelled)
    impact_ref = projectile_fields["impact damage"]
    impact = _dependency(document, impact_ref, schemas, cancelled) if impact_ref["group"] == "jpt!" else None
    if blast:
        damage, radius, damage_record = blast
    elif impact is not None:
        damage, _ = _damage(impact)
        radius, damage_record = 0, impact
    else:
        raise inputs.InputError("No source weapon damage binding: " + path)

    step = _one(projectile_fields, "initial velocity")
    reach = _one(projectile_fields, "maximum range") or projectile_fields["air damage range"][1]
    rate = _one(trigger, "maximum rate of fire")
    heat_limit = _one(weapon, "overheated threshold")
    charge_ticks = round(TICKS * _one(trigger, "charging time"))
    charged_damage = charged_step = charged_heat = charged_age = charged_reach = 0
    charged_records = []
    if charge_ticks:
        charged_trigger = _fields(weapon["triggers"][1])
        charged_projectile = _dependency(document, charged_trigger["projectile"], schemas, cancelled)
        charged_fields = _fields(charged_projectile.fields)
        charged_impact = _dependency(document, charged_fields["impact damage"], schemas, cancelled)
        charged_damage, _ = _damage(charged_impact)
        charged_step = _q16(_one(charged_fields, "initial velocity"))
        charged_heat = _fraction(_one(charged_trigger, "heat generated per round"))
        charged_age = _fraction(_one(charged_trigger, "age generated per round"))
        charged_reach = _q16(_one(charged_fields, "maximum range") or charged_fields["air damage range"][1])
        charged_records = [_source(charged_projectile), _source(charged_impact)]

    capacity = _one(magazine, "rounds loaded maximum")
    max_reserve = _one(magazine, "rounds reserved maximum")
    start_reserve = _one(magazine, "rounds total initial") - capacity
    flags = int(not (_one(trigger, "flags") & 8))
    if heat_limit:
        flags |= 2
    if blast:
        flags |= 4
    # Native hit traces for fast bullets, bounded travelling slots for slower projectiles.
    if step < 2 or blast or charge_ticks:
        flags |= 8
    values = (
        capacity, max_reserve, _one(trigger, "rounds per shot"),
        round(TICKS * _one(magazine, "reload time")), math.ceil(TICKS / rate) if rate else 1,
        damage, melee_damage, _fraction(_one(trigger, "heat generated per round")),
        _fraction(_one(weapon, "heat loss rate") / TICKS), charge_ticks,
        _fraction(heat_limit), _fraction(_one(weapon, "heat recovery threshold")),
        _one(magazine, "rounds reloaded"), start_reserve, charged_damage, charged_heat,
        _fraction(math.tan(trigger["error angle"][1])),
    )
    packet = WEAPON.pack(*map(_u16, values), _one(trigger, "projectiles per shot"), flags,
                         _q16(reach), _q16(step), _q16(radius), charged_step)
    age = _fraction(_one(trigger, "age generated per round"))
    energy = WEAPON_ENERGY.pack(age, charged_age, charged_reach)
    return packet, energy, (capacity, start_reserve, max_reserve), {
        "weapon": _source(record), "projectile": _source(projectile), "damage": _source(damage_record),
        "melee": _source(melee), "charged": charged_records, "first_person": weapon["first person model"],
        "world_model": weapon["model"], "compiled_rate_of_fire": trigger["maximum rate of fire"],
        "compiled_projectile_velocity": step, "chosen_reach": reach, "damage_q8": damage,
        "heat_q16": values[7], "age_q16": age, "charged_age_q16": charged_age,
        "charged_reach_q16": charged_reach, "flags": flags,
    }


def _global_records(document, schemas, cancelled):
    globals_record = _record(document, "globals\\globals", "matg", schemas, cancelled)
    globals_fields = _fields(globals_record.fields)
    multiplayer = _fields(globals_fields["multiplayer information"][0])
    biped = _dependency(document, multiplayer["unit"], schemas, cancelled)
    biped_fields = _fields(biped.fields)
    collision = _dependency(document, biped_fields["collision model"], schemas, cancelled)
    return globals_record, globals_fields, biped, biped_fields, collision


def _grenade_response(row):
    default = _one(row, "default response")
    potential = _one(row, "potential response")
    flags = _one(row, "potential flags")
    conditional = (_one(row, "potential skip fraction") or any(row["potential between"]) or
                   any(row["potential and"]))
    attach = potential == 4 and flags == 1 and not conditional
    reflect = default == 2 and (attach or (not flags and not conditional and potential in (0, 2)))
    friction = [_one(row, name + " friction") for name in ("parallel", "perpendicular")]
    if any(not 0 <= value <= 1 for value in friction):
        raise inputs.InputError("Grenade reflection coefficients are outside the native profile")
    supported = not any(_one(row, name) for name in
                        ("initial friction", "angular noise", "velocity noise"))
    if not reflect or not supported:
        return 0, 0
    parallel, perpendicular = (min(32767, round((1 - value) * 32768)) for value in friction)
    return parallel | 0x8000, perpendicular | (0x8000 if attach else 0)


def _player_rules(document, schemas, cancelled):
    globals_record, globals_fields, biped, biped_fields, collision = _global_records(document, schemas, cancelled)
    collision_fields = _fields(collision.fields)
    radius = _one(biped_fields, "collision radius")
    eye = _one(biped_fields, "standing camera height")
    height = _one(biped_fields, "standing collision height")
    health = _one(collision_fields, "maximum body vitality")
    shield = _one(collision_fields, "maximum shield vitality")
    recharge = _one(collision_fields, "recharge time")
    recharge_rate = _one(collision_fields, "shield recharge rate")
    # The collision height is full standing height; capsule center is its midpoint.
    player = struct.pack(">4H3i", round(health * 256), round(shield * 256), round(recharge * TICKS),
                         round(shield * recharge_rate * 256), _q16(radius), _q16(eye - height / 2),
                         _q16(height / 2))
    grenades = []
    grenade_responses = []
    grenade_receipts = []
    body_materials = {_one(_fields(row), "material type") for row in collision_fields["materials"]}
    shield_material = _one(collision_fields, "shield material type")
    if len(body_materials) != 1 or any(not 0 <= value < GRENADE_MATERIALS
                                      for value in (*body_materials, shield_material)):
        raise inputs.InputError("The native multiplayer hit volume needs one bound body and shield material")
    (body_material,) = body_materials
    for definition in globals_fields["grenades"]:
        fields = _fields(definition)
        projectile = _dependency(document, fields["projectile"], schemas, cancelled)
        projectile_fields = _fields(projectile.fields)
        blast = _blast(document, projectile, schemas, cancelled)
        if blast is None:
            raise inputs.InputError("Grenade damage effect is unbound")
        damage, blast_radius, damage_record = blast
        lower, upper = projectile_fields["timer"]
        timer_mode = _one(projectile_fields, "detonation timer starts")
        arming_ticks = _u16(round(_one(projectile_fields, "arming time") * TICKS))
        if lower != upper or not 0 < lower <= 20 or timer_mode not in (0, 1, 2) or arming_ticks > 600:
            raise inputs.InputError("Source grenade timer is outside the deterministic native profile")
        fuse = round(lower * TICKS)
        attached_ref = projectile_fields["attached detonation damage"]
        direct = _dependency(document, attached_ref, schemas, cancelled) if attached_ref["group"] else None
        direct_damage = 0
        if direct:
            direct_damage, direct_radius = _damage(direct)
            if any(direct_radius):
                raise inputs.InputError("Attached grenade damage must address its struck unit only")
        step = _q16(_one(biped_fields, "grenade velocity") / TICKS)
        # Native gravity acceleration is a declared engineering policy in source units/s².
        gravity = _q16(3.0 * _one(projectile_fields, "air gravity scale") / (TICKS * TICKS))
        grenades.append(GRENADE.pack(damage, fuse, step, _q16(blast_radius), gravity, _one(fields, "maximum count")))
        responses = [_grenade_response(_fields(row)) for row in projectile_fields["projectile material response"]]
        if len(responses) != GRENADE_MATERIALS:
            raise inputs.InputError("One grenade response for each source material is required")
        grenade_responses.append(GRENADE_TIMING.pack(arming_ticks, direct_damage, timer_mode + 1,
                                                     body_material, shield_material) +
                                 b"".join(GRENADE_RESPONSE.pack(*row) for row in responses))
        grenade_receipts.append({"projectile": _source(projectile), "damage": _source(damage_record),
                                 "attached_damage": _source(direct) if direct else None,
                                 "attached_damage_q8": direct_damage, "fuse_ticks": fuse,
                                 "timer_mode": timer_mode, "arming_ticks": arming_ticks,
                                 "body_material": body_material, "shield_material": shield_material,
                                 "unimplemented_materials": [i for i, row in enumerate(responses) if not any(row)],
                                 "response_sha256": _digest(grenade_responses[-1]),
                                 "gravity_policy_q16": gravity})
    if len(grenades) != 2:
        raise inputs.InputError("Two source grenade bindings are required")
    return player, b"".join(grenades), b"".join(grenade_responses), {
        "biped": _source(biped), "collision": _source(collision),
        "globals": _source(globals_record), "grenades": grenade_receipts}


def _profile(document, scenario, schemas, ammunition, cancelled, selected_loadout, respawn_ticks,
             pc_grenade_default=None):
    globals_record, globals_fields, _, _, _ = _global_records(document, schemas, cancelled)
    movement = _fields(globals_fields["player information"][0])
    speed = _q16(_one(movement, "run forward"))
    grenades = [_one(_fields(g), "mp spawn default") for g in globals_fields["grenades"]]
    grenade_source = {"alias": document.observation.file.alias, **_source(globals_record)}
    primary, secondary = selected_loadout
    mode = "explicit installer loadout, with amounts derived from the selected source magazines"
    chosen = next((p for p in scenario.profiles if p["primary"]["path"] in WEAPON_ID), None)
    if chosen is not None:
        primary = WEAPON_ID[chosen["primary"]["path"]]
        secondary = WEAPON_ID.get(chosen["secondary"]["path"], 255)
        loaded = [chosen["primary_ammo"][0], chosen["secondary_ammo"][0] if secondary != 255 else 0]
        reserve = [chosen["primary_ammo"][1], chosen["secondary_ammo"][1] if secondary != 255 else 0]
        grenades = list(chosen["grenades"][:2])
        mode = "first supported source scenario starting profile"
    else:
        loaded = [ammunition[primary][0], ammunition[secondary][0] if secondary != 255 else 0]
        reserve = [ammunition[primary][1], ammunition[secondary][1] if secondary != 255 else 0]
        if not any(grenades) and pc_grenade_default:
            # Apply the original PC multiplayer grant to the combined port's default loadout.
            grenades, grenade_source = pc_grenade_default
    packet = PROFILE.pack(b"GCF1", 1, primary, secondary, *grenades, *loaded, *reserve,
                          respawn_ticks, 0, speed, 0)
    return packet, {"source": mode, "profile_count": len(scenario.profiles),
                    "weapons": [primary, secondary], "loaded": loaded, "reserve": reserve,
                    "grenades": grenades, "globals": _source(globals_record),
                    "grenade_globals": grenade_source if chosen is None else None,
                    "movement_speed_q16": speed, "local_respawn_ticks": respawn_ticks}


def _pickups(document, scenario, schemas, cancelled):
    rows = []
    unsupported = []
    for index, equipment in enumerate(scenario.equipment):
        inputs._check_cancel(cancelled)
        mode_mask = sum(1 << mode for mode, types in enumerate(PICKUP_TYPES)
                        if types.intersection(equipment["game_types"]))
        if not mode_mask:
            continue
        reference = equipment["item_collection"]
        if reference["group"] != "itmc":
            unsupported.append({"source_index": index, "reason": "unbound item collection"})
            continue
        collection = _dependency(document, reference, schemas, cancelled)
        fields = _fields(collection.fields)
        options = [_fields(row) for row in fields["permutations"]]
        positive = [row for row in options if _one(row, "weight") > 0]
        if not positive:
            unsupported.append({"source_index": index, "collection": collection.path, "reason": "no positive item weight"})
            continue
        option = max(positive, key=lambda row: _one(row, "weight"))
        item = option["item"]
        identity = WEAPON_ID.get(item["path"]) if item["group"] == "weap" else GRENADE_ID.get(item["path"])
        duration = 0
        if item["group"] == "eqip" and item["path"] == OVERSHIELD_PATH:
            powerup = _dependency(document, item, schemas, cancelled)
            fields_powerup = _fields(powerup.fields)
            seconds_powerup = _one(fields_powerup, "powerup time")
            if _one(fields_powerup, "powerup type") != 2 or not 1 <= seconds_powerup <= 255 or seconds_powerup % 1:
                raise inputs.InputError("Source overshield duration is outside the pickup packet profile")
            identity, duration = OVERSHIELD_ID, int(seconds_powerup)
        elif item["group"] == "eqip" and item["path"] == CAMO_PATH:
            powerup = _dependency(document, item, schemas, cancelled)
            fields_powerup = _fields(powerup.fields)
            seconds_powerup = _one(fields_powerup, "powerup time")
            if _one(fields_powerup, "powerup type") != 3 or not 1 <= seconds_powerup <= 255 or seconds_powerup % 1:
                raise inputs.InputError("Source active camouflage duration is outside the pickup packet profile")
            identity, duration = CAMO_ID, int(seconds_powerup)
        elif item["group"] == "eqip" and item["path"] == HEALTH_PATH:
            powerup = _dependency(document, item, schemas, cancelled)
            fields_powerup = _fields(powerup.fields)
            if _one(fields_powerup, "powerup type") != 5:
                raise inputs.InputError("Source health pack powerup type is outside the pickup packet profile")
            identity, duration = HEALTH_ID, 0
        if identity is None:
            unsupported.append({"source_index": index, "collection": collection.path, "item": item})
            continue
        seconds = equipment["spawn_time"] or _one(fields, "default spawn time")
        rows.append((index, identity, seconds, collection, len(positive), duration, mode_mask,
                     PICKUP.pack(*map(_q16, equipment["position"]), _u16(seconds * TICKS), identity, duration)))
    if len(rows) > 256:
        raise inputs.InputError("Source pickups exceed the native packet capacity")
    rows.sort(key=lambda row: 2 if row[1] == OVERSHIELD_ID else (1 if row[1] in (CAMO_ID, HEALTH_ID) else 0))
    packet = struct.pack(">4s3I", b"GPK2", 2, 16 + (PICKUP.size + 1) * len(rows), len(rows))
    packet += b"".join(row[-1] for row in rows)
    packet += bytes(row[-2] for row in rows)
    return packet, {"runtime_pickups": len(rows), "other_pickups": unsupported,
                    "rows": [{"source_index": index, "kind": identity, "seconds": seconds,
                              "collection": _source(record), "positive_variants": variants, "duration_seconds": duration,
                              "mode_mask": modes}
                             for index, identity, seconds, record, variants, duration, modes, _ in rows]}


@dataclass(frozen=True)
class GameplayBake:
    rules: bytes
    maps: dict
    receipt: dict
    pc_rules: bytes | None = None


def bake_gameplay(observations, expected_hashes, schemas=None, cancelled=lambda: False,
                  selected_loadout=(0, 1), respawn_ticks=150):
    """Return native packets in memory for the caller's normal installer transaction."""
    if not (len(selected_loadout) == 2 and selected_loadout[0] in range(10) and
            selected_loadout[1] in (*range(10), 255) and 0 < respawn_ticks <= 65535):
        raise inputs.InputError("An explicit valid two-slot match loadout is required")
    schemas = schemas or layouts.LayoutCatalog()
    by_alias = {observation.file.alias: observation for observation in observations}
    baseline = "xbox/beavercreek.map"
    pc_baseline = "pc/timberland.map"
    documents = {}

    def source(alias):
        if alias not in documents:
            if alias not in by_alias or alias not in expected_hashes:
                raise inputs.InputError("Gameplay bake requires the verified weapon cache: " + alias)
            documents[alias] = cache.read_cache(by_alias[alias], expected_hashes[alias], cancelled)
        return documents[alias]

    def pack_edition(edition):
        avatar = baseline if edition == "xbox" else pc_baseline
        weapon_packets, energy_packets, ammo, receipts = [], [], [], []
        for identity, (_, path) in enumerate(sandbox.WEAPONS):
            # Fuel rod is an explicit PC weapon in the combined sandbox. Keep its
            # original PC rules available to the Xbox weapon test, even on Xbox maps.
            alias = pc_baseline if identity == 8 else avatar
            if identity == 4 and edition == "pc":
                path = PC_NEEDLER
            packet, energy, ammunition, receipt = _weapon(source(alias), path, schemas, cancelled)
            weapon_packets.append(packet)
            energy_packets.append(energy)
            ammo.append(ammunition)
            receipts.append({"alias": alias, "cache_sha256": expected_hashes[alias], **receipt})
        player, grenades, grenade_responses, player_receipt = _player_rules(source(avatar), schemas, cancelled)
        payload = player + b"".join(weapon_packets) + grenades + b"".join(energy_packets) + grenade_responses
        rules = struct.pack(">4s3I", b"GMR3", 3, 16 + len(payload), TICKS) + payload
        return rules, ammo, {"rules_sha256": _digest(rules), "weapon_bindings": receipts,
                             "player": {"alias": avatar, "cache_sha256": expected_hashes[avatar], **player_receipt}}

    xbox, xbox_ammo, xbox_receipt = pack_edition("xbox")
    pc, pc_ammo, pc_receipt = pack_edition("pc")
    pc_grenade_default = None
    if "pc/ui.map" in by_alias and "pc/ui.map" in expected_hashes:
        pc_ui = cache.read_cache(by_alias["pc/ui.map"], expected_hashes["pc/ui.map"], cancelled)
        pc_globals = _record(pc_ui, r"globals\globals", "matg", schemas, cancelled)
        pc_counts = [_one(_fields(row), "mp spawn default") for row in _fields(pc_globals.fields)["grenades"]]
        pc_grenade_default = (pc_counts, {"alias": "pc/ui.map", "policy": "combined port default",
                                          **_source(pc_globals)})
    output = {}
    map_receipts = {}
    for key, _, edition in inputs.MAPS:
        inputs._check_cancel(cancelled)
        alias = f"{edition}/{key}.map"
        if alias not in by_alias:
            continue
        document = cache.read_cache(by_alias[alias], expected_hashes[alias], cancelled)
        scenario = placements.decode_placements(document, schemas, cancelled)
        ammo = pc_ammo if edition == "pc" else xbox_ammo
        profile, profile_receipt = _profile(document, scenario, schemas, ammo, cancelled, selected_loadout,
                                            respawn_ticks, pc_grenade_default)
        pickups, pickup_receipt = _pickups(document, scenario, schemas, cancelled)
        output[key] = (profile, pickups)
        map_receipts[key] = {"alias": alias, "cache_sha256": expected_hashes[alias],
                             "scenario_sha256": scenario.source_records_sha256, "rules_edition": edition,
                             "profile_sha256": _digest(profile), "pickups_sha256": _digest(pickups),
                             "profile": profile_receipt, "pickups": pickup_receipt}
    return GameplayBake(xbox, output, {
        "format": 3, **xbox_receipt, "pc_rules": pc_receipt,
        "maps": map_receipts,
        "native_policy": {
            "cadence": "30 Hz; rate bounds use lower compiled rate rounded up to tick intervals",
            "impact": "lower source damage bound with bounded hit volumes and visible blast falloff approximation",
            "projectile": "fast primary bullets use traces; slower rounds use bounded straight travel at compiled initial speed",
            "grenade": "source arming gate, fuse mode, material reflection and unit attachment; conservative partition contacts, gravity, supported rest and blast falloff use native approximations",
            "pickup": "highest-weight supported source variant; source spawn time or collection default; overshield uses source duration with two extra shield layers and linear decay",
            "limits": "source animation events, homing, needler supercombine, full material damage modifiers, other equipment powerups and other gametypes are pending",
        },
    }, pc)


def write_gameplay(bake, output):
    """Emit packets into a caller-owned temporary build directory."""
    output = Path(output)
    (output / "gameplay.gmr").write_bytes(bake.rules)
    if bake.pc_rules is not None:
        (output / "gameplay-pc.gmr").write_bytes(bake.pc_rules)
    for key, (profile, pickups) in bake.maps.items():
        directory = output / "maps" / key
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "profile.gcf").write_bytes(profile)
        (directory / "pickups.gpk").write_bytes(pickups)
    (output / "gameplay-receipt.json").write_text(json.dumps(bake.receipt, indent=2) + "\n", encoding="utf-8")
