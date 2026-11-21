"""Interpret the pinned software layout component; no game data is bundled."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re

from .inputs import InputError, _reject_reparse

LOCK_SHA256 = "4a920e1587ee9c80cf144c2d558054e1bb12e5ad3b9d79c2309f5198820cf547"
REVISION = "696830ff80af227e84e7237c2ef26eb2301ed110"
COMPONENT = Path(__file__).resolve().parents[1] / "third_party/tag_layouts"

WIDTHS = {
    "int8": 1, "uint8": 1,
    "int16": 2, "uint16": 2, "Index": 2,
    "int32": 4, "uint32": 4, "float": 4, "Angle": 4, "Fraction": 4,
    "TagID": 4, "TagFourCC": 4, "Pointer": 4, "ColorARGBInt": 4,
    "Point2D": 8, "Point3D": 12, "Vector2D": 8, "Vector3D": 12,
    "Euler2D": 8, "Euler3D": 12, "ColorRGB": 12, "ColorARGB": 16,
    "Quaternion": 16, "Plane2D": 12, "Plane3D": 16, "Matrix": 36,
    "Rectangle2D": 8, "Point2DInt": 4, "TagString": 32,
    "ScenarioScriptNodeValue": 4,
    "TagDependency": 16, "TagReflexive": 12, "TagDataOffset": 20,
}


@dataclass(frozen=True)
class LayoutField:
    name: str
    owner: str
    offset: int
    width: int
    count: int
    type: str
    definition: dict

    @property
    def bytes(self):
        return self.width * self.count


@dataclass(frozen=True)
class StructLayout:
    name: str
    bytes: int
    fields: tuple[LayoutField, ...]

    def field(self, name, declared_in=None):
        matches = [f for f in self.fields if f.name == name and
                   (declared_in is None or f.owner == declared_in)]
        if len(matches) != 1:
            raise InputError("Missing or ambiguous schema field: " + self.name + "." + name)
        return matches[0]


class LayoutCatalog:
    def __init__(self, component=COMPONENT):
        _reject_reparse(Path(component))
        self.root = Path(component).resolve()
        lock_bytes = (self.root / "source-lock.json").read_bytes()
        if hashlib.sha256(lock_bytes).hexdigest() != LOCK_SHA256:
            raise InputError("Tag-layout component lock differs from the reviewed pin")
        lock = json.loads(lock_bytes)
        if lock["revision"] != REVISION:
            raise InputError("Unexpected tag-layout revision")
        self.definitions, self._layouts, self._active = {}, {}, set()
        self.classes, self.fourcc = {}, {}
        for record in lock["files"]:
            _reject_reparse(self.root / record["file"])
            path = (self.root / record["file"]).resolve()
            if not path.is_relative_to(self.root) or path.is_symlink():
                raise InputError("Layout component path escapes its root")
            if path.stat().st_size != record["bytes"] or record["bytes"] > 1 << 20:
                raise InputError("Unexpected layout component size")
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() != record["sha256"]:
                raise InputError("Layout component hash mismatch: " + record["file"])
            if path.suffix == ".json":
                for entry in json.loads(data):
                    name = entry["name"]
                    if name in self.definitions:
                        raise InputError("Duplicate schema definition: " + name)
                    self.definitions[name] = entry
                    if "class" in entry:
                        self.classes[entry["class"]] = name
            elif path.name == "fourcc.hpp":
                text = data.decode("utf-8")
                for name, number in re.findall(r"TAG_FOURCC_([A-Z_]+)\s*=\s*(0x[0-9A-Fa-f]+)", text):
                    value = int(number, 16).to_bytes(4, "big").decode("ascii")
                    self.fourcc[value] = name.lower()

    def for_group(self, group):
        class_name = self.fourcc.get(group)
        name = self.classes.get(class_name)
        if name is None:
            raise InputError("No pinned schema for source tag class: " + group)
        return self.layout(name)

    def _width(self, kind):
        if kind in WIDTHS:
            return WIDTHS[kind]
        definition = self.definitions.get(kind)
        if definition is None:
            raise InputError("Unknown schema field type: " + kind)
        if definition["type"] == "enum":
            return 2
        if definition["type"] == "bitfield":
            if definition["width"] not in (8, 16, 32):
                raise InputError("Unsupported schema bitfield width")
            return definition["width"] // 8
        if definition["type"] == "struct":
            return self.layout(kind).bytes
        raise InputError("Unsupported schema field kind: " + kind)

    def layout(self, name):
        if name in self._layouts:
            return self._layouts[name]
        if name in self._active or len(self._active) > 64:
            raise InputError("Schema inheritance/embedding recursion is invalid")
        definition = self.definitions.get(name)
        if definition is None or definition["type"] != "struct":
            raise InputError("Unknown schema structure: " + name)
        total = definition["size"]
        if type(total) is not int or not 0 < total <= 1 << 20:
            raise InputError("Schema structure size exceeds its bound")
        self._active.add(name)
        try:
            fields, offset = [], 0
            if "inherits" in definition:
                parent = self.layout(definition["inherits"])
                fields.extend(parent.fields)
                offset = parent.bytes
            for field in definition.get("fields", ()):
                kind = field["type"]
                if kind == "pad":
                    width, count = field["size"], 1
                else:
                    width = self._width(kind)
                    count = field.get("count", 1) * (2 if field.get("bounds") else 1)
                if (type(width) is not int or type(count) is not int or
                        width < 0 or count <= 0 or offset + width * count > total):
                    raise InputError("Schema field extent exceeds its structure")
                fields.append(LayoutField(field.get("name", ""), name, offset,
                                          width, count, kind, field))
                offset += width * count
            if offset != total:
                raise InputError("Schema field sizes do not match declared size: " + name)
            layout = StructLayout(name, total, tuple(fields))
            self._layouts[name] = layout
            return layout
        finally:
            self._active.remove(name)
