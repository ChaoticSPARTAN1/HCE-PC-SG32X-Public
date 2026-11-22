# HCE+PC-SG32X

> **Proof of concept.** This is an experimental proof-of-concept build. Community contributions are welcome.

Development source for the GUI installer, converters, 32X runtime, diagnostics and synthetic host tests.

The [Chaotic 32X Pocket core](fpga/chaotic32x/README.md) includes the compiled openFPGA game streaming profile and the source overlay used to build its SD streaming logic.

## Setup

Use Python 3.14 on Windows and create the project environment.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r installer/requirements.txt
```

Open `HCE+PC-SG32X.pyw` or `Open Installer.pyw`. The GUI accepts extracted Xbox and PC backup folders, an output folder and a user-supplied 32X startup binary. The CLI accepts the same startup file through `--startup-binary`.

Native builds require the locally installed toolchains described in [DEPENDENCIES.md](DEPENDENCIES.md). See the [installer instructions](installer/README.md) for the source conversion and cartridge options. The full selection contains 19 map entries. The streamed option writes a launcher and its separate data pack.

The current source includes the patched Pillow 13.0.0 recipe and validates static PNG bounds before decoding. The source and dependency hashes contribute to installer cache identity.

## Verification

```powershell
.\.venv\Scripts\python.exe -B tests/check_host.py --cc <host-gcc>
```

Host checks and synthetic stream packaging have passed locally. A new clean installation generating all 19 cartridges and the streamed output has not been verified after the latest installer changes. Full gameplay parity and target frame rate remain in development.

## Rights

Project code is provided by its owner. A repository-wide reuse licence has not been selected. The vendored format definitions retain their GPL-3.0-only licence, attribution and pinned provenance in [third_party/tag_layouts](third_party/tag_layouts/README.md). See [NOTICES.md](NOTICES.md).
