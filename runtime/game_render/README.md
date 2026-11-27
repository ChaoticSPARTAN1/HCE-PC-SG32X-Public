# Renderer performance work

The recommended software path applies `cache`, `gradient`, `projection-cache`, `small-spans`, `row-hooks`, and `exact-fractions` through `integrate.py`. Pass a verified Build 016 `baseline` directory and a private candidate source directory. Compile the resulting `scene.c`, `view.c`, and `raster.c` in place of their baseline counterparts. The public rendering API and WLD5, TXP5 and BVH1 packets use the same contracts. Pass a null `WorldClock` for gameplay renders to omit per-face timing. Keep the render hooks active for timer and input service.

The 512-slot transform cache uses 8,192 bytes regardless of map vertex count. Each view clears its tags before the next render. The projection cache reuses screen position and depth for identical camera-space vertices within one view, then computes each triangle's reciprocal weight and attributes separately. Shared gradient divisors and exact fractional arithmetic preserve the previous rounding rules. Tiny triangles with no covered pixel centers bypass gradient setup. The raster hooks retain setup and row checkpoints. These paths currently run on one SH-2 with private static scratch.

| Battle Creek fixture | Build 016 renderer control | Recommended software | Experimental PVS plus DIVU |
| --- | ---: | ---: | ---: |
| 80-wide textured courtyard | 1,843 ms | 1,207 ms | 1,081 ms |
| 80-wide textured split | 1,752 ms | 1,143 ms | 1,029 ms |
| 160-wide textured courtyard | 2,389 ms | 1,764 ms | 1,545 ms |
| 160-wide textured split | 2,231 ms | 1,633 ms | 1,439 ms |

Times cover complete world renders at fixed source cameras in PicoDrive using target WDT ticks. Capture compares displayed world hashes and target color/depth checksums. The combined PVS and DIVU experiment matched 144 repeated native fixtures across NTSC, PAL and the recompiler. Its fixed-camera stack high-water was 8,204 bytes and its largest timer poll gap was three ticks. Physical timing and the 15-30 FPS moving gameplay goal remain open.

Host checks compared complete color/depth buffers and raster counters in 456 source-camera fixtures across all 19 imported map packet sets. Those cover both starts, 80/160-wide rendering, one/two-view heights and all three texture modes. The Battle Creek comparison adds 128 moving and pitched views, and repeats with a one-slot transform cache to force collisions. All comparisons use undefined-behavior and signed-overflow traps.

## Optional stationary world cache

`frame_cache.c` restores only the static world color and depth. Supply caller-owned disjoint storage and initialize once per view layout. At 80-wide resolution, `80 * 56` elements of each array support one full view or two half-height views in 13,440 bytes. Before drawing actors, weapon or HUD, try restoring the view with the exact camera, width, height, quality profile, map revision and asset revision. On a miss, render and store the static world before drawing anything over it. Change revision values when switching maps, bank bindings, textures or world material state. Invalidate before recycling revisions. The capacity check leaves 160-wide rendering on the ordinary path with this storage size.

Native repeated fixtures restored one view in 2.13 ms and both split views in 2.49 ms. Diagnostic cadence, including display and telemetry, was about 33 ms with cache hits. The cold textured courtyard still took about 1.21 seconds. Cache hits preserve identical color and depth and measure stationary world reuse.

## Optional source visibility and quality experiments

`installer.game_render_visibility.bake_source_visibility` converts the original source PVS and source leaf-to-cluster mapping to a PVS1 packet. It includes every surface in any applicable owner cluster and always includes unlisted faces. The exact source-plane sign is conservative at quantization boundaries. An ambiguous, unowned or unsupported camera region retains the original candidates. A `source-visibility` build can call `world_render_with_source_visibility` with a validated, map-bound packet. Original face submission and depth order are preserved.

The installer produced all 19 PVS1 packets. Battle Creek visual proof covers fixed native and moving host views. PVS rejected another 104 of the courtyard's 2,030 BVH candidates, improving the unprofiled textured render about 3%. Broader visual qualification remains pending for the other maps. A portal bounds survey on Battle Creek suggested ten additional courtyard face rejections after PVS, so a simple frustum portal flood is a small improvement there. More substantial work needs portal-window clipping, hierarchical occlusion and cheaper rasterization with source appearance checks.

`device-divide` reuses the existing `runtime/divide` code, pinned by the integrator, without modifying it. It requires initialization on an IRQ-masked exclusive SH-2 owner. The helper preserves the existing 39-cycle wait and exact software fallback. `affine-profile` is a separately selectable diagnostic build configuration. It improves speed while changing the texture image. The 80-wide courtyard differed at 16,720 of 42,240 sampled display pixels. The recommended software path retains perspective sampling.

## Build 019 renderer

`unclipped-projection` projects the original triangle directly when all three vertices are inside the frustum and fit one depth band. The existing clipping path receives the same outcodes and handles every other triangle. `deferred-banks` uses fixed-slot chart metadata for clipping and acquires the SSF window only after a perspective span passes the depth test. The progress hook must avoid changing that window while the triangle owns it.

The all-map host checks compare complete color and depth buffers. The native fixed-camera run compares the target hashes and captured world across NTSC, PAL and the recompiler. Independent source PVS checks reproduced visible differences on Sidewinder and Death Island with otherwise identical renderer code. Keep source PVS rejection experimental until source ownership, eye classification and depth-order cases are resolved.

## Build 027 renderer

`cached-outcodes` stores the existing six frustum bits in the transformed vertex cache tag and rejects triangles with a common outside plane before reading material and attribute data. `device-divide` accelerates the existing quotients on the master SH-2, initialized at startup with IRQ mask 15. The software quotient path remains available. NTSC 80-wide textured courtyard timing was 910 ms with both changes, 1,000 ms with cached outcodes alone and 1,011 ms in the prior control. Fixed color and depth remained identical. Game-frame cadence and physical timing are separate measurements.

## Build 028 renderer

`edge-walk` solves the existing integer edge inequalities once and advances their quotient and remainder one row at a time for larger triangles. It preserves the biased top-left sample rule. `gradient-device` computes the normalized reciprocal with the checked divider, using the exact constant when its result is just outside signed hardware range. Fixed-camera raster timing improved most at 160-wide resolution. The gameplay timer still polls at the same call sites and services each timer tick once.

Runtime match seeds normally depend on timer state. Use a fixed seed in private comparison ROMs to align spawn cameras and verify matching frame hashes before comparing timing. During movement, input scripts can still reach different positions at the times frames are rendered.

## Build 043 gameplay renderer

The cartridge installer selects `gameplay-render`. It walks the visible-face bitmap in source order, skipping eight indices when a byte is empty. It retains polling on selected faces and at the existing 32-index boundary for rejected runs. The gameplay path discards unused timing and raster counters and omits the final depth-coverage count. Diagnostic variants retain those counters. The same cartridge format and banked texture path apply.

## Build 044 cached depth rejection

The gameplay path can run the existing conservative depth proof before texture lookup when all three screen positions are cached, the triangle is inside the frustum, and projection would keep it in one depth band. All other triangles use the ordinary projection path. A rejected triangle cannot replace any stored depth sample, so original draw order and color remain intact.

## Build 045 source-order groups

WLD7 adds validated world bounds over eight consecutive source faces. The gameplay renderer projects the bounds only when the whole group lies inside the frustum and one depth band. The nearest possible depth includes projection and gradient rounding margins. A fully covered group skips vertex transformation and raster setup. Clipped groups and groups with exposed pixels use the existing path. WLD6 remains supported when the optional group data cannot fit.

## Build 051 clipping and projection reuse

After the first precise clipping pass has removed adjacent duplicates, an all-inside plane advances the cyclic start index without rewriting the polygon. Crossing planes use the exact distances already computed for their input vertices. The classified inside-triangle projection path also reuses its outcode proof. The regular projection check remains available for independently supplied vertices.

Matched 160-wide PicoDrive camera sweeps showed about two percent lower median frame intervals in the tested views, with 32 pixel-identical captures. Full-depth and color host comparisons passed in both direct and banked paths. Default low-detail gameplay medians were unchanged.

The projection code now keeps each clipped depth band's vertices until it knows that all bands fit. It then writes the triangle fans directly to the caller. Output and count still follow the existing error rules. This saves 2,636 peak stack bytes on the synthetic native frame sweep, with identical output and effectively unchanged timings.

## Optional BVH depth tiles

`depth-tiles` is an opt-in renderer generator feature that requires `near-first`. It caches conservative depth bounds for 8×8 tiles in the ordered BVH traversal. A query can reuse a previous bound for a fully covered tile when the new depth threshold is at least as large. Edges still use the scalar scan, and the threshold retains the existing depth-tie margin. Each new view resets the bounds. Padded or overlapping buffers keep the scalar path.

The tile cache adds 560 bytes to the `world_render` stack frame in the tested SH-2 profile. The scene and BVH object sections grew by 568 bytes combined. On three original 128-triangle scenes, the complete render and framebuffer expansion matched color, depth, occupied owner and display hashes across 144 paired PicoDrive runs. The biggest gain was 7.8% on the layered 160-wide single view and 6.1% on its split view. Open scenes regressed by about 0.3–0.6% and the partially obscured scene ranged from 0.4% faster to 0.9% slower in NTSC. The installer keeps its scalar default. Physical frame timing and complete executable size remain open.

## Optional perspective block division

`full-span-divisor` requires `near-first`. It computes the UV increments of a full 16-pixel block with a constant divisor of 15. Partial blocks retain the existing division. Both paths preserve the endpoints, signed rounding and depth tests. The banked SH-2 raster object grew by 124 code bytes and four stack bytes. The option remains opt-in pending a complete executable size check.

The native synthetic sweep matched 144 pairs in PicoDrive. At 160 wide the strongest one-view frame improved by 2.4%, and the corresponding two-view frame improved by 1.7%. The scene with only varying weights changed by less than 0.3% in either direction. The comparison includes world rendering and framebuffer expansion.

## Optional projection code size

`compact-view-code` requires `unclipped-projection`. It compiles view setup, depth-band plane clipping and polygon projection for size on the SH-2. The linked synthetic benchmark shrank by 736 bytes. In PicoDrive, 288 frame comparisons matched all output hashes and per-case timing changes stayed within 0.23% across NTSC, PAL and the NTSC recompiler. The installer continues to use its existing generator settings. Complete cartridge size still depends on the linked build and its asset layout.

## Checking a native link

Run `python -B tools/check_native_layout.py "path/to/linked-build"` from the project root. The read-only check uses `target.bin`, `host.bin`, `target.map` and `candidate-receipt.json`. It reports separate headroom for the 68000 bootstrap, the padded SH-2 program and static SDRAM. `--json` emits the same result for tooling. Exit status `0` means the regions fit, `1` means a region is over budget and `2` means an input is missing or inconsistent. The reported SDRAM headroom describes static allocations. Runtime stack high-water is measured separately.
