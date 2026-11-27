# Fixed-point view auxiliary

Original freestanding camera math feeding `runtime/raster`; the game renderer
backend is still unsupported. No scene geometry, camera defaults or art is
bundled here. Callers provide source-bound camera parameters explicitly.

Positions and four generic interpolated attributes use signed Q16.16. Camera
basis rows are right, up, forward in Q2.30. `view_prepare` checks unit length,
orthogonality, the transform accumulation bound and the viewport. Prepared
records must remain immutable. Transform subtraction and accumulation use
64-bit intermediates; a result outside Q16.16 fails without committing output.

The explicit near/far planes and horizontal/vertical tangent extents form six
clip planes. Bounds are near >= 1/256 unit, far <= 32767.99998 units and tangent
extents 1/16 through 16. There is no hidden world crop or scene triangle budget.
Trivial accept/reject precedes convex polygon clipping. Intersections keep eight
extra fractional bits through all six planes, canonicalize edge direction and
round only at output. Attributes follow the same edge fraction. Final coordinates
are clamped inward to the exact integer frustum boundary.

Projection emits screen 16.4, smaller-is-nearer 16-bit depth (65535 reserved for
clear), and positive reciprocal depth for the raster contract. The depth mapping
is `far*(z-near)/(z*(far-near))`, quantized to 0..65534. It therefore interpolates
linearly in screen space. Large depth ratios are split into complete contiguous
depth bands, rather than discarding distant geometry. Shared boundaries are
canonical. The 12-vertex and 30-triangle capacities are conservative per-input
mathematical storage bounds, not per-frame polygon limits. Insufficient output
capacity fails atomically. All output statuses must be checked.

No trig, camera-axis convention, backface policy, visibility traversal, source
material evaluation or texture wrapping policy is implied. Four attributes are
retained separately from the raster's first UV pair. A caller must convert source
UV units and bind a supported texture before requesting textured rasterization.

Run `python -B diagnostic-world/check_host.py --cc <host-C-compiler> --sanitize`.
Checks include rigid transforms, output atomicity, overflow, 2,500 projection
references, 1,600 double-precision six-plane clipping references, reversed edges
with extreme attributes, framebuffer canaries and complete extreme-depth bands.
The raster now retains wide gradient setup and preflights actual covered spans,
so the two formerly rejected thin projected cases render without weakening input
bounds. A separate 64-sample diagonal regression proves correct coverage and
clamped texels when unused bounding-box gradients exceed 32 bits. The source-world
diagnostic fails closed on any remaining range failure; every selected fixture
triangle is visited.

Native SH2 stack usage is measured with `-fstack-usage` and a runtime canary.
The diagnostic reserves 16 KiB because the atomic projected-triangle staging
and precise clip scratch nest on the stack. The auxiliary is master-private;
future dual-CPU use needs an explicit shared-memory publication protocol.
