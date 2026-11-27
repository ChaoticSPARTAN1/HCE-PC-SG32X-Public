# Exact scanline halfspace bounds

The caller supplies three biased edge values at the first bounding-box sample,
their per-pixel X steps and per-row Y steps. The solver intersects the integer
halfspaces with the complete width, preserving top-left bias supplied by the
raster. It rejects invalid dimensions, INT32_MIN X steps and row-value overflow
before committing prepared output. Rows and the final advance must fit int32.

For positive X step, the left bound is minus floor(e/d); for negative X step,
the exclusive right bound is floor(e/d)+1, where d=abs(dx). Zero X steps reject
only rows with negative e. Signed floor quotient/remainder are prepared once
for e and dy. Each row adds the step quotient/remainder and performs one carry.
Thus traversal uses O(3) integer work per row, no division or per-pixel search.
Empty rows normalize to [0,0). It does not crop or change input geometry.

The initial quotient uses the exact positive-divisor auxiliary, with software
fallback. C truncation gives a product within the original signed32 numerator,
so remainder subtraction fits; negative remainders then adjust to mathematical
floor. Unsigned remainder addition cannot exceed 2*INT32_MAX-2. Valid row
endpoints bound the quotient advance, including its carry. Bounds are widened
before negation/addition and clamped before narrowing. Prepared state must not
be externally mutated. This is master-private numerical scratch, not an asset.

Host checks use 40,000 generated coefficient sets and independent per-pixel
int64 halfspace evaluation under signed overflow and undefined-behavior traps.
Actual target pixel/depth parity and timing are required before adoption.
