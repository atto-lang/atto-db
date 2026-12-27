/* Additional boundary tests for the DTO reference implementations.
 * Build: cc -std=c11 -Wall -Wextra -O1 tests/additional_dto_boundaries_test.c \
 *          reference/dto_decimal_rescale.c reference/dto_mp_write.c \
 *          reference/dto_mp_read.c -o /tmp/additional_dto_boundaries_test
 * Independent oracles: __int128 rescale arithmetic and write/read
 * round-trip with truncation rejection. */
#include <stdint.h>
#include <inttypes.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include <assert.h>
#include <limits.h>

int dto_rescale_exact(int64_t, int, int, int64_t *);
struct dto_row { int64_t account_id, balance; };
int dto_mp_read(const uint8_t *, size_t, struct dto_row *);
size_t dto_mp_write(uint8_t *, size_t, size_t, int64_t, int64_t);

static void check_rescale(int64_t n, int f, int t) {
    int64_t out = 4242;
    int ok = f >= 0 && f <= 18 && t >= 0 && t <= 18;
    __int128 x = n, p = 1;
    if (ok) {
        int gap = f < t ? t - f : f - t;
        for (int i = 0; i < gap; i++) p *= 10;
        if (f < t) x *= p;
        else if (f > t) { if (x % p) ok = 0; x /= p; }
        if (x < INT64_MIN || x > INT64_MAX) ok = 0;
    }
    assert(dto_rescale_exact(n, f, t, &out) == ok);
    if (ok) assert(out == (int64_t)x);
    else assert(out == 4242);
}

static void check_mp_roundtrip(int64_t a, int64_t b) {
    uint8_t buf[64];
    size_t len = dto_mp_write(buf, sizeof buf, 0, a, b);
    assert(len > 0 && len <= sizeof buf);
    struct dto_row out = {INT64_C(111), INT64_C(222)};
    assert(dto_mp_read(buf, len, &out));
    assert(out.account_id == a && out.balance == b);
    /* Every proper prefix must be rejected and leave the row untouched. */
    for (size_t cut = 0; cut < len; cut++) {
        struct dto_row sentinel = {INT64_C(111), INT64_C(222)};
        assert(!dto_mp_read(buf, cut, &sentinel));
        assert(sentinel.account_id == INT64_C(111) && sentinel.balance == INT64_C(222));
    }
    /* Trailing garbage must be rejected. */
    uint8_t extended[65];
    memcpy(extended, buf, len);
    extended[len] = 0xff;
    struct dto_row sentinel = {INT64_C(111), INT64_C(222)};
    assert(!dto_mp_read(extended, len + 1, &sentinel));
}

int main(void) {
    /* Rescale: extremes, sign, and scale boundaries. */
    const int64_t vals[] = {INT64_MIN, INT64_MIN + 1, INT64_MAX, INT64_MAX - 1,
                            -1000, -100, -10, -1, 0, 1, 10, 100, 1000};
    for (size_t i = 0; i < sizeof vals / sizeof *vals; i++)
        for (int f = -1; f <= 19; f++)
            for (int t = -1; t <= 19; t++)
                check_rescale(vals[i], f, t);
    assert(!dto_rescale_exact(0, 0, 0, NULL));
    { int64_t out = 0; assert(!dto_rescale_exact(INT64_MAX, 0, 1, &out)); }

    /* MessagePack rows: zero, sign, and 64-bit extremes. */
    check_mp_roundtrip(0, 0);
    check_mp_roundtrip(1, -1);
    check_mp_roundtrip(-1, 1);
    check_mp_roundtrip(INT64_MAX, INT64_MIN);
    check_mp_roundtrip(INT64_MIN, INT64_MAX);
    check_mp_roundtrip(123456789, -987654321);
    check_mp_roundtrip(127, 128);
    check_mp_roundtrip(-128, -129);
    check_mp_roundtrip(255, 256);
    check_mp_roundtrip(-256, -257);
    printf("ADDITIONAL_DTO_BOUNDARIES_PASS\n");
    return 0;
}
