/* Proposed bounded signed-i64 decimal round-half-even reference.
 * Reduction only; scales 0..18. No implicit rounding and no repeated rounding.
 * Failure preserves *out. This is not a ratified Atto wire profile. */
#include <stdint.h>
#include <stddef.h>
#include <limits.h>
int dto_round_half_even_i64(int64_t n, int from, int to, int64_t *out) {
    if (!out || from < 0 || from > 18 || to < 0 || to > from) return 0;
    if (from == to) { *out = n; return 1; }
    uint64_t d = 1;
    for (int k = to; k < from; ++k) d *= UINT64_C(10);
    /* Unsigned arithmetic avoids negating INT64_MIN. */
    uint64_t m = n < 0 ? UINT64_C(0) - (uint64_t)n : (uint64_t)n;
    uint64_t q = m / d, r = m % d;
    if (r > d / 2 || (r == d / 2 && (q & 1))) ++q;
    /* from > to => d >= 10; q + 1 is strictly less than INT64_MAX. */
    int64_t v = (int64_t)q;
    *out = n < 0 ? -v : v;
    return 1;
}
