"""Retain bounded tag records and nested bindings from pinned layouts."""
from dataclasses import dataclass
import hashlib
import struct

from . import inputs, world

FORMATS = {"int8": "b", "uint8": "B", "int16": "h", "uint16": "H", "Index": "h",
           "int32": "i", "uint32": "I", "float": "f", "Angle": "f", "Fraction": "f",
           "TagID": "I", "Pointer": "I", "ColorARGBInt": "I", "Point2DInt": "2h",
           "Point2D": "2f", "Point3D": "3f", "Vector2D": "2f", "Vector3D": "3f",
           "Euler2D": "2f", "Euler3D": "3f", "ColorRGB": "3f", "ColorARGB": "4f",
           "Quaternion": "4f", "Plane2D": "3f", "Plane3D": "4f", "Matrix": "9f"}


@dataclass(frozen=True)
class TagRecord:
    datum: int
    group: str
    path: str
    fields: tuple
    bitmap_datums: tuple
    source_records_sha256: str


def read_tag(document, datum, schemas, cancelled=lambda: False):
    tag = world._dependency(document, datum)
    if tag is None:
        raise inputs.InputError("A source tag is required")
    layout = schemas.for_group(tag.group)
    budget, bitmap_datums, active = [0], set(), set()
    digest = hashlib.sha256()

    def decode(address, structure, depth):
        inputs._check_cancel(cancelled)
        if depth > 16 or budget[0] >= 100000 or (address, structure.name) in active:
            raise inputs.InputError("Tag nested-record depth, cycle or count exceeds its bound")
        budget[0] += 1
        active.add((address, structure.name))
        raw = document.read_tag(address, structure.bytes)
        digest.update(structure.name.encode("ascii") + b"\0" + raw)
        fields = []
        try:
            for field in structure.fields:
                inputs._check_cancel(cancelled)
                if field.type == "pad":
                    continue
                data = raw[field.offset:field.offset + field.bytes]
                value = {"name": field.name, "owner": field.owner, "type": field.type,
                         "source_bytes_hex": data.hex()}
                if field.type == "TagDependency":
                    declared, _, _, dependency = struct.unpack("<4I", data)
                    bound = world._dependency(document, dependency)
                    value["dependency"] = {"datum": dependency, "declared_group_u32": declared,
                                           "group": bound.group if bound else None,
                                           "path": bound.path if bound else None}
                    if bound and bound.group == "bitm":
                        bitmap_datums.add(dependency)
                elif field.type == "TagReflexive":
                    child = schemas.layout(field.definition["struct"])
                    count, pointer = world._reflexive(document.read_tag, address + field.offset,
                                                     child.bytes, maximum=100000 - budget[0])
                    value["records"] = tuple(decode(pointer + i * child.bytes, child, depth + 1) for i in range(count))
                elif field.type in FORMATS:
                    fmt = "<" + FORMATS[field.type] * field.count
                    values = struct.unpack(fmt, data)
                    if FORMATS[field.type].endswith("f"):
                        world._finite(values)
                    value["values"] = values
                elif field.type == "TagString":
                    value["text_bytes_hex"] = data.split(b"\0", 1)[0].hex()
                elif field.type in schemas.definitions:
                    definition = schemas.definitions[field.type]
                    if definition["type"] in ("enum", "bitfield"):
                        value["values"] = tuple(int.from_bytes(data[i:i + field.width], "little")
                                                 for i in range(0, len(data), field.width))
                    elif definition["type"] == "struct":
                        value["records"] = tuple(decode(address + field.offset + i * field.width,
                                                         schemas.layout(field.type), depth + 1)
                                                  for i in range(field.count))
                fields.append(value)
        finally:
            active.remove((address, structure.name))
        return tuple(fields)

    fields = decode(tag.address, layout, 0)
    return TagRecord(datum, tag.group, tag.path, fields, tuple(sorted(bitmap_datums)), digest.hexdigest())
