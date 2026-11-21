"""Prepare RGB555 additive texture tiles for an existing indexed framebuffer."""

from collections import Counter
from dataclasses import dataclass

from . import inputs, texturebake


@dataclass(frozen=True)
class AdditiveTiles:
    colors: tuple
    lookup: bytes
    tiles: tuple


def bake(tiles, palette, limit=16, cancelled=lambda: False):
    """Encode two texels per byte and one 256-entry blend row per source color."""
    if (type(limit) is not int or not 2 <= limit <= 16 or not palette
            or any(type(i) is not int or not 0 <= i < 256 or type(word) is not int or not 0 <= word <= 0x7fff
                   for i, word in palette.items())):
        raise inputs.InputError('Invalid additive palette bounds')
    tiles = tuple(tiles)
    histogram = Counter()
    for tile in tiles:
        inputs._check_cancel(cancelled)
        if (not tile or len(tile) % 2
                or any(type(word) is not int or not 0 <= word <= 0x7fff for word in tile)):
            raise inputs.InputError('Additive tiles require an even count of RGB555 texels')
        histogram.update(tile)
    histogram.pop(0, None)
    colors = tuple(dict.fromkeys(texturebake._palette(histogram, (), limit)))
    rgb = {index: texturebake._channels(word) for index, word in sorted(palette.items())}
    basis = tuple(map(texturebake._channels, colors))

    def distance(a, b):
        return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2

    # Keep black texels transparent, even when several palette entries share a word.
    indices = {0: 0}
    for word in histogram:
        target = texturebake._channels(word)
        indices[word] = min(range(len(basis)), key=lambda i: distance(target, basis[i]))
    lookup = bytearray(range(256))
    for additive in basis[1:]:
        inputs._check_cancel(cancelled)
        row = bytearray(range(256))
        for index, background in rgb.items():
            target = tuple(min(31, a + b) for a, b in zip(additive, background))
            row[index] = min(rgb, key=lambda candidate: (distance(target, rgb[candidate]), candidate != index))
        lookup.extend(row)
    packed = []
    for tile in tiles:
        inputs._check_cancel(cancelled)
        packed.append(bytes(indices[a] << 4 | indices[b] for a, b in zip(tile[::2], tile[1::2])))
    return AdditiveTiles(colors, bytes(lookup), tuple(packed))
