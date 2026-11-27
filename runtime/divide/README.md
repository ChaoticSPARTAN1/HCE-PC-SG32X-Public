# Checked SH7604 division auxiliary

The optional accelerator accepts a signed 64-bit numerator, positive signed
32-bit divisor and signed 32-bit quotient/remainder. Exact product bounds reject
zero/negative divisors and quotient overflow before touching registers. Numerator
limits include the truncated remainder interval at both quotient extremes.
The bounds test compares two unsigned 32-bit words: nonnegative `n < d*2^31`,
negative `~uint64(n) < d*2^31+d-1`. Thus the hot domain check needs no 64-bit
multiplication or division. The positive-divisor entry point inlines device
access and omits the unused remainder read; the validating public operation
still reads and checks the remainder. Every enabled path checks control flags.
Unsigned or signed wrapper operations outside this domain retain the exact C
software division. Their inputs must satisfy C's defined-division preconditions.
Invalid, unavailable and faulted operations leave result storage unchanged.

The caller owns the master CPU's DIVU exclusively. Initialization requires IRQ
mask15, disables overflow IRQs and clears the sticky flag. The helper is
nonreentrant and must not be called from interrupts or shared with other DIVU
users. Each operation writes DVCR/DVSR and high/low dividend words, waits at least
39 NOP cycles, then reads quotient/remainder and verifies control flags. It does
not change clocks, flash, firmware, FRT or bus controls.

Primary register/access/latency facts: [SH7604 Hardware Manual, section10,
pp287–294](https://antime.kapsi.fi/sega/files/sh7604.pdf). PicoDrive at the pinned
revision calculates DIVU results immediately and does not model busy stalls or
overflow flags. The explicit wait prevents a zero-latency emulator benchmark.
Software prevalidation avoids relying on the absent overflow model. This does not
prove physical performance, errata acceptance or real cache timing. Target
software-comparison vectors and primitive/frame measurements are required before
using the accelerator in a candidate. Existing game backend statuses are unchanged.
