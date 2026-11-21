"""Retain source scenario spawn, objective, equipment and vehicle placements."""
from dataclasses import dataclass
import hashlib
import struct

from . import inputs, world


@dataclass(frozen=True)
class ScenarioPlacements:
    players: tuple
    objectives: tuple
    equipment: tuple
    vehicle_palette: tuple
    vehicles: tuple
    profiles: tuple
    source_records_sha256: str

    def summary(self):
        return {"players": len(self.players), "objectives": len(self.objectives),
                "equipment": len(self.equipment), "vehicle_palette": len(self.vehicle_palette),
                "vehicles": len(self.vehicles), "profiles": len(self.profiles),
                "source_records_sha256": self.source_records_sha256,
                "scope": "original scenario records; no spawn selection, gametype rules or runtime behavior"}


def decode_placements(document, schemas, cancelled=lambda: False):
    scenario = document.tags[document.scenario_datum & 0xFFFF]
    layout = schemas.layout("Scenario")
    record_hash = hashlib.sha256()

    def records(name):
        field = layout.field(name)
        structure = schemas.layout(field.definition["struct"])
        count, pointer = world._reflexive(document.read_tag, scenario.address + field.offset,
                                         structure.bytes, maximum=32767)
        for index in range(count):
            inputs._check_cancel(cancelled)
            raw = document.read_tag(pointer + index * structure.bytes, structure.bytes)
            record_hash.update(name.encode("ascii") + b"\0" + struct.pack("<I", index) + raw)
            yield structure, raw

    def values(structure, raw, name, fmt):
        return struct.unpack_from(fmt, raw, structure.field(name).offset)

    def vector(structure, raw, name, fmt):
        value = values(structure, raw, name, fmt)
        world._finite(value)
        return value

    def dependency(structure, raw, name, group=None):
        datum = values(structure, raw, name, "<4I")[3]
        tag = world._dependency(document, datum, group)
        return {"datum": datum, "group": tag.group if tag else None, "path": tag.path if tag else None}

    def types(structure, raw):
        value = tuple(values(structure, raw, "type " + str(i), "<H")[0] for i in range(4))
        if any(v >= len(schemas.definitions["ScenarioSpawnType"]["options"]) for v in value):
            raise inputs.InputError("Scenario spawn filter exceeds the pinned enum")
        return value

    bsp_count = len(world._regions(document, schemas))
    players = []
    for structure, raw in records("player starting locations"):
        bsp = values(structure, raw, "bsp index", "<h")[0]
        if bsp < -1 or bsp >= bsp_count:
            raise inputs.InputError("Player start references an invalid structure BSP")
        players.append({"position": vector(structure, raw, "position", "<3f"),
                        "facing": vector(structure, raw, "facing", "<f")[0],
                        "team": values(structure, raw, "team index", "<h")[0],
                        "bsp": bsp, "game_types": types(structure, raw)})
    objectives = []
    for structure, raw in records("netgame flags"):
        kind = values(structure, raw, "type", "<H")[0]
        if kind >= len(schemas.definitions["ScenarioNetgameFlagType"]["options"]):
            raise inputs.InputError("Scenario objective type exceeds the pinned enum")
        objectives.append({"position": vector(structure, raw, "position", "<3f"),
                           "facing": vector(structure, raw, "facing", "<f")[0], "type": kind,
                           "usage_id": values(structure, raw, "usage id", "<h")[0],
                           "weapon_group": dependency(structure, raw, "weapon group")})
    equipment = []
    for structure, raw in records("netgame equipment"):
        equipment.append({"position": vector(structure, raw, "position", "<3f"),
                          "facing": vector(structure, raw, "facing", "<f")[0],
                          "flags": values(structure, raw, "flags", "<I")[0],
                          "game_types": types(structure, raw),
                          "team": values(structure, raw, "team index", "<h")[0],
                          "spawn_time": values(structure, raw, "spawn time", "<h")[0],
                          "item_collection": dependency(structure, raw, "item collection", "itmc")})
    palette = tuple(dependency(structure, raw, "name", "vehi")
                    for structure, raw in records("vehicle palette"))
    vehicles = []
    for structure, raw in records("vehicles"):
        kind = values(structure, raw, "type", "<h")[0]
        if kind < -1 or kind >= len(palette):
            raise inputs.InputError("Vehicle placement references an invalid source palette entry")
        vehicles.append({"palette_index": kind,
                         "position": vector(structure, raw, "position", "<3f"),
                         "rotation": vector(structure, raw, "rotation", "<3f"),
                         "not_placed_flags": values(structure, raw, "not placed", "<H")[0],
                         "permutation": values(structure, raw, "desired permutation", "<h")[0],
                         "body_vitality": vector(structure, raw, "body vitality", "<f")[0],
                         "flags": values(structure, raw, "flags", "<I")[0],
                         "team": values(structure, raw, "multiplayer team index", "<b")[0],
                         "spawn_flags": values(structure, raw, "multiplayer spawn flags", "<H")[0]})
    profiles = []
    for structure, raw in records("player starting profile"):
        profiles.append({"name_bytes_hex": raw[:32].hex(),
                         "health_modifier": vector(structure, raw, "starting health modifier", "<f")[0],
                         "shield_modifier": vector(structure, raw, "starting shield modifier", "<f")[0],
                         "primary": dependency(structure, raw, "primary weapon", "weap"),
                         "primary_ammo": values(structure, raw, "primary rounds loaded", "<2h"),
                         "secondary": dependency(structure, raw, "secondary weapon", "weap"),
                         "secondary_ammo": values(structure, raw, "secondary rounds loaded", "<2h"),
                         "grenades": values(structure, raw, "starting fragmentation grenade count", "<4b")})
    return ScenarioPlacements(tuple(players), tuple(objectives), tuple(equipment), palette,
                              tuple(vehicles), tuple(profiles), record_hash.hexdigest())
