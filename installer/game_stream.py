"""Write the hardware-bounded map data and common EverDrive launcher."""

import struct
import zlib

from . import game_banks, game_cartridge, inputs, map_previews

SECTOR = 512
PREVIEW_PAGE = 30
PREVIEW_BYTES = (map_previews.CATALOG_HEADER.size + len(inputs.MAPS) * map_previews.PREVIEW_BYTES
                 + SECTOR - 1) & -SECTOR


def _bind_parser_code(stream, maps, cold, cancelled):
    """Every map carries the executable bytes used by this common launcher."""
    start = game_cartridge.COLD_CODE_OFFSET - game_cartridge.DIRECTORY_OFFSET
    capacity = game_cartridge.DATA_OFFSET - game_cartridge.COLD_CODE_OFFSET
    if not 0 < len(cold) <= capacity:
        raise inputs.InputError("Invalid common parser bytes")
    for row in maps:
        inputs._check_cancel(cancelled)
        stream.seek(row["offset"])
        overlay = bytearray(stream.read(row["bytes"]))
        if len(overlay) != row["bytes"] or len(overlay) < start + capacity or any(overlay[start:start + capacity]):
            raise inputs.InputError("Invalid parser slot in streamed map")
        overlay[start:start + len(cold)] = cold
        stream.seek(row["offset"] + start)
        stream.write(cold)
        row["crc32"] = zlib.crc32(overlay)
        row["sha256"] = game_cartridge.sha(overlay)


def build(profiles, output, cancelled, progress=None, *, startup_binary=None):
    output = output.resolve()
    keys = tuple(key for key, _, _ in inputs.MAPS)
    if tuple((key, map_id) for key, map_id, *_ in profiles) != tuple(zip(keys, range(len(keys)))):
        raise inputs.InputError("The streamed cartridge requires all 19 maps in registry order")

    previews = {}
    for key, _, packets, _ in profiles:
        packet = packets.get("map_preview")
        if not packet:
            raise inputs.InputError("A source preview is required for each streamed map")
        preview = packet.path.read_bytes()
        if game_cartridge.sha(preview) != packet.sha256:
            raise inputs.InputError("Source preview differs from its conversion receipt")
        previews[key] = preview
    preview_catalog = map_previews.pack(previews)
    preview_block = preview_catalog.ljust(PREVIEW_BYTES, b"\0")
    output.mkdir()
    pack = output / "MAPS.HXP"
    maxima, maps = {}, []
    with pack.open("x+b") as stream:
        stream.write(bytes(SECTOR))
        stream.write(preview_block)
        for key, map_id, packets, _ in profiles:
            if progress:
                progress(f"Packing streamed map {key}", map_id, len(keys))
            image, assets, dimensions = game_cartridge.prepare(map_id, packets, cancelled,
                                                               stream_end_page=PREVIEW_PAGE)
            if (len(image) > PREVIEW_PAGE * game_banks.PAGE_BYTES or
                    not dimensions["GAME_WORLD_COMPACT"] or not dimensions["GAME_BVH_COMPACT"]):
                raise game_cartridge.CartridgeLimit(f"{key} exceeds the streamed runtime profile")
            overlay = memoryview(image)[game_cartridge.DIRECTORY_OFFSET:]
            row = {"map": key, "id": map_id, "offset": stream.tell(), "bytes": len(overlay),
                   "assets": assets}
            maps.append(row)
            stream.write(overlay)
            for name, value in dimensions.items():
                maxima[name] = max(value, maxima.get(name, 0))
        size = stream.tell()
        if progress:
            progress("Linking EverDrive launcher", 0, 1)
        _, boot_map, boot_packets, _ = profiles[0]
        rom, receipt = game_cartridge.link(boot_map, boot_packets, output / "launcher", cancelled,
                                           stream_capacities=maxima, startup_binary=startup_binary)
        with rom.open("rb") as launcher:
            launcher.seek(receipt["cold_code_offset"])
            cold = launcher.read(receipt["cold_code_bytes"])
        if game_cartridge.sha(cold) != receipt["cold_code_sha256"]:
            raise inputs.InputError("Common parser bytes differ from the launcher receipt")
        _bind_parser_code(stream, maps, cold, cancelled)
        header = struct.pack(">4s4I", b"HXP2", 2, len(maps), size, zlib.crc32(preview_block))
        header += b"".join(struct.pack(">4I", row["id"], row["offset"], row["bytes"], row["crc32"]) for row in maps)
        stream.seek(0)
        stream.write(header.ljust(SECTOR, b"\0"))
    from . import game_pocket
    pocket_rom, pocket_receipt = game_pocket.link(rom, receipt, output / "pocket-launcher", cancelled)
    from .game_reuse import _file_record
    return {"rom": rom.relative_to(output.parent).as_posix(), "pack": pack.relative_to(output.parent).as_posix(),
            "rom_sha256": receipt["sha256"], "pack_sha256": _file_record(pack, cancelled)["sha256"],
            "pocket_rom": pocket_rom.relative_to(output.parent).as_posix(),
            "pocket_rom_sha256": pocket_receipt["sha256"], "pocket_rom_bytes": pocket_receipt["bytes"],
            "pocket_adapter_sha256": pocket_receipt["adapter_source_sha256"],
            "rom_bytes": receipt["bytes"], "pack_bytes": size, "preview_bytes": len(preview_catalog),
            "preview_sha256": game_cartridge.sha(preview_catalog), "maps": maps}
