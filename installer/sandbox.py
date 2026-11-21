"""Read source sandbox rules and bind runtime identities to explicit editions."""
from dataclasses import dataclass

from . import inputs, tagrecords

RULE_GROUPS = frozenset(("weap", "vehi", "bipd", "matg", "itmc", "jpt!", "proj", "phys", "eqip"))

# These are source tag identities, not baked game parameters or replacement assets.
WEAPONS = (
    ("xbox/beavercreek.map", "weapons\\pistol\\pistol"),
    ("xbox/beavercreek.map", "weapons\\assault rifle\\assault rifle"),
    ("xbox/beavercreek.map", "weapons\\sniper rifle\\sniper rifle"),
    ("xbox/beavercreek.map", "weapons\\rocket launcher\\rocket launcher"),
    ("xbox/beavercreek.map", "weapons\\needler\\needler"),
    ("xbox/beavercreek.map", "weapons\\plasma rifle\\plasma rifle"),
    ("xbox/beavercreek.map", "weapons\\shotgun\\shotgun"),
    ("xbox/beavercreek.map", "weapons\\plasma pistol\\plasma pistol"),
    ("pc/timberland.map", "weapons\\plasma_cannon\\plasma_cannon"),
    ("pc/timberland.map", "weapons\\flamethrower\\flamethrower"),
)
BANSHEE_ID = 3
VEHICLES = (
    ("xbox/beavercreek.map", "vehicles\\warthog\\warthog"),
    ("xbox/beavercreek.map", "vehicles\\ghost\\ghost_mp"),
    ("xbox/beavercreek.map", "vehicles\\scorpion\\scorpion_mp"),
    ("pc/timberland.map", "vehicles\\banshee\\banshee_mp"),
    ("pc/timberland.map", "vehicles\\rwarthog\\rwarthog"),
    ("pc/timberland.map", "vehicles\\c gun turret\\c gun turret_mp"),
    ("pc/timberland.map", "vehicles\\warthog\\mp_warthog"),
    ("pc/a50.map", "vehicles\\wraith\\wraith"),
)


@dataclass(frozen=True)
class SandboxRules:
    alias: str
    records: tuple

    def summary(self):
        groups = {}
        for record in self.records:
            groups[record.group] = groups.get(record.group, 0) + 1
        return {"alias": self.alias, "records": len(self.records), "groups": groups,
                "scope": "source scalar/nested rules and dependencies; target fixed-point simulation not baked"}


def decode_rules(document, schemas, cancelled=lambda: False):
    result = []
    for tag in document.tags:
        inputs._check_cancel(cancelled)
        if tag.group in RULE_GROUPS:
            result.append(tagrecords.read_tag(document, tag.datum, schemas, cancelled))
    return SandboxRules(document.observation.file.alias, tuple(result))


def bind_registry(scenes):
    def bind(selection, group):
        result = []
        for index, (alias, path) in enumerate(selection):
            scene = scenes.get(alias)
            if scene is None:
                raise inputs.InputError("Sandbox registry requires the explicit selected source: " + alias)
            matches = [r for r in scene.records if r.group == group and r.path == path]
            if len(matches) != 1:
                raise inputs.InputError("Sandbox source tag is missing or ambiguous: " + alias + ":" + path)
            record = matches[0]
            result.append({"runtime_id": index, "alias": alias, "datum": record.datum,
                           "path": path, "source_records_sha256": record.source_records_sha256})
        return tuple(result)
    return {"weapons": bind(WEAPONS, "weap"), "vehicles": bind(VEHICLES, "vehi"),
            "scope": "explicit baseline source bindings; edition-specific map records retained separately"}
