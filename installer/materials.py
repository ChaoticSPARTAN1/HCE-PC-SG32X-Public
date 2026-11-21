"""Retain source shader parameters and nested bitmap bindings."""
from . import inputs, tagrecords, world

ShaderRecord = tagrecords.TagRecord


def read_shader(document, datum, schemas, cancelled=lambda: False):
    tag = world._dependency(document, datum)
    if tag is None or tag.group not in ("senv", "soso", "sotr", "schi", "scex", "swat", "sgla", "smet", "spla"):
        raise inputs.InputError("A supported source shader tag is required")
    return tagrecords.read_tag(document, datum, schemas, cancelled)
