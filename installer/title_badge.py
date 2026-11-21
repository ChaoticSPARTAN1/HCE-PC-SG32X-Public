"""Convert a user-supplied title badge to a bounded native indexed image."""

from io import BytesIO
from pathlib import Path
import hashlib
import struct

from . import bitmaps, inputs


def _original():
    from PIL import Image, ImageDraw

    scale = 3
    image = Image.new('RGB', (96 * scale, 44 * scale), '#352016')
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((2 * scale, 2 * scale, 94 * scale, 42 * scale), radius=5 * scale,
                           fill='#f3bd43', outline='#85501e', width=2 * scale)
    draw.line((8 * scale, 5 * scale, 87 * scale, 5 * scale), fill='#ffe7a0', width=scale)
    draw.line((9 * scale, 38 * scale, 86 * scale, 38 * scale), fill='#be7825', width=scale)
    letters = (
        ((16, 12), (33, 12), (38, 16), (38, 20), (34, 22), (39, 25), (39, 30), (34, 34),
         (15, 34), (15, 28), (20, 28), (20, 29), (31, 29), (32, 28), (32, 25), (22, 25),
         (22, 20), (31, 20), (32, 19), (32, 17), (20, 17), (20, 18), (15, 18)),
        ((44, 12), (60, 12), (64, 16), (64, 21), (60, 25), (50, 25), (49, 26), (49, 29),
         (59, 29), (59, 27), (64, 27), (64, 34), (43, 34), (43, 24), (48, 20), (57, 20),
         (58, 19), (58, 17), (49, 17), (49, 18), (43, 18)),
        ((68, 12), (77, 12), (77, 14), (80, 18), (83, 14), (83, 12), (91, 12), (91, 16),
         (88, 16), (83, 22), (89, 29), (92, 29), (92, 34), (82, 34), (82, 31), (79, 27),
         (76, 31), (76, 34), (67, 34), (67, 29), (70, 29), (76, 22), (71, 16), (68, 16)),
    )
    # Center the combined lettering and shadow on the plate.
    center_x = -5 * scale
    center_y = -(3 * scale + 1) // 2
    for color, dx, dy in (('#752e1a', 0, 1), ('#c4271c', -1, 0)):
        for glyph in letters:
            draw.polygon([((x + dx) * scale + center_x, (y + dy) * scale + center_y)
                          for x, y in glyph], fill=color)
    return image


def _check_static_png(source):
    if len(source) < 33 or source[:16] != b'\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR':
        raise inputs.InputError('Title badge is not a readable PNG image')
    width, height = struct.unpack_from('>II', source, 16)
    if not 1 <= width <= 2048 or not 1 <= height <= 2048:
        raise inputs.InputError('Title badge requires a PNG with dimensions from 1 to 2048 pixels')

    # Check the canvas and reject animation before Pillow opens the file.
    offset = 33
    while offset + 12 <= len(source):
        chunk_size, kind = struct.unpack_from('>I4s', source, offset)
        offset += 12 + chunk_size
        if offset > len(source):
            break
        if kind in (b'acTL', b'fcTL', b'fdAT'):
            raise inputs.InputError('Title badge requires a static PNG image')
        if kind == b'IEND' and chunk_size == 0:
            return
    raise inputs.InputError('Title badge is not a readable PNG image')


def _load_png(path, Image):
    path = Path(path).absolute()
    inputs._reject_reparse(path)
    with path.open('rb') as stream:
        source = stream.read(2 ** 20 + 1)
    if not 1 <= len(source) <= 2 ** 20:
        raise inputs.InputError('Title badge PNG exceeds its source size bound')
    _check_static_png(source)
    try:
        with Image.open(BytesIO(source), formats=('PNG',)) as image:
            image = image.convert('RGB')
    except OSError as error:
        raise inputs.InputError('Title badge is not a readable PNG image') from error
    return image, hashlib.sha256(source).hexdigest()


def bake(path=None):
    Image = bitmaps.pillow_image()
    image, source_sha = _load_png(path, Image) if path else (_original(), None)
    if source_sha is None:
        source_sha = hashlib.sha256(image.tobytes()).hexdigest()
    image = image.resize((96, 44), Image.Resampling.LANCZOS).quantize(colors=16)
    colors = bytes(image.getpalette()[:48]).ljust(48, b'\0')
    palette = [((r * 31 + 127) // 255) | ((g * 31 + 127) // 255) << 5 | ((b * 31 + 127) // 255) << 10
               for r, g, b in zip(colors[::3], colors[1::3], colors[2::3])]
    indexes = image.tobytes()
    packet = struct.pack('>4sHH16H', b'TBD1', 96, 44, *palette) + bytes(
        indexes[i] << 4 | indexes[i + 1] for i in range(0, len(indexes), 2))
    return packet, {'source': 'user-supplied PNG' if path else 'original 32X lettering', 'source_sha256': source_sha,
                    'sha256': hashlib.sha256(packet).hexdigest(), 'width': 96, 'height': 44}
