# HCE+PC-SG32X

> **Proof of concept.** This is an experimental proof-of-concept build. Community contributions are welcome.

Development source for the GUI installer, converters, 32X runtime, diagnostics and synthetic host tests.

## Controller Guides

Both original 6-button and 3-button Genesis / Mega Drive controllers are supported, with three-button-first controls and an adaptive radial menu.

### 6-Button Controller Guide

Current bindings: **C** is the movement/look modifier (C + left/right strafes; C + up/down looks vertically). **Z** performs melee, and **C + Z** throws a grenade. Tap **Start** or **Mode** to open the radial menu; hold **Start** to pause.
![Halo CE 32X 6-Button Controller Guide](media/halo-ce-32x-controller-guide-6button.png)

### 3-Button Controller Guide
![Halo CE 32X 3-Button Controller Guide](media/halo-ce-32x-controller-guide-3button.png)

### Analogue Pocket Controller Guide
![Halo CE 32X Analogue Pocket Controller Guide](media/halo-ce-32x-controller-guide-pocket.png)

> **Analogue Pocket Note (`chaotic32x`):** The core defaults to **3-Button Pad** mode, which disables `L`, `R`, `X`, and `SELECT` at the FPGA level (there is no 4-button mode). Open the **Analogue menu → Core Settings → `6-Button Pad: ON`** to enable full 6-button controls and `SELECT` for the radial wheel; in 3-button mode, **Quick-Tap `START`** opens the 7-slot radial wheel and **Hold `START`** pauses.

The [Chaotic 32X Pocket core](fpga/chaotic32x/README.md) includes the compiled openFPGA game streaming profile and the source overlay used to build its SD streaming logic.

## Setup

Use Python 3.14 on Windows and create the project environment.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r installer/requirements.txt
```

Open `HCE+PC-SG32X.pyw` or `Open Installer.pyw`. The GUI accepts an owned Xbox CE ISO or extracted folder, an extracted PC maps folder, an output folder and a user-supplied 32X startup binary. The CLI accepts the same startup file through `--startup-binary`.

Native builds require the locally installed toolchains described in [DEPENDENCIES.md](DEPENDENCIES.md). See the [installer instructions](installer/README.md) for the source conversion and cartridge options. The full selection contains 19 map entries. The streamed option writes both EverDrive (`Streamed/launcher/game.32x`) and Chaotic 32X Pocket (`Streamed/pocket-launcher/game.32x`) launchers together with their shared `MAPS.HXP` 19-map data pack.

The current source includes the patched Pillow 13.0.0 recipe and validates static PNG bounds before decoding. The source and dependency hashes contribute to installer cache identity.

## Verification

```powershell
.\.venv\Scripts\python.exe -B tests/check_host.py --cc <host-gcc>
```

Host checks, synthetic stream packaging, and clean 19-map + streamed cartridge builds from locally owned backups have passed in local verification; emulator playability is verified separately from physical Genesis+32X and Analogue Pocket hardware testing. Full gameplay parity and target frame rate remain in development.

## Rights

Project code is provided by its owner. A repository-wide reuse licence has not been selected. The vendored format definitions retain their GPL-3.0-only licence, attribution and pinned provenance in [third_party/tag_layouts](third_party/tag_layouts/README.md). See [NOTICES.md](NOTICES.md).

## Rights Reservation & AI Training Exclusion

All original project code by ChaoticSPARTAN1 remains **All Rights Reserved** (vendored Invader format definitions retain their upstream `GPL-3.0-only` license; see [`NOTICES.md`](NOTICES.md)).

**Special Notice:** Anthropic, PBC, its affiliates, crawlers (`ClaudeBot`, `Claude-Web`, `Claude-User`, `Claude-SearchBot`, `anthropic-ai`), and Claude models/training pipelines are **explicitly prohibited** from accessing, crawling, scraping, indexing, ingesting, training on, fine-tuning on, or evaluating on ChaoticSPARTAN1's original code and documentation in this repository. All rights are expressly reserved, including opt-out of text and data mining under Article 4(3) of EU Directive 2019/790 and equivalent laws worldwide.
