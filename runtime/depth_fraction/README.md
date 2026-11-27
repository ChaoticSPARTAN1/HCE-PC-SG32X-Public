# Exact bounded depth fraction

Auxiliary pure C implementation of the existing Q30 fraction followed by rounded 16-bit depth quantization. It is not wired into any renderer or build. The current playable frame-rate goal is 15–30 FPS; this isolated experiment makes no speed or frame-rate claim.

`depth_fraction_exact(n,d,&depth,iterations)` accepts unsigned numerator/denominator up to `(INT32_MAX)^2`, with positive denominator. Invalid arguments leave both output objects untouched. `depth` is required; `iterations` is optional and must refer to a distinct object if present. Valid `n>=d` returns 65534 and zero iterations; zero numerator returns 0 and zero iterations.

## Exactness argument

For `0<n<d`, binary long division maintains a remainder below `d`. After b generated bits, the eventual Q30 integer lies in the inclusive range `[prefix<<(30-b), (prefix<<(30-b)) + 2^(30-b)-1]`. The implementation accumulates the shifted prefix directly in `lower`, using a descending one-bit mask, avoiding variable-shift runtime helpers on SH2. The mask after generating bit b equals `2^(30-b)`.

Starting at b=16, the quantizer rounds both range endpoints using the original formula `(q*65534+2^29)>>30`. This function is monotone, so matching rounded endpoints prove that every possible remaining-bit result is identical. A zero remainder proves the exact Q30 integer is `lower`. Otherwise the algorithm continues; at b=30 the interval is a singleton, guaranteeing termination. No quotient or rounding approximation is introduced.

The largest doubled remainder is below `2*(INT32_MAX)^2 < 2^63`; lower/upper never exceed `2^30-1`; multiplication and rounding remain below `2^46`. Every shift is a fixed one-bit unsigned shift or constant. Saturation is applied only after validating both inputs.

## Validation

`verify.py --library <host-DLL> --output <new-receipt>` calls the compiled C implementation and compares it with Python arbitrary-precision arithmetic. It covers exhaustive small denominators, every 65,534 depth-rounding transition across five denominator scales, neighboring numerators, powers/limits, seeded domain and full 64-bit inputs, optional telemetry and invalid-output atomicity. Host builds use GCC undefined-behavior trap instrumentation plus signed overflow traps. Receipts record per-group iteration distributions; the adversarial-heavy combined distribution is not a source-scene workload estimate.

Native SH2 compilation is separate from execution. The inspected `-m2 -mb -O2` object uses 312 text bytes and 24 bytes static stack, with no undefined symbols or calls; rounded-bound multiplication emits native `dmulu.l`. This proves compilation and code shape only. Extra endpoint checks have a cost, so reducing division iterations does not establish a speedup. No emulator, physical device, SD card, original source-scene renderer or candidate 010 was changed for this experiment.
