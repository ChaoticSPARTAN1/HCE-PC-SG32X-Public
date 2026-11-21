# Independent 32X framebuffer diagnostic

This cartridge milestone displays original diagnostic text, a grid, palette strips, a sixteen-bit binary frame counter and moving markers through the actual SH-2 framebuffer. The display uses 320×224 indexed-eight-bit video and flips the two physical framebuffer banks at vertical blank. The upper and lower labeled regions exercise different screen locations; they are not independent game cameras. The slave SH-2 parks. No game runtime, game art, audio, controller service or source converter is linked.

The source remains separate from `runtime/`: no unsupported host contract changes status because this diagnostic works. The full game scope, source fidelity and one/two-human performance requirements remain open.

## Local prerequisites

Use Windows Python 3.14 and Pillow 12.1.1 for the tested capture path. Building requires only Python and the five pinned assembler/linker/objcopy executables in [toolchain-lock.json](toolchain-lock.json). The DreamSDK package's GCC is configured for SH-4 and rejects `-m2`; it is not used. Its binutils do support big-endian SH-2. No C library, compiler support library, SGDK runtime or emulator code is linked into the cartridge.

Keep tool archives, extracted tools and upstream reference sources private. Obtain the packages from the exact primary URLs in the lock, check archive SHA-256 before extraction, reject absolute/traversal/link targets outside the extraction directory, then check individual executable hashes. The libretro nightly URL is mutable; the tested exact-hash archive must be retained privately. A future nightly that has different bytes is a different emulator and fails the pin.

The startup input is a separately authorized local extraction from an owned cartridge, not a source-code dependency supplied here. It must be exactly 1,040 bytes, covering source ROM offsets `[0x3F0,0x800)`, and match the independently recorded private provenance receipt and required SHA-256. The build accepts only the external input and validates its size and hash. Do not insert the bytes into authored source, shareable packages or tests. See [SOURCE-NOTICES.md](SOURCE-NOTICES.md).

## Build and verify

Run from the owning project root after preparing the private inputs:

```powershell
python -B diagnostic/build.py --sh-tools tools-local/sh-elf/bin --md-tools tools-local/sgdk/bin --bootstrap assets-local/32x-startup.bin --bootstrap-sha256 1560453ebb511bfbec67be147c0c067f926c4012659bf8bf65d9478ae2ac7103

python -B diagnostic/verify.py --sh-tools tools-local/sh-elf/bin --md-tools tools-local/sgdk/bin --bootstrap assets-local/32x-startup.bin --bootstrap-sha256 1560453ebb511bfbec67be147c0c067f926c4012659bf8bf65d9478ae2ac7103 --core tools-local/picodrive/picodrive_libretro.dll
```

The cartridge is `build/diagnostic/32x-framebuffer-diagnostic.32x`; its size is 131,072 bytes and its SHA-256 is `a7ca78a2ea42fd088836f0b79abc7a2448572819597f747927d28ef823f4d22c`. The two independent rebuilds must match byte for byte. Each build writes a source/input/tool-lock receipt beside its ROM. Master/slave reset vectors carry explicit PC/SP records, and the master purges/disables its cache before hardware initialization.

Verification runs the unmodified pinned libretro DLL with an empty system directory, no external BIOS, accurate rendering, frameskip disabled, no CPU overclock and no pressed buttons. It exercises NTSC/three-button, PAL/six-button and NTSC/six-button/dynamic-recompiler configurations for 600 emulator frames each. This tests display compatibility with those core settings; it does not implement or validate controller detection/actions.

`capture.py` saves RGB565 pixels received from the emulator's software-video callback as PNG files. It never renders the expected picture on the host. It decodes the binary counter from those callback pixels and requires an increment of one per emulator frame during the final 500 transitions. Both displayed counter regions must agree. The negative control halts the cartridge's master SH-2 at its entry point, retains a valid cartridge checksum and produces a static black display. It demonstrates that the visible test pattern depends on execution of the target SH-2 program.

## Observed result and limits

The tested PicoDrive binary reports `2.05-1890c29`. All three 600-frame runs produced visible 320×224 output, 600 non-null video callbacks and counter deltas of one over the final 500 transitions. The interpreter runs produced 595 distinct frame hashes and counter 592 at callback 600. The recompiler run produced 596 distinct hashes and counter 593 at callback 600; its startup latency differs by one frame. Both regions agreed throughout. The halted-SH-2 control produced one static black frame hash across 600 callbacks. Capture and emulator receipts are under ignored `captures/diagnostic-*` directories.

The diagnostic updates once per emulated vertical blank after startup: 60 Hz in the selected NTSC configuration and 50 Hz in PAL. This is an extremely small display test, not measured game FPS or proof of the full renderer, split-screen cameras, input latency, audio or asset streaming. Host `retro_run` timings are recorded separately and cannot establish target execution time.

Physical hardware has not run this candidate. The emulator uses its built-in BIOS replacement, so it does not independently prove the physical BIOS/security path. The owned startup input, cartridge header, checksum and post-startup service are present for the intended hardware path; cold/warm boot, actual display, frame pacing and console/controller behavior remain hardware tests. No firmware change or device write is performed by these tools.
