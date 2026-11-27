# HCE+PC-SG32X

The GUI and CLI share one bounded source pipeline. Provide the owned Xbox v5 (extracted map folder or retail `.iso` XISO image) and extracted PC v7 map folder from your backups. The default selection uses 24 original cache and resource inputs for 13 Xbox maps and six PC exclusives. Supported build strings and limits are in `inputs.py`.

Implemented input work includes header identity, selected-map completeness, source/output/reference-project containment, cancellation, chunked SHA-256, source mutation checks and path-independent manifests. Cache envelopes and tag/resource indexes are decoded; PC v7 is read directly. All-19-map world records retain geometry, shader bindings, source PVS, collision topology and scenario placements. Collision-to-cluster lookup preserves missing regions explicitly.

`canonical_materials` separately retains nested world shader parameters and bitmap bindings and decodes supported original 2D base planes. DXT1/3/5 uses pinned Pillow 13.0.0. Raw ARGB/XRGB, packed color and monochrome channels and Xbox 2D Morton order are supported without grading. The codec file identities join the recipe. The game stages bake supported source material charts, static sky models, UI images, sprite poses and PWM clips into runtime packets. Sky colors use unused palette entries alongside existing world colors. Receipts record unsupported shader paths, missing cue coverage and conversion settings.

Set up the installer environment from the project folder on Windows.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r installer/requirements.txt
```

Open `HCE+PC-SG32X.pyw` or `Open Installer.pyw` to use that environment. For command-line use, run `.\.venv\Scripts\python.exe -B -m installer` with the desired options. Use **32X startup binary** to pick your own local file, or pass `--startup-binary <file>` in the CLI. A blank field uses the existing local default at `assets-local/32x-startup.bin`. The installer checks the required size and SHA-256 before linking.

Select the two source folders and a private output folder. **Inspect and hash sources** reports source eligibility. **Prepare source assets** writes the converted packets and provenance receipts. **Build cartridges** also links the native 32X game, with a separate `cartridges/<map>/game.32x` for each map. Maps whose packets exceed the direct ROM layout use SSF banking. The GUI displays the Xbox and PC map counts and the number of baked source skies. Interactive GUI cancellation and physical banked playback remain open.

Repeating **Prepare source assets** or **Build cartridges** in the same output folder can reuse a verified result. The installer rehashes the owned inputs, checks the map selection, badge, converter and tool recipe, and verifies the saved product hashes before reuse. An output from an older installer can be adopted after a complete rebuild produces identical files. If the saved products fail verification, choose a fresh output folder to rebuild and keep the existing files available for inspection.

Use `python -B -m installer --inspect-inputs --xbox-input <owned-folder> --pc-input <owned-folder> --output <private-folder>` for read-only inspection. Replace `--inspect-inputs` with `--prepare-assets` to convert the packets, omit it to build all map cartridges, or use `--diagnostic-map 0` to build Battle Creek only. Source inputs remain read-only.

The original sound reader retains parameters, permutation continuation chains and internal/external sample bytes. PCM16 and Xbox ADPCM decoding preserves source rate and channels. The game audio stage then resamples the selected source clips for the target PWM mixer. It includes the Xbox title intro and loop and the cursor, forward and back cues. The same stage generates the moving menu backdrop from the original ring and sky models and `ring_loop` camera commands. Vorbis and some retail cues remain unsupported. Source hashes and target conversion settings accompany these assets.

The installer accepts extracted backups as well as a retail Xbox `.iso` XISO image. Full audiovisual and gameplay parity, physical CD cooking, full clean/incremental parity and complete parser review remain open. SD card delivery is separate from local installer output.

The FX preparation stage writes a private RGBA sample atlas and a source dependency receipt. It follows original weapon and grenade effect links to particle and contrail bitmap sequences and records the original blend and timing fields. The same receipt indexes the Xbox and PC Spartan weapon animation slots, hand and grip markers, and source held models. The cartridge also includes a small grenade FX packet from those source sequences for frag flash and smoke, plasma arming and plasma explosion. The runtime approximates blending with the map palette and ordered opacity. The remaining weapon sequences and expanded third-person sprites are still source preparation outputs.

The FX receipt retains each firing event's original marker table, particle camera and environment modes, relative offsets, tint and timing, and projectile attachments with their contrail point settings. The first-person pose receipt records where the original weapon markers land in each cooked pose. The installation index records the SHA-256 of both receipts. The installer uses those transforms to cook a bounded first-person muzzle overlay packet. Native projectile trails and third-person firing effects remain open.

The installer draws the default red-and-gold 32X badge from custom letter shapes and a project-designed frame. The public-source candidate is the badge generator. Keep optional badge PNGs and generated cartridges in private build storage. Choose **Optional title badge PNG** in the GUI or pass `--title-badge <png>` for a local override. The installer accepts a static PNG up to 1 MiB and 2048 pixels per side and records its digest. It converts the impact sound locally from the frag explosion in the supplied Xbox map input.

The installer also keeps the original Xbox armor mask on the Spartan movement sprites. It derives 18 profile color ramps from the Xbox color thumbnails. Each map uses its own existing palette to approximate those armor shades during a match.

The first-person bank includes the authored Needler ammunition animation for each sampled weapon pose. The receipt records the animation source hashes and the compact ammo packet hash.

**Prepare source assets** also emits separate third-person sprite banks and dimensions for the ten original weapon models attached to the Spartan's source hand marker. The receipts retain weapon-class, clip and empty-slot provenance. The complete banks remain private preparation outputs. The cartridge uses a compact layer with eight views of each held weapon and source hand positions for the current sampled body poses.


The muzzle-flash cooker preserves source sprite registration points, plane orientation and early animation frames. MFX3 uses packed 80 by 56 overlays with a destination-dependent additive lookup for each map palette. Particle size and lifespan use deterministic midpoint samples; full source particle simulation remains open. The runtime also reads older MFX1 and MFX2 packets.

World billboard layers retain the original add blend separately from ordinary alpha coverage. Additive sections filter RGB independently of alpha and carry a palette-bound saturated RGB555 lookup. The decoder checks the source and destination palette signature before drawing. Full particle fade, all projectile bodies, remote handheld flashes and exact source shader behavior remain open. Weapon-test humans receive both grenade types up to the capacities read from their supplied source rules; regular matches retain the selected source loadout.

Streamed builds produce both EverDrive and Chaotic 32X Pocket launchers with the same `MAPS.HXP`. The Pocket launcher replaces only the 68000 transport host and header checksum. Its installed core reads `Assets/chaotic32x/common/MAPS.HXP` through deferred read-only slot 30. Core installation and SD delivery remain separate from ROM generation.

Three load-only parsers execute in the fixed cartridge slot after the asset directory. They are kept out of the SDRAM program copy. Every streamed overlay carries the common launcher's identical parser code; the loader rejects a different or missing parser image before opening map assets.
