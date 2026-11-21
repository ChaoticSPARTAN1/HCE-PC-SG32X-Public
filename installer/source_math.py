"""Numeric format facts for preserved compiled source vertex channels."""
from .inputs import InputError


def component(raw, bits):
    if type(raw) is not int or type(bits) is not int or bits not in (10, 11, 16):
        raise InputError("Supported integer packed component required")
    magnitude = (1 << (bits - 1)) - 1
    value = (raw & magnitude) / magnitude
    return value - 1.0 if raw & (magnitude + 1) else value


def vector(raw):
    if type(raw) is not int or not 0 <= raw < 1 << 32:
        raise InputError("Packed uint32 source vector required")
    # Keep magnitude: the stored vector need not be a unit vector.
    return component(raw, 11), component(raw >> 11, 11), component(raw >> 22, 10)
