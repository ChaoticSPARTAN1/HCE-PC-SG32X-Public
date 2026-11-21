# Local dependencies

The installer requires the following local dependencies.

| Dependency | Local location or input |
| --- | --- |
| Python 3.14 with Tk | System installation |
| Pillow 13.0.0 | Project environment, installed through installer/requirements.txt |
| SH-2 GCC 15.2.0 and target libgcc | tools-local/sh2-c/install |
| SH binutils | tools-local/sh-elf/bin |
| 68000 binutils from SGDK 2.11 | tools-local/sgdk/bin |
| 32X startup input | GUI selection or --startup-binary file |
| Extracted backup map and resource files | GUI Xbox and PC source-folder selections |

The two native tool locks are [diagnostic/toolchain-lock.json](diagnostic/toolchain-lock.json) and [diagnostic-c/toolchain-lock.json](diagnostic-c/toolchain-lock.json). The first records archive URLs and digests for the SH and 68000 tools. The second records the compiler source revision, archive digest and exact local tool file identities. GCC build settings are described in [diagnostic-c/README.md](diagnostic-c/README.md).

The native compiler was built locally. A freshly compiled toolchain can have different binary hashes. The installer rejects a toolchain whose locked file identities differ. Portable installation of that exact native toolchain remains an external prerequisite.

The selected startup input must be a regular file of 1040 bytes matching SHA-256 `1560453ebb511bfbec67be147c0c067f926c4012659bf8bf65d9478ae2ac7103`. Leaving the GUI field empty preserves the local default `assets-local/32x-startup.bin`.

PicoDrive is optional for emulator diagnostics and has its own pin in diagnostic/toolchain-lock.json. The nightly download URL is mutable, so obtain and verify the exact pinned artifact before running emulator checks.

Game inputs, generated assets, ROMs, BIOS and startup binaries, compiled tools, saves and machine configuration stay in local ignored storage.
