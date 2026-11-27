# Chaotic 32X Pocket launcher transport

The Pocket adapter implements the same 68000 mailbox as the original stream host. It sends file ranges to the Chaotic 32X registers at `0xA130A0` and checks the completed length before releasing the cartridge window. The Pocket profile provides the data via read-only deferred APF slot 30.

`pocket_map_host.s` is the owner-provided transport adapter from the Chaotic 32X project, originally `halo-pocket/map_host.s`. The verbatim transfer retains SHA-256 `e6a3e475137b8bc3124c774c32703dc96474b51a8e9ab2151a79f09a8fc01b02`. The adapter replaces EverDrive file operations in the existing mailbox service with hardware-specific register operations. It contains no ROM, BIOS, or stream data.

The installer freezes this adapter with the other host sources. `installer.game_pocket.link` accepts the launcher, its build receipt, and a fresh output directory. It rebuilds the baseline host using the pinned SGDK tools and compares it with both the original host binary and the launcher. It then builds the Pocket host through the same include path with the pinned adapter. Older build snapshots can supply the same hash-pinned adapter as an explicit input.

The resulting launcher changes only the 68000 host window from `0x800` up to `0x1000` and the header checksum at `0x18E`. It can use the same data sidecar as the baseline launcher. The Pocket core binds that sidecar to `Assets/chaotic32x/common/MAPS.HXP`.
