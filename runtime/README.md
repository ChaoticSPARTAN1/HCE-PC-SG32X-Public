# Runtime and platform seam



The public library now has 335 callable contracts: six pure registry/configuration helpers, 32 bounded frontend state functions, six caller-owned measurement-state functions and 291 explicit unsupported operations. It is not yet a runnable game. Host checks build the registry, unsupported-contract and frontend suites with strict C11 diagnostics; the frontend also compiles for big-endian SH2.



The caller-owned frontend state implements local lobby/menu transitions, all seven human/bot rosters, independent controller ownership, readiness/map/settings validation, per-port capability/manual override, adaptive radial snapshots and release-gated Start gestures. It accepts observed input from a future hardware service. It does not poll controllers, draw CE screens, execute actions, start a match, save profiles or supply unverified source defaults. Active gesture contents freeze until release; menu transitions/disconnects clear gestures. The header documents preview masks versus emitted dispatcher requests.



Source-independent framebuffer/native C/raster diagnostics live in separate sibling folders and preserve frozen candidates. The auxiliary raster kernel has host reference and emulator benchmark evidence. Camera transform/clipping work is separate under `view/`. No diagnostic promotes game renderer/platform operations automatically. No synthetic visual replaces accepted source-derived artwork.



`PortContext` and domain state are fixed-capacity caller-owned storage. Runtime code allocates no heap memory. Request layouts are provisional internal contracts, not a frozen asset/save/wire ABI. Source bindings must remain explicit; source compiled-cache values require verified units and target cooking before gameplay use.



`PortHumanView[2]` separates controller, camera, aim, first-person and HUD ownership. One human needs one full view; two need independent horizontal views from one simulation. Bots do not allocate views. Zero-human fixtures are separate and do not imply a spectator renderer exists.



Actual platform cache/bus publication, shared-CPU scheduling, RAM-resident controller/bank services, ROM-reader parking, streaming and PWM remain unfinished. Volatile fields do not establish coherence. Source-backed visible world/sprite/texture/collision/audio working sets must fit measured target memory and timing; no declared reservation is acceptance evidence. Full conditions must report capacity failures rather than silently drop content.



The initial `budgets.h` 256 KiB ledger is provisional. Diagnostic linker/static/stack results are scoped to their own builds; framebuffers are separate hardware banks. Full one/two-view game frame times toward 15Ã¢â‚¬â€œ30 FPS remain unmeasured. Cartridge/PWM audio is baseline; physical CD enhancement is deferred. No publication/device-writing logic belongs in the runtime.


The measurement state keeps independent 128-sample windows for one/two views and requires an explicit profile key for quality, camera route and timing scope. The caller supplies measured complete-frame microseconds; no clock or game/hardware pass is invented. Reports expose nearest-rank percentiles, maximum, exact rational mean/FPS, missed exact 15/30-FPS deadlines and window eviction counts. Profile changes require explicit reset. This helper is not wired into a playable game.
