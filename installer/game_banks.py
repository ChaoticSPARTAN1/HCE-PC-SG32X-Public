"""Prepare exact chart payloads for the qualified 512 KiB SSF window."""

from collections import Counter
from dataclasses import dataclass
import hashlib
import struct

from . import inputs


PAGE_BYTES = 1 << 19
WINDOW_SLOT = 7
PAGE_COUNT = 32
FIXED_BYTES = WINDOW_SLOT * PAGE_BYTES
ROM_BYTES = PAGE_COUNT * PAGE_BYTES
MISSING = 0xFFFFFFFF
CHART_MISSING = 0xFFFF
FACE_BYTES = 6


@dataclass(frozen=True)
class BankedTexture:
    directory: bytes
    charts: bytes
    original_sha256: str

    @property
    def pages(self):
        return (len(self.charts) + PAGE_BYTES - 1) // PAGE_BYTES


def bvh_face_order(hierarchy_packet):
    """Return face indices in BVH spatial leaf order for coherent SSF texture paging."""
    if not isinstance(hierarchy_packet, (bytes, bytearray)) or len(hierarchy_packet) < 64:
        return None
    magic = hierarchy_packet[:4]
    if magic not in (b'BVH1', b'BVH2', b'BVH3'):
        return None
    faces, nodes = struct.unpack_from('>2I', hierarchy_packet, 12)
    compact = magic in (b'BVH2', b'BVH3')
    index_offset = 64 + nodes * (28 if compact else 32)
    elem_size = 2 if compact else 4
    end = index_offset + faces * elem_size
    if not faces or (end > len(hierarchy_packet) if magic == b'BVH3' else end != len(hierarchy_packet)):
        return None
    fmt = f'>{faces}{"H" if compact else "I"}'
    return struct.unpack_from(fmt, hierarchy_packet, index_offset)


def bank_textures(packet, cancelled=lambda: False, face_order=None, *, uniform_spread=0):
    """Split TXP5 into a BTX1 directory and one copy of each exact chart."""
    if not isinstance(packet, bytes) or len(packet) < 64:
        raise inputs.InputError('A complete TXP5 byte packet is required')
    if type(uniform_spread) is not int or uniform_spread < 0:
        raise inputs.InputError('Uniform chart spread threshold must be a non-negative integer')
    fields = list(struct.unpack_from('>16I', packet))
    magic, version, length, faces, size, palette, face_offset, palette_offset, pixel_offset, pixels = fields[:10]
    if ((magic, version, length) != (0x54585035, 1, len(packet)) or not faces or
            size not in (16, 32) or not 1 <= palette <= 252 or face_offset != 64 or
            palette_offset != 64 + faces * 20 or pixel_offset < palette_offset + palette * 2 or
            pixel_offset > length or pixels != length - pixel_offset or any(fields[10:])):
        raise inputs.InputError('TXP5 header or section extents are invalid')
    chart_size = size * size
    if pixels % chart_size or pixels > ROM_BYTES - FIXED_BYTES:
        raise inputs.InputError('Texture pixels exceed the aligned SSF page range')
    source_charts = memoryview(packet)[pixel_offset:]
    pal_rgb = None
    uniform_cache = None
    if uniform_spread > 0:
        pal_rgb = tuple(((w & 31), (w >> 5) & 31, (w >> 10) & 31)
                        for w in struct.unpack_from(f'>{palette}H', packet, palette_offset))
        uniform_cache = {}

    def uniform_mode(offset):
        if offset == MISSING:
            return None
        cached = uniform_cache.get(offset)
        if cached is not None:
            return None if cached < 0 else cached
        rel = offset - pixel_offset
        chart = source_charts[rel:rel + chart_size]
        cols = set(chart)
        if max(cols) >= palette:
            raise inputs.InputError('TXP5 chart references a color outside its palette')
        if len(cols) == 1:
            mode_idx = next(iter(cols))
            uniform_cache[offset] = mode_idx
            return mode_idx
        r0 = g0 = b0 = 31
        r1 = g1 = b1 = 0
        for c in cols:
            r, g, b = pal_rgb[c]
            if r < r0:
                r0 = r
            if r > r1:
                r1 = r
            if g < g0:
                g0 = g
            if g > g1:
                g1 = g
            if b < b0:
                b0 = b
            if b > b1:
                b1 = b
        if max(r1 - r0, g1 - g0, b1 - b0) <= uniform_spread:
            counts = Counter(chart)
            mode_idx = min(counts, key=lambda idx: (-counts[idx], idx))
            uniform_cache[offset] = mode_idx
            return mode_idx
        uniform_cache[offset] = -1
        return None

    unique = {}
    charts = bytearray()
    parsed_faces = []
    for index in range(faces):
        if not index % 256:
            inputs._check_cancel(cancelled)
        face, flags, flat, base, baked = struct.unpack_from('>5I', packet, face_offset + index * 20)
        if (face != index or flags & ~1 or flat >= palette or
                any(offset != MISSING and (offset < pixel_offset or offset > length - chart_size or
                    (offset - pixel_offset) % chart_size) for offset in (base, baked))):
            raise inputs.InputError('TXP5 face references an invalid aligned chart')
        if uniform_spread > 0 and (flags & 1) == 0:
            baked_mode = uniform_mode(baked)
            if baked_mode is not None:
                flat = baked_mode
                baked = MISSING
            base_mode = uniform_mode(base)
            if base_mode is not None:
                if baked == MISSING and baked_mode is None:
                    flat = base_mode
                base = MISSING
        parsed_faces.append((flags, flat, base, baked))

    def intern_chart(offset):
        if offset == MISSING:
            return CHART_MISSING
        rel = offset - pixel_offset
        chart = bytes(source_charts[rel:rel + chart_size])
        ordinal = unique.get(chart)
        if ordinal is None:
            ordinal = len(unique)
            unique[chart] = ordinal
            charts.extend(chart)
        return ordinal

    if face_order is not None and len(face_order) == faces:
        # Pack all baked charts contiguously in BVH spatial order first so active
        # WORLD_BAKED gameplay touches half as many SSF pages, then append base charts.
        for step, index in enumerate(face_order):
            if not step % 256:
                inputs._check_cancel(cancelled)
            if 0 <= index < faces:
                intern_chart(parsed_faces[index][3])
        for step, index in enumerate(face_order):
            if not step % 256:
                inputs._check_cancel(cancelled)
            if 0 <= index < faces:
                intern_chart(parsed_faces[index][2])
    elif uniform_spread > 0:
        for index, (_, _, _, baked) in enumerate(parsed_faces):
            if not index % 256:
                inputs._check_cancel(cancelled)
            intern_chart(baked)
        for index, (_, _, base, _) in enumerate(parsed_faces):
            if not index % 256:
                inputs._check_cancel(cancelled)
            intern_chart(base)
    else:
        for offset in range(0, pixels, chart_size):
            if not offset % PAGE_BYTES:
                inputs._check_cancel(cancelled)
            intern_chart(pixel_offset + offset)

    compact = bytearray()
    for index, (flags, flat, base, baked) in enumerate(parsed_faces):
        if not index % 256:
            inputs._check_cancel(cancelled)
        compact.extend(struct.pack('>BBHH', flags, flat, intern_chart(base), intern_chart(baked)))
    for index in range(0, len(charts), PAGE_BYTES):
        inputs._check_cancel(cancelled)
        if max(charts[index:index + PAGE_BYTES]) >= palette:
            raise inputs.InputError('TXP5 chart references a color outside its palette')
    fields[0] = 0x42545831  # BTX1
    fields[7] = 64 + len(compact)
    fields[8] = (fields[7] + 2 * palette + 3) & ~3
    fields[2] = fields[8]
    fields[9] = len(charts)
    fields[10] = WINDOW_SLOT
    fields[11] = PAGE_BYTES
    directory = (struct.pack('>16I', *fields) + compact +
                 packet[palette_offset:palette_offset + 2 * palette])
    directory += bytes(fields[8] - len(directory))
    return BankedTexture(directory, bytes(charts), hashlib.sha256(packet).hexdigest())


def far_asset_pages(texture, sizes):
    """Allocate full pages for exact packet bytes following the texture pages."""
    if not isinstance(texture, BankedTexture):
        raise inputs.InputError('A banked texture packet is required')
    first = WINDOW_SLOT + texture.pages
    if first + len(sizes) > PAGE_COUNT or any(type(size) is not int or not 0 < size <= PAGE_BYTES for size in sizes):
        raise inputs.InputError('Far packet must fit one available SSF page')
    return tuple(first + index for index in range(len(sizes)))


def packed_far_asset_offsets(texture, sizes, end_page):
    """Fit complete assets into mapper windows before the reserved pages."""
    first = WINDOW_SLOT + texture.pages
    if not first <= end_page <= PAGE_COUNT:
        raise inputs.InputError('Texture pages exceed the streamed cartridge window')
    used = []
    offsets = []
    for size in sizes:
        if type(size) is not int or not 0 < size <= PAGE_BYTES:
            raise inputs.InputError('Far packet must fit one SSF page')
        for i, end in enumerate(used):
            offset = (end + 3) & ~3
            if size <= PAGE_BYTES - offset:
                break
        else:
            i, offset = len(used), 0
            if first + i >= end_page:
                raise inputs.InputError('Packed assets exceed the streamed cartridge window')
            used.append(0)
        used[i] = offset + size
        offsets.append((first + i) * PAGE_BYTES + offset)
    return tuple(offsets)


def assemble_banked_rom(resident_image, texture, far_packets=(), *, offsets=None):
    """Append exact chart/sprite payloads behind the fixed slots and align pages."""
    if not isinstance(resident_image, (bytes, bytearray)) or not isinstance(texture, BankedTexture):
        raise inputs.InputError('A resident ROM image and bank texture packet are required')
    if len(resident_image) > FIXED_BYTES or texture.pages > PAGE_COUNT - WINDOW_SLOT:
        raise inputs.InputError('Map exceeds the fixed SSF slots or cartridge page budget')
    if not isinstance(far_packets, tuple) or any(not isinstance(packet, bytes) for packet in far_packets):
        raise inputs.InputError('Far packets must be an ordered tuple of bytes')
    if offsets is None:
        offsets = tuple(page * PAGE_BYTES for page in far_asset_pages(texture, tuple(map(len, far_packets))))
    image = bytearray(resident_image)
    image.extend(bytes(FIXED_BYTES - len(image)))
    image.extend(texture.charts)
    image.extend(bytes(-len(image) % PAGE_BYTES))
    previous_end = len(image)
    for offset, packet in sorted(zip(offsets, far_packets, strict=True)):
        end = offset + len(packet)
        if (not packet or offset < previous_end or offset & 3 or end > ROM_BYTES or
                (end - 1) // PAGE_BYTES != offset // PAGE_BYTES):
            raise inputs.InputError('Packed asset extent is outside its SSF page')
        image.extend(bytes(offset - len(image)))
        image.extend(packet)
        previous_end = end
    image.extend(bytes(-len(image) % PAGE_BYTES))
    return image


def adapt_pad_host(source, *, stream=False):
    """Insert mapper polling and request-aware overrides in the WRAM pad service."""
    if not isinstance(source, str):
        raise inputs.InputError('Host source text is required')
    mailbox = ('        clr.l (a4)\n        clr.l 4(a4)\n'
               '        clr.l 8(a4)\n        clr.l 12(a4)')
    if source.count(mailbox) != 1:
        raise inputs.InputError('Host mailbox bootstrap changed; mapper adaptation needs review')
    source = source.replace(mailbox, '        clr.l 4(a4)\n        clr.l 8(a4)\n'
                            '        clr.l 12(a4)\n        clr.l (a4)')
    for label in ('wait_active', 'wait_blank'):
        target = f'{label}:\n        move.b 0xc00008,d0'
        # Space stable COMM reads so the emulator does not idle the 68K while
        # the host is waiting for the next controller sampling scanline.
        replacement = (f'{label}:\n        tst.w 8(a4)\n        bpl bank_idle_{label}\n'
                       f'        bsr bank_host_service\nbank_idle_{label}:\n'
                       '        .rept 4\n        nop\n        .endr\n        move.b 0xc00008,d0')
        if source.count(target) != 1:
            raise inputs.InputError('Host pad wait loop changed; mapper adaptation needs review')
        source = source.replace(target, replacement)
    if stream:
        early_release = '        move.b #0,0xa15107\n'
        gate = '        lea 0xa15120,a4\n'
        if source.count(early_release) != 1 or source.count(gate) != 1:
            raise inputs.InputError('Stream boot ownership gate needs review')
        source = source.replace(early_release, '')
        source = source.replace(gate, gate + '        bsr map_boot_sync\n')
        source = source.replace('        bsr bank_host_service',
                                '        btst #6,8(a4)\n        beq 1f\n        bsr map_host_service\n'
                                '        bra 2f\n1:      bsr bank_host_service\n2:')
    target = '        move.w 8(a4),d6'
    if source.count(target) != 2 or source.count('\nram_end:') != 1:
        raise inputs.InputError('Host pad override or WRAM copy boundary changed')
    source = source.replace(target, '        bsr bank_host_pad_override')
    includes = '\n        .include "bank_host.s"\n'
    if stream:
        includes += '        .include "map_host.s"\n'
    return source.replace('\nram_end:', includes + 'ram_end:')
