"""Pack verified source-derived Banshee sprite bakes for the 32X."""
from io import BytesIO
import hashlib
import json
from pathlib import Path

from . import inputs, sandbox

MANIFEST_SHA256 = "d0d4a86587711f7e98ef69ac4c3abe889ede4da75456c2d1debe3cdf46904d2e"
CACHE_PINS = {
    "pc/deathisland.map": "6b8effa483d43326215a763db077d3fa2cec4933738c7d49171a7dac0422881e",
    "pc/timberland.map": "de76291c3bb921dbffa8d1a7be49d6aad870b19ecbac2f4c465984db91e66daf",
    "pc/bitmaps.map": "f72065126830597e2a6d4e5cca88bcfc89e6e5564630f175b47ed885a597b6e2",
}
MODEL_PATH = r"vehicles\banshee\banshee"
IMAGE_NAME = "banshee_near96.png"


def _read(path, maximum):
    inputs._reject_reparse(path)
    with path.open("rb") as stream:
        raw = stream.read(maximum + 1)
    if not 0 < len(raw) <= maximum:
        raise inputs.InputError("Banshee bake input exceeds its size bound")
    return raw


def load(folder, expected, cancelled):
    """Load the audited bake only with its matching owned PC sources."""
    if folder is None:
        return None
    if any(expected.get(alias) != digest for alias, digest in CACHE_PINS.items()):
        raise inputs.InputError("Banshee bake requires its verified PC maps and bitmap resource")
    from PIL import Image
    from .gameplay_sprites import Sprite, VEHICLE

    directory = Path(folder).absolute()
    raw = _read(directory / "banshee_near.json", 2 << 20)
    if hashlib.sha256(raw).hexdigest() != MANIFEST_SHA256:
        raise inputs.InputError("Banshee bake manifest differs from the verified source export")
    manifest = json.loads(raw)
    pixels = _read(directory / IMAGE_NAME, 4 << 20)
    sheet = manifest["sheets"][IMAGE_NAME]
    if hashlib.sha256(pixels).hexdigest() != sheet["sha256"]:
        raise inputs.InputError("Banshee sheet differs from its verified bake manifest")
    with Image.open(BytesIO(pixels), formats=("PNG",)) as source:
        if source.size != (sheet["width"], sheet["height"]) or source.n_frames != 1:
            raise inputs.InputError("Banshee sheet dimensions differ from the bake")
        image = source.convert("RGBA")
    lookup = {(cell["yaw"], cell["pitch"]): cell for cell in manifest["cells"]}
    sprites = []
    for elevation, pitch in enumerate((0, -15, 15)):
        for direction in range(8):
            inputs._check_cancel(cancelled)
            # Convert the bake's camera basis and handedness to the 32X frame.
            cell = lookup[((2 - direction) % 8 * 45, pitch)]
            x, y, w, h = (cell[key] for key in ("x", "y", "w", "h"))
            frame = image.crop((x, y, x + w, y + h))
            frame.putalpha(frame.getchannel("A").point(lambda value: 255 if value >= 128 else 0))
            left, top, right, bottom = frame.getchannel("A").getbbox()
            frame = frame.crop((left, top, right, bottom)).transpose(Image.Transpose.FLIP_LEFT_RIGHT)
            anchor_x, anchor_y = cell["anchor"]
            scale = 65536 / cell["px_per_wu"]
            dimensions = tuple(round(value * scale) for value in (right - left, bottom - top,
                                anchor_x - (left + right) / 2, anchor_y - (top + bottom) / 2))
            frame.thumbnail((48, 48), Image.Resampling.NEAREST)
            sprites.append(Sprite(VEHICLE, sandbox.BANSHEE_ID, 8 * elevation + direction, frame.width, frame.height,
                                  frame.tobytes(), dimensions))
    receipt = {"kind": "PC Banshee", "manifest_sha256": MANIFEST_SHA256, "sheet_sha256": sheet["sha256"],
               "geometry_sha256": manifest["source_geometry_sha256"], "model": MODEL_PATH,
               "cache_sha256": CACHE_PINS, "views": len(sprites),
               "scope": "Verified original highest source bake, eight yaw angles and three elevations."}
    return tuple(sprites), receipt
