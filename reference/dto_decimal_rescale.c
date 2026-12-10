/* Candidate exact fixed-scale decimal reference, not a ratified Atto ABI.
 * Scale 0..18; coefficient signed i64. No implicit rounding. Valid out required.
 * Every denial leaves output unchanged. */
#include <stdint.h>
#include <limits.h>
#include <stddef.h>
int dto_rescale_exact(int64_t n, int from, int to, int64_t *out) {
    if (!out || from < 0 || from > 18 || to < 0 || to > 18) return 0;
    while (from < to) {
        if (n < INT64_MIN/10 || n > INT64_MAX/10) return 0;
        n *= 10; ++from;
    }
    while (from > to) {
        if (n % 10 != 0) return 0;
        n /= 10; --from;
    }
    *out = n; return 1;
}
