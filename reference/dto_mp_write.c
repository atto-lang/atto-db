/* Host-only bounded DTO MessagePack writer. No heap or external calls. */
#include <stdint.h>
#include <stddef.h>
#include <limits.h>

static size_t integer_width(int64_t n) {
    if (n >= -32 && n <= 127) return 1;
    if (n >= 0) {
        if (n <= UINT8_MAX) return 2;
        if (n <= UINT16_MAX) return 3;
        if (n <= UINT32_MAX) return 5;
        return 9;
    }
    if (n >= INT8_MIN) return 2;
    if (n >= INT16_MIN) return 3;
    if (n >= INT32_MIN) return 5;
    return 9;
}
static size_t emit_integer(uint8_t *out, int64_t n, size_t w) {
    uint64_t bits = (uint64_t)n;
    if (w == 1) {
        out[0] = (uint8_t)bits;
        return 1;
    }
    unsigned k = w == 2 ? 0 : w == 3 ? 1 : w == 5 ? 2 : 3;
    out[0] = (uint8_t)((n >= 0 ? 0xcc : 0xd0) + k);
    for (size_t i = 1; i < w; ++i)
        out[i] = (uint8_t)(bits >> ((w - i - 1) * 8));
    return w;
}
/* Caller provides a valid writable array of capacity bytes.
 * Returns 0 on denial, otherwise bytes written; no writes on denial.
 * No cursor pointer aliasing, all inputs by value. */
size_t dto_mp_write(uint8_t *out, size_t capacity, size_t pos, int64_t a, int64_t b) {
    const size_t aw = integer_width(a), bw = integer_width(b);
    const size_t total = 20 + aw + bw;
    if (!out || pos > capacity || total > capacity - pos) return 0;
    static const uint8_t prefix[] = {0x82,0xaa,'a','c','c','o','u','n','t','_','i','d'};
    static const uint8_t middle[] = {0xa7,'b','a','l','a','n','c','e'};
    size_t p = pos;
    for (size_t i=0;i<sizeof prefix;++i) out[p++] = prefix[i];
    p += emit_integer(out+p,a,aw);
    for (size_t i=0;i<sizeof middle;++i) out[p++] = middle[i];
    p += emit_integer(out+p,b,bw);
    return p-pos;
}
