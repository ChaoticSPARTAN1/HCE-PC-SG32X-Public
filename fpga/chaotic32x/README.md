# Chaotic 32X Pocket core

This openFPGA core adds read-only SD streaming into the cartridge SDRAM window. The bundled **Chaotic 32X** game streaming profile uses core ID `Chaotic.32X` and platform ID `chaotic32x`.

## Compiled package

The [Pocket SD layout](sdcard/) contains the exact locally verified bitstream and its core metadata, graphics, and notices. From this directory, verify the package with `sha256sum -c SHA256SUMS.txt`. The bitstream SHA-256 is `764832473d94e0620758c3fffc56a181a43698c95c7607123e1cf78a46224c01`.

The game streaming profile binds optional read-only deferred APF slot 30 to `Assets/chaotic32x/common/MAPS.HXP`. Place a compatible Pocket-native launcher and the map pack generated from your backups under `Assets/chaotic32x/common/`, with `MAPS.HXP` directly in that directory. Supply your own `32X_G_BIOS.BIN`, `32X_M_BIOS.BIN`, and `32X_S_BIOS.BIN` in the same directory. The bundle contains only the core and platform files. Refer to the [license](sdcard/Cores/Chaotic.32X/LICENSE.txt) and [third-party notices](sdcard/Cores/Chaotic.32X/NOTICE.txt) for the terms that apply to the individual components.

## Source and build

The source overlay pins [analogue-pocket-32x](https://github.com/armyofgnomes/analogue-pocket-32x) at `bf1ca098209696c79fecf7339e2c239e45f1619f` and [S32X_MiSTer](https://github.com/MiSTer-devel/S32X_MiSTer) at `b438679e897eecca6926fff22083d6f86a8265a3`. Use a fresh clone for synthesis. The upstream preparation script refreshes the submodule from its pinned revision and reapplies its patch series.

```sh
git clone -c core.autocrlf=false https://github.com/armyofgnomes/analogue-pocket-32x.git pocket-32x-build
git -C pocket-32x-build checkout --detach bf1ca098209696c79fecf7339e2c239e45f1619f
git -C pocket-32x-build -c core.autocrlf=false submodule update --init
python -B fpga/chaotic32x/prepare.py pocket-32x-build
cd pocket-32x-build
bash tools/prepare_upstream.sh
python -B sim/pocket_stream/run.py
```

The Icarus test uses the patched SDRAM controller and a simulated APF host. Icarus can come from PATH or `ICARUS_DIR`. Set `ICARUS_DLLS` to the compiler runtime DLL directory on Windows if needed. The probe checks 512-byte and banked reads, traffic arbitration, rejection of invalid ranges, timeout, and recovery.

Use Quartus Prime Lite 21.1.1 Build 850 with Cyclone V device support for the historical fit. Set `QUARTUS_BIN` to its executable directory and run `bash tools/build.sh` in the prepared clone. The source overlay sets fitter seed 3 and the upstream script emits `output/bitstream.rbf_r` and `build/sdcard/`. Use a short workspace path on Windows and a shell with Git, `flock`, and Python 3. The build emits a fresh APF build ID, so use the package checksum to verify the archived artifact and the fit and timing reports to verify a newly generated one.

The bundled artifact matches the retained seed-3 Quartus output. The historical fit used 18,279 of 18,480 ALMs on Cyclone V 5CEBA4F23C8. Its recorded build-source fingerprint is `4cee113d67b04a724440fc8a3f4f06b8ee5d1d7d`. A fresh transport simulation passed after applying the overlay to the pinned sources. Game map switching requires its own hardware run using the paired launcher and map pack.
