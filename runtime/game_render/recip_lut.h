#ifndef GAME_RENDER_RECIP_LUT_H
#define GAME_RENDER_RECIP_LUT_H

#include <stdint.h>

/* L1-cache-friendly reciprocal lookup tables (640 bytes total):
   - game_render_recip256[k] = floor((2^24 - 1) / (256 + k)) for k in 0..255
   - game_render_span_recip_q32[d] = ceil(2^32 / d) for span divisors d in 2..31 */

#if defined(GAME_RENDER_RECIP_EXTERN) && !defined(GAME_RENDER_RECIP_PROVIDER)
extern const uint16_t game_render_recip256[256];
extern const uint32_t game_render_span_recip_q32[32];
#else
#if defined(GAME_RENDER_RECIP_PROVIDER)
#define GAME_RENDER_RECIP_STORAGE
#else
#define GAME_RENDER_RECIP_STORAGE static
#endif

GAME_RENDER_RECIP_STORAGE const uint16_t game_render_recip256[256] = {
    65535u, 65280u, 65027u, 64776u, 64527u, 64280u, 64035u, 63791u, 63550u, 63310u, 63072u, 62836u, 62601u, 62368u, 62137u, 61908u,
    61680u, 61455u, 61230u, 61008u, 60787u, 60567u, 60349u, 60133u, 59918u, 59705u, 59493u, 59283u, 59074u, 58867u, 58661u, 58457u,
    58254u, 58052u, 57852u, 57653u, 57456u, 57260u, 57065u, 56871u, 56679u, 56488u, 56299u, 56111u, 55924u, 55738u, 55553u, 55370u,
    55188u, 55007u, 54827u, 54648u, 54471u, 54295u, 54120u, 53946u, 53773u, 53601u, 53430u, 53261u, 53092u, 52924u, 52758u, 52593u,
    52428u, 52265u, 52103u, 51941u, 51781u, 51622u, 51463u, 51306u, 51150u, 50994u, 50840u, 50686u, 50533u, 50382u, 50231u, 50081u,
    49932u, 49784u, 49636u, 49490u, 49344u, 49200u, 49056u, 48913u, 48770u, 48629u, 48489u, 48349u, 48210u, 48072u, 47934u, 47798u,
    47662u, 47527u, 47393u, 47259u, 47127u, 46995u, 46863u, 46733u, 46603u, 46474u, 46345u, 46218u, 46091u, 45964u, 45839u, 45714u,
    45590u, 45466u, 45343u, 45221u, 45100u, 44979u, 44858u, 44739u, 44620u, 44501u, 44384u, 44267u, 44150u, 44034u, 43919u, 43804u,
    43690u, 43577u, 43464u, 43351u, 43240u, 43129u, 43018u, 42908u, 42799u, 42690u, 42581u, 42473u, 42366u, 42259u, 42153u, 42048u,
    41943u, 41838u, 41734u, 41630u, 41527u, 41425u, 41323u, 41221u, 41120u, 41020u, 40920u, 40820u, 40721u, 40622u, 40524u, 40427u,
    40329u, 40233u, 40136u, 40041u, 39945u, 39850u, 39756u, 39662u, 39568u, 39475u, 39383u, 39290u, 39199u, 39107u, 39016u, 38926u,
    38836u, 38746u, 38657u, 38568u, 38479u, 38391u, 38304u, 38216u, 38130u, 38043u, 37957u, 37871u, 37786u, 37701u, 37617u, 37532u,
    37449u, 37365u, 37282u, 37200u, 37117u, 37035u, 36954u, 36873u, 36792u, 36711u, 36631u, 36551u, 36472u, 36393u, 36314u, 36235u,
    36157u, 36080u, 36002u, 35925u, 35848u, 35772u, 35696u, 35620u, 35544u, 35469u, 35394u, 35320u, 35246u, 35172u, 35098u, 35025u,
    34952u, 34879u, 34807u, 34735u, 34663u, 34592u, 34521u, 34450u, 34379u, 34309u, 34239u, 34169u, 34100u, 34030u, 33961u, 33893u,
    33825u, 33756u, 33689u, 33621u, 33554u, 33487u, 33420u, 33354u, 33288u, 33222u, 33156u, 33091u, 33026u, 32961u, 32896u, 32832u,
};

GAME_RENDER_RECIP_STORAGE const uint32_t game_render_span_recip_q32[32] = {
    UINT32_C(0x00000000), UINT32_C(0x00000000), UINT32_C(0x80000000), UINT32_C(0x55555556),
    UINT32_C(0x40000000), UINT32_C(0x33333334), UINT32_C(0x2aaaaaab), UINT32_C(0x24924925),
    UINT32_C(0x20000000), UINT32_C(0x1c71c71d), UINT32_C(0x1999999a), UINT32_C(0x1745d175),
    UINT32_C(0x15555556), UINT32_C(0x13b13b14), UINT32_C(0x12492493), UINT32_C(0x11111112),
    UINT32_C(0x10000000), UINT32_C(0x0f0f0f10), UINT32_C(0x0e38e38f), UINT32_C(0x0d79435f),
    UINT32_C(0x0ccccccd), UINT32_C(0x0c30c30d), UINT32_C(0x0ba2e8bb), UINT32_C(0x0b21642d),
    UINT32_C(0x0aaaaaab), UINT32_C(0x0a3d70a4), UINT32_C(0x09d89d8a), UINT32_C(0x097b425f),
    UINT32_C(0x0924924a), UINT32_C(0x08d3dcb1), UINT32_C(0x08888889), UINT32_C(0x08421085),
};

#undef GAME_RENDER_RECIP_STORAGE
#endif

typedef struct {
    uint32_t denominator;
    uint32_t reciprocal;
    unsigned shift;
} GameRenderRecip32;

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
#define GAME_RENDER_RECIP_INLINE static inline
#define GAME_RENDER_RECIP_ALWAYS_INLINE static inline __attribute__((always_inline))
#else
#define GAME_RENDER_RECIP_INLINE static inline
#define GAME_RENDER_RECIP_ALWAYS_INLINE static inline
#endif

/* Return r satisfying floor(2^62 / d_norm) - 2 <= r <= floor(2^62 / d_norm)
   for normalized d_norm in [2^31, 2^32 - 1]. Zero divisions. */
GAME_RENDER_RECIP_INLINE uint32_t game_render_recip_norm_u32(uint32_t d_norm)
{
    uint32_t r = (uint32_t)game_render_recip256[(d_norm >> 23) & 255u] << 15;
    uint64_t prod = (uint64_t)d_norm * r;
    uint32_t factor = (uint32_t)(((UINT64_C(1) << 63) - prod) >> 31);
    r = (uint32_t)(((uint64_t)r * factor) >> 31);
    prod = (uint64_t)d_norm * r;
    factor = (uint32_t)(((UINT64_C(1) << 63) - prod) >> 31);
    r = (uint32_t)(((uint64_t)r * factor) >> 31);
    return r;
}

GAME_RENDER_RECIP_INLINE uint32_t game_render_recip_norm_fast_u32(uint32_t d_norm)
{
    unsigned k = (d_norm >> 23) & 255u;
    uint32_t y0 = game_render_recip256[k];
    uint32_t y1 = k < 255u ? game_render_recip256[k + 1u] : 32768u;
    uint32_t frac = (d_norm >> 8) & 0x7fffu;
    uint32_t r = (y0 << 15) - (y0 - y1) * frac;
    uint64_t prod = (uint64_t)d_norm * r;
    uint64_t diff = (UINT64_C(1) << 63) - prod;
    uint32_t factor = ((uint32_t)(diff >> 32) << 1) | ((uint32_t)diff >> 31);
    uint64_t next = (uint64_t)r * factor;
    return ((uint32_t)(next >> 32) << 1) | ((uint32_t)next >> 31);
}

/* Fast ~29-bit reciprocal r30 ~= 2^62 / d_norm for d_norm in [2^31, 2^32 - 1].
   Uses interpolated recip256 + 1 pure-32-bit Newton step (zero 64-bit sub/add).
   Provably bounded in [2^30, 2^31 - 1]. */
GAME_RENDER_RECIP_ALWAYS_INLINE uint32_t game_render_recip_norm30_fast(uint32_t d_norm)
{
    unsigned k = (d_norm >> 23) & 255u;
    uint32_t y0 = game_render_recip256[k];
    uint32_t y1 = k < 255u ? game_render_recip256[k + 1u] : 32768u;
    uint32_t frac = (d_norm >> 8) & 0x7fffu;
    uint32_t r = (y0 << 15) - (y0 - y1) * frac;
    uint32_t p_hi = (uint32_t)(((uint64_t)d_norm * r) >> 32);
    uint32_t factor = UINT32_C(0x7fffffff) - p_hi;
    uint64_t next = (uint64_t)r * factor;
    return ((uint32_t)(next >> 32) << 2) | ((uint32_t)next >> 30);
}

/* Fast deterministic Q16.16 edge X step ~= dx * 65536 / dy for |dx| <= 8192, dy in [1, 8192].
   Depends only on (dx, dy) so shared edges between adjacent triangles are bit-identical.
   Uses unsigned shifts only -> zero SH-2 libgcc shift calls. */
GAME_RENDER_RECIP_INLINE int32_t game_render_edge_step(int32_t dx, uint32_t dy)
{
    if (!dx) return 0;
    if (dy == 1u) return dx * 65536;
    uint32_t dn = dy << 18;
    unsigned rz = 0u;
    if (!(dn & UINT32_C(0xff000000))) { dn <<= 8; rz += 8u; }
    if (!(dn & UINT32_C(0xf0000000))) { dn <<= 4; rz += 4u; }
    if (!(dn & UINT32_C(0xc0000000))) { dn <<= 2; rz += 2u; }
    if (!(dn & UINT32_C(0x80000000))) { dn <<= 1; rz += 1u; }
    unsigned k = (dn >> 23) & 255u;
    uint32_t frac = (dn >> 15) & 255u;
    uint32_t r16;
    if (!k && !frac) {
        r16 = 65536u;
    } else {
        uint32_t y0 = game_render_recip256[k];
        uint32_t y1 = k < 255u ? game_render_recip256[k + 1u] : 32768u;
        r16 = y0 - (((y0 - y1) * frac) >> 8);
    }
    int neg = dx < 0;
    uint32_t mag = (neg ? 0u - (uint32_t)dx : (uint32_t)dx) * r16;
    unsigned sh = 13u - rz;
    if (sh & 8u) mag >>= 8;
    if (sh & 4u) mag >>= 4;
    if (sh & 2u) mag >>= 2;
    if (sh & 1u) mag >>= 1;
    return neg ? -(int32_t)mag : (int32_t)mag;
}

static inline unsigned game_render_clz32(uint32_t value)
{
    unsigned shift = 0;
    if (!(value & UINT32_C(0xffff0000))) { value <<= 16; shift += 16; }
    if (!(value & UINT32_C(0xff000000))) { value <<= 8; shift += 8; }
    if (!(value & UINT32_C(0xf0000000))) { value <<= 4; shift += 4; }
    if (!(value & UINT32_C(0xc0000000))) { value <<= 2; shift += 2; }
    if (!(value & UINT32_C(0x80000000))) { shift += 1; }
    return shift;
}

GAME_RENDER_RECIP_ALWAYS_INLINE unsigned game_render_norm32(uint32_t value, uint32_t *d_norm_out)
{
    unsigned shift = 0;
    if (!(value & UINT32_C(0xffff0000))) { value <<= 16; shift += 16; }
    if (!(value & UINT32_C(0xff000000))) { value <<= 8; shift += 8; }
    if (!(value & UINT32_C(0xf0000000))) { value <<= 4; shift += 4; }
    if (!(value & UINT32_C(0xc0000000))) { value <<= 2; shift += 2; }
    if (!(value & UINT32_C(0x80000000))) { value <<= 1; shift += 1; }
    *d_norm_out = value;
    return shift;
}

GAME_RENDER_RECIP_INLINE void game_render_shl64_parts(uint64_t value, unsigned shift,
                                                      uint32_t *hi_out, uint32_t *lo_out)
{
    uint32_t hi = (uint32_t)(value >> 32);
    uint32_t lo = (uint32_t)value;
    if (shift & 16u) { hi = (hi << 16) | (lo >> 16); lo <<= 16; }
    if (shift & 8u)  { hi = (hi << 8)  | (lo >> 24); lo <<= 8;  }
    if (shift & 4u)  { hi = (hi << 4)  | (lo >> 28); lo <<= 4;  }
    if (shift & 2u)  { hi = (hi << 2)  | (lo >> 30); lo <<= 2;  }
    if (shift & 1u)  { hi = (hi << 1)  | (lo >> 31); lo <<= 1;  }
    *hi_out = hi;
    *lo_out = lo;
}

GAME_RENDER_RECIP_INLINE GameRenderRecip32 game_render_recip32_fast(uint32_t denominator)
{
    uint32_t d_norm = 0;
    unsigned shift = game_render_norm32(denominator, &d_norm);
    GameRenderRecip32 result = { denominator, game_render_recip_norm_fast_u32(d_norm), shift };
    return result;
}

/* Exact unsigned quotient floor(magnitude / inv.denominator) for magnitude < (inv.denominator << 31). */
GAME_RENDER_RECIP_INLINE uint32_t game_render_recip32_udiv_fast(uint64_t magnitude, GameRenderRecip32 inv)
{
    uint32_t scaled_hi, scaled_lo;
    game_render_shl64_parts(magnitude, inv.shift, &scaled_hi, &scaled_lo);
    uint64_t hi = (uint64_t)scaled_hi * inv.reciprocal;
    uint64_t lo = (uint64_t)scaled_lo * inv.reciprocal;
    uint64_t sum = hi + (uint32_t)(lo >> 32);
    uint32_t q = ((uint32_t)(sum >> 32) << 2) | ((uint32_t)sum >> 30);
    uint64_t rem = magnitude - (uint64_t)q * inv.denominator;
    while (rem >= inv.denominator) {
        ++q;
        rem -= inv.denominator;
    }
    return q;
}

GAME_RENDER_RECIP_INLINE int game_render_recip32_in_fast_range(uint64_t magnitude, uint32_t denominator)
{
    uint32_t mag_hi = (uint32_t)(magnitude >> 32);
    uint32_t mag_lo = (uint32_t)magnitude;
    uint32_t lim_hi = denominator >> 1;
    uint32_t lim_lo = denominator << 31;
    return (mag_hi < lim_hi) || (mag_hi == lim_hi && mag_lo < lim_lo);
}

#if defined(GAME_RENDER_RECIP_EXTERN) && !defined(GAME_RENDER_RECIP_PROVIDER)
extern GameRenderRecip32 game_render_recip32(uint32_t denominator);
extern uint64_t game_render_recip32_udiv(uint64_t magnitude, GameRenderRecip32 inv);
extern int64_t game_render_recip32_div(int64_t numerator, GameRenderRecip32 inv);
extern int64_t game_render_div_i64_u32(int64_t numerator, uint32_t denominator);
extern int32_t game_render_div_span(int32_t delta, unsigned d);
#else
#if defined(GAME_RENDER_RECIP_PROVIDER)
#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
#define GAME_RENDER_RECIP_FN __attribute__((noinline, optimize("O2")))
#define GAME_RENDER_RECIP_COLD static __attribute__((noinline, optimize("Os")))
#elif defined(__GNUC__)
#define GAME_RENDER_RECIP_FN __attribute__((noinline))
#define GAME_RENDER_RECIP_COLD static __attribute__((noinline))
#else
#define GAME_RENDER_RECIP_FN
#define GAME_RENDER_RECIP_COLD static
#endif
#else
#define GAME_RENDER_RECIP_FN static inline
#define GAME_RENDER_RECIP_COLD static inline
#endif

GAME_RENDER_RECIP_FN GameRenderRecip32 game_render_recip32(uint32_t denominator)
{
    uint32_t d_norm = 0;
    unsigned shift = game_render_norm32(denominator, &d_norm);
    GameRenderRecip32 result = { denominator, game_render_recip_norm_u32(d_norm), shift };
    return result;
}

GAME_RENDER_RECIP_FN uint64_t game_render_recip32_udiv(uint64_t magnitude, GameRenderRecip32 inv);

GAME_RENDER_RECIP_COLD uint64_t game_render_recip32_udiv_wide(uint64_t magnitude, GameRenderRecip32 inv)
{
    uint64_t hi_part = magnitude >> 31;
    uint64_t q_hi = game_render_recip32_in_fast_range(hi_part, inv.denominator) ?
                    (uint64_t)game_render_recip32_udiv_fast(hi_part, inv) :
                    game_render_recip32_udiv(hi_part, inv);
    uint64_t rem_hi = hi_part - q_hi * inv.denominator;
    uint64_t lo_part = (rem_hi << 31) | (magnitude & UINT32_C(0x7fffffff));
    uint32_t q_lo = game_render_recip32_udiv_fast(lo_part, inv);
    return (q_hi << 31) | q_lo;
}

/* Exact unsigned quotient floor(magnitude / inv.denominator) for any uint64_t magnitude and nonzero uint32_t denominator. */
GAME_RENDER_RECIP_FN uint64_t game_render_recip32_udiv(uint64_t magnitude, GameRenderRecip32 inv)
{
    if (game_render_recip32_in_fast_range(magnitude, inv.denominator))
        return game_render_recip32_udiv_fast(magnitude, inv);
    return game_render_recip32_udiv_wide(magnitude, inv);
}

/* Exact signed quotient trunc(numerator / inv.denominator) for positive denominator <= INT32_MAX. Zero divisions. */
GAME_RENDER_RECIP_FN int64_t game_render_recip32_div(int64_t numerator, GameRenderRecip32 inv)
{
    const int negative = numerator < 0;
    const uint64_t magnitude = negative ? 0u - (uint64_t)numerator : (uint64_t)numerator;
    uint64_t quotient = game_render_recip32_udiv(magnitude, inv);
    return negative ? -(int64_t)quotient : (int64_t)quotient;
}

GAME_RENDER_RECIP_FN int64_t game_render_div_i64_u32(int64_t numerator, uint32_t denominator)
{
    return game_render_recip32_div(numerator, game_render_recip32(denominator));
}

/* Exact span step division trunc(delta / d) for d in 1..31 (lengths 2..32). Zero divisions. */
GAME_RENDER_RECIP_FN int32_t game_render_div_span(int32_t delta, unsigned d)
{
    if (d <= 1u) return delta;
    const int negative = delta < 0;
    const uint32_t mag = negative ? 0u - (uint32_t)delta : (uint32_t)delta;
    uint32_t q;
    if (d < 32u && mag < UINT32_C(0x08000000)) {
        q = (uint32_t)(((uint64_t)mag * game_render_span_recip_q32[d]) >> 32);
    } else {
        q = (uint32_t)game_render_recip32_udiv((uint64_t)mag, game_render_recip32(d));
    }
    return negative ? -(int32_t)q : (int32_t)q;
}

#undef GAME_RENDER_RECIP_FN
#undef GAME_RENDER_RECIP_COLD
#endif

/* Exact inline signed quotient trunc(numerator / inv.denominator) for positive denominator <= INT32_MAX.
   Uses the inline fast path whenever magnitude < (denominator << 31). */
GAME_RENDER_RECIP_INLINE int64_t game_render_recip32_div_fast(int64_t numerator, GameRenderRecip32 inv)
{
    const int negative = numerator < 0;
    const uint64_t magnitude = negative ? 0u - (uint64_t)numerator : (uint64_t)numerator;
    uint64_t quotient = game_render_recip32_in_fast_range(magnitude, inv.denominator) ?
                        (uint64_t)game_render_recip32_udiv_fast(magnitude, inv) :
                        game_render_recip32_udiv(magnitude, inv);
    return negative ? -(int64_t)quotient : (int64_t)quotient;
}

#undef GAME_RENDER_RECIP_INLINE
#undef GAME_RENDER_RECIP_ALWAYS_INLINE

/* Exact floor((numerator << 32) / denominator) for 0 <= numerator <= denominator, denominator > 0. Zero divisions. */
#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
static __attribute__((noinline, optimize("Os"), unused)) uint64_t game_render_fraction_q32(uint64_t numerator, uint64_t denominator)
#else
static inline uint64_t game_render_fraction_q32(uint64_t numerator, uint64_t denominator)
#endif
{
    if (numerator >= denominator) return UINT64_C(1) << 32;
    if (!numerator) return 0;
    if (denominator <= UINT32_MAX) {
        GameRenderRecip32 inv = game_render_recip32((uint32_t)denominator);
        uint32_t q = (uint32_t)(((uint64_t)((uint32_t)numerator << inv.shift) * inv.reciprocal) >> 30);
        uint64_t target = numerator << 32;
        uint64_t prod = (uint64_t)q * (uint32_t)denominator;
        while (prod > target) { --q; prod -= (uint32_t)denominator; }
        while (target - prod >= (uint32_t)denominator) { ++q; prod += (uint32_t)denominator; }
        return q;
    }
    uint32_t hi = (uint32_t)(denominator >> 32);
    unsigned s = 32u - game_render_clz32(hi);
    uint32_t d_hi = (uint32_t)(denominator >> s);
    uint32_t n_hi = (uint32_t)(numerator >> s);
    uint32_t r = game_render_recip_norm_u32(d_hi);
    uint64_t q64 = ((uint64_t)n_hi * r) >> 30;
    uint32_t q = q64 > UINT32_MAX ? UINT32_MAX : (uint32_t)q64;
    uint32_t den_lo = (uint32_t)denominator;
    uint32_t den_hi = (uint32_t)(denominator >> 32);
    uint64_t p_lo = (uint64_t)q * den_lo;
    uint64_t p_hi = (uint64_t)q * den_hi + (p_lo >> 32);
    uint32_t p_lo32 = (uint32_t)p_lo;
    while (p_hi > numerator || (p_hi == numerator && p_lo32 != 0u)) {
        --q;
        uint32_t borrow = p_lo32 < den_lo ? 1u : 0u;
        p_lo32 -= den_lo;
        p_hi -= (uint64_t)den_hi + borrow;
    }
    uint32_t r_lo = 0u - p_lo32;
    uint64_t r_hi = numerator - p_hi - (p_lo32 != 0u ? 1u : 0u);
    while (r_hi > den_hi || (r_hi == den_hi && r_lo >= den_lo)) {
        ++q;
        uint32_t borrow = r_lo < den_lo ? 1u : 0u;
        r_lo -= den_lo;
        r_hi -= (uint64_t)den_hi + borrow;
    }
    return q;
}

static inline uint32_t game_render_fraction_q30(uint64_t numerator, uint64_t denominator)
{
    return (uint32_t)(game_render_fraction_q32(numerator, denominator) >> 2);
}

#endif
