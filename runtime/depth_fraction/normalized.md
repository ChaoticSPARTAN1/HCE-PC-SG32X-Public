# Exact normalized depth planning

`normalized.c/.h` are auxiliary pure functions. They do not access DIVU, execute division, or modify any renderer. `depth_normalized_plan(n,d,out)` returns a nonnegative 64-bit dividend, positive signed 32-bit divisor, and uncertainty of zero or two Q30 units. The caller must compute the exact integer quotient before passing it and the matching uncertainty to `depth_normalized_resolve`. A successful resolution is exact; AMBIGUOUS leaves the output untouched and requires the existing exact fraction fallback. Invalid calls likewise preserve outputs.

## Bound proof

Let S=2^30. For valid zero or saturation input, the plan directly encodes quotient 0 or S with divisor 1 and zero uncertainty. For 0<n<d, define k=max(bit_length(d)-30,0), N=floor(n/2^k), D=floor(d/2^k). If k=0 the planned quotient floor(NS/D) is exactly the legacy Q30 fraction.

For k>0, 2^29 <= D < 2^30 and 0 <= N <= D. Write n/2^k=N+a and d/2^k=D+b with 0<=a,b<1. Then

`N/D - (N+a)/(D+b) = (N*b-D*a)/(D*(D+b))`.

The positive side is strictly below 1/D because N<=D and b<1; the negative side has magnitude strictly below 1/D because a<1. Therefore the two scaled real quotients differ by less than S/D <=2. Their integer floors differ by at most 2. This proves that the legacy Q30 integer belongs to `[q-2,q+2]` clipped to `[0,S-1]`, where q=floor(NS/D). The planned q itself can equal S when N=D, so resolution validates q in `[0,S]` before clipping.

The original rounding map `(fraction*65534+2^29)>>30` is monotone. Equal rounded endpoints prove the true rounded depth equals that value. Different endpoints establish uncertainty only; the resolver returns AMBIGUOUS, never an approximation.

The input cap `(INT32_MAX)^2` limits k to 32. Both normalized words fit 30 bits, the dividend is below 2^60, the divisor is positive and below 2^30, and the quotient is at most 2^30. These are arithmetic facts, not hardware DIVU execution proof. Normalization uses word bit-length comparisons and constant split-word shifts to avoid external variable-shift helpers.

## Evidence

The host verification passed 2,671,050 generated cases plus 12 directed invalid calls with GCC undefined-behavior and signed-overflow traps enabled. Every 65,534 rounding transition is tested across five denominator scales with neighboring numerators; exhaustive small denominators, shift/truncation boundaries, wide random inputs and invalid uint64 ranges are also covered. The maximum observed Q30 error was 2. All resolved outputs match the Python BigInt oracle; all ambiguous cases retain the sentinel and the unchanged exact fallback matches that oracle.

The two random valid-domain groups needed 48 fallbacks among 400,000 samples. This distribution is synthetic and does not predict source-scene performance. Adversarial boundary samples intentionally cause many fallbacks.

Native `-m2 -mb -O2` compilation produced 616 text bytes with zero undefined symbols. Stack reports: plan 28 bytes, resolver 0, local bit-length/shift helpers 0. The planner calls only those two local helpers; the resolver has no calls. There are no division operations or compiler runtime helpers. Actual hardware division, renderer integration, target timing and the 15–30 FPS goal remain unmeasured here.
