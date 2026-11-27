# Controller protocol provenance

The controller service and mailbox reader are original implementations. No external source routine, startup blob or game media is copied into this directory. The factual reference is the primary SGDK implementation at immutable revision `ef9292c03fe33a2f8af3a2589ab856a53dcef35c` (v2.11), which declares the MIT licence. This records protocol evidence, not blanket licensing for other components.

| Reference | SHA-256 |
|---|---|
| [src/joy.c](https://raw.githubusercontent.com/Stephane-D/SGDK/ef9292c03fe33a2f8af3a2589ab856a53dcef35c/src/joy.c) | `bc04f373b65de8e570fbdf88d0fd4737f9bcd740891f58e7a01b1975226f48c6` |
| [src/z80_ctrl.c](https://raw.githubusercontent.com/Stephane-D/SGDK/ef9292c03fe33a2f8af3a2589ab856a53dcef35c/src/z80_ctrl.c) | `fad6c033ca528901cd47d91ce6b0c0dbe1d1ce7b0dddd10261bc06a6a9129b9b` |
| [inc/vdp.h](https://raw.githubusercontent.com/Stephane-D/SGDK/ef9292c03fe33a2f8af3a2589ab856a53dcef35c/inc/vdp.h) | `19f6d2d2169aaaec67128883739e0522ad5851c6a96e204a4f20ef8adf001231` |
| [license.txt](https://raw.githubusercontent.com/Stephane-D/SGDK/ef9292c03fe33a2f8af3a2589ab856a53dcef35c/license.txt) | `991fa8411c28f7aa81d522dc44ad5dec40a5d84ee158f3455d5f09e33c04a8d6` |

The TH protocol facts used are: port data at `0xA10003/05`, direction at `0xA10009/0B`, TH output bit six, active-low button lines, four successive low/high phases, low-phase identification and the extended Z/Y/X/Mode nibble. The fourth low phase disambiguates a three-button pad reporting opposite directional inputs. The Z80 bus reference establishes request/grant and reset interaction. The VDP counter reference establishes the byte-addressed vertical counter. No commercial controller model can be inferred from this protocol.

Original implementation differences: this service stores raw phase observations, validates absent-pad signatures, bounds bus waits, keeps independent per-port overrides, publishes a sequence-tagged COMM snapshot, and does not adopt peripheral/multitap/lightgun/mouse support. Manual six-button capability never fabricates extended button states from a detected three-button signature.

The independent diagnostic reuses the owning project's authored boot wrappers, linker layout, tiny diagnostic letterforms and libretro harness conventions. The existing external startup input remains private and hash-pinned by the build contract; it is not redistributed here. Compiler/binutils/emulator pins remain in the existing diagnostic toolchain locks.

The libretro button-ID mapping was checked against the primary [PicoDrive source](https://github.com/libretro/picodrive/blob/1890c2932234c9d30f4cd3851d02228baae8f09e/platform/libretro/libretro.c) corresponding to the pinned emulator. That external implementation is not copied into the target. The harness supplies controller API values and reads target-written RAM plus real video callbacks, never injecting fabricated target state.

No dependency licence or historical review constitutes publication clearance. Any future actual external code transfer must include the exact source revision, file hash, licence text, modification record and destination before packaging.
