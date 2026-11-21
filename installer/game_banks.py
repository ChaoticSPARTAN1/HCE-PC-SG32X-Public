"""Prepare exact chart payloads for the qualified 512 KiB SSF window."""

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


def bank_textures(packet, cancelled=lambda: False):
    """Split TXP5 into a BTX1 directory and one copy of each exact chart."""
    if not isinstance(packet, bytes) or len(packet) < 64:
        raise inputs.InputError('A complete TXP5 byte packet is required')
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
    unique = {}
    chart_indices = []
    charts = bytearray()
    for offset in range(0, pixels, chart_size):
        if not offset % PAGE_BYTES:
            inputs._check_cancel(cancelled)
        chart = bytes(source_charts[offset:offset + chart_size])
        if chart not in unique:
            unique[chart] = len(unique)
            charts.extend(chart)
        chart_indices.append(unique[chart])
    compact = bytearray()
    for index in range(faces):
        if not index % 256:
            inputs._check_cancel(cancelled)
        face, flags, flat, base, baked = struct.unpack_from('>5I', packet, face_offset + index * 20)
        if (face != index or flags & ~1 or flat >= palette or
                any(offset != MISSING and (offset < pixel_offset or offset > length - chart_size or
                    (offset - pixel_offset) % chart_size) for offset in (base, baked))):
            raise inputs.InputError('TXP5 face references an invalid aligned chart')
        ordinals = tuple(chart_indices[(offset - pixel_offset) // chart_size] if offset != MISSING else CHART_MISSING
                         for offset in (base, baked))
        compact.extend(struct.pack('>BBHH', flags, flat, *ordinals))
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
