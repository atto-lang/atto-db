/* Actual C codec harness: concrete regression + optional bounded model checking.
 * Valid non-overlapping objects are premises. No concurrency claim. */
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <limits.h>

struct dto_row { int64_t account_id, balance; };
size_t dto_mp_write(uint8_t *, size_t, size_t, int64_t, int64_t);
int dto_mp_read(const uint8_t *, size_t, struct dto_row *);

#ifdef DTO_CBMC
extern size_t nondet_size_t(void);
extern int64_t nondet_i64(void);
extern uint8_t nondet_u8(void);
#define ASSUME(x) __CPROVER_assume(x)
#else
#define ASSUME(x) assert(x)
#endif

/* Independent, signed interval specification of canonical scalar length. */
static size_t scalar_extent(int64_t x) {
    static const int64_t lo[] = {-32, -128, -32768, INT32_MIN, INT64_MIN};
    static const int64_t hi[] = {127, 255, 65535, UINT32_MAX, INT64_MAX};
    static const size_t extent[] = {1, 2, 3, 5, 9};
    for (size_t i=0; i<5; ++i)
        if (x >= lo[i] && x <= hi[i]) return extent[i];
    assert(0); return 0;
}

static void check_write(int64_t a, int64_t b, size_t cap, size_t pos) {
    ASSUME(cap <= 48);
    uint8_t *out = malloc(cap ? cap : 1);
    ASSUME(out != NULL);
    memset(out, 0xa5, cap ? cap : 1);
    size_t required = 20 + scalar_extent(a) + scalar_extent(b);
    int admitted = pos <= cap && required <= cap - pos;
    size_t n = dto_mp_write(out,cap,pos,a,b);
    assert(n == (admitted ? required : 0));
    for (size_t i=0;i<cap;++i) {
        if (!admitted || i < pos || i-pos >= n) assert(out[i] == 0xa5);
    }
    if (cap == 0) assert(out[0] == 0xa5);
    if (admitted) {
        struct dto_row value = {17, -29};
        assert(dto_mp_read(out+pos,n,&value) == 1);
        assert(value.account_id == a && value.balance == b);
    }
    free(out);
}

static void check_read(const uint8_t *input, size_t len, int64_t a, int64_t b) {
    ASSUME(len <= 39);
    struct dto_row value = {a,b};
    int ok = dto_mp_read(input,len,&value);
    assert(ok == 0 || ok == 1);
    if (!ok) {
        assert(value.account_id == a && value.balance == b);
    } else {
        uint8_t encoded[38];
        assert(len >= 22 && len <= sizeof encoded);
        assert(dto_mp_write(encoded,sizeof encoded,0,value.account_id,value.balance) == len);
        for (size_t i=0;i<len;++i) assert(encoded[i] == input[i]);
    }
}

#ifdef DTO_CBMC
/* Use separate --function invocations to avoid conflating proof paths. */
void prove_writer(void) {
    size_t cap = nondet_size_t();
    ASSUME(cap <= 48);
    check_write(nondet_i64(),nondet_i64(),cap,nondet_size_t());
}
void prove_reader(void) {
    size_t len = nondet_size_t();
    ASSUME(len <= 39);
    uint8_t *input = malloc(len ? len : 1);
    ASSUME(input != NULL);
    for (size_t i=0;i<len;++i) input[i] = nondet_u8();
    if (len == 0) input[0] = nondet_u8();
    check_read(input,len,nondet_i64(),nondet_i64());
    free(input);
}
#else
/* Deterministic xorshift PRNG for repeatable concrete sampling, not a proof. */
static uint64_t rng=UINT64_C(0x126e938accbd1234);
static uint64_t next(void) { rng ^= rng<<13; rng ^= rng>>7; rng ^= rng<<17; return rng; }
static int64_t signed_value(uint64_t b) { return b<=INT64_MAX?(int64_t)b:-1-(int64_t)(UINT64_MAX-b); }
int main(void) {
    static const int64_t edges[]={INT64_MIN,INT32_MIN,INT16_MIN,INT8_MIN,-33,-32,-1,0,127,128,255,256,65535,65536,UINT32_MAX,INT64_C(4294967296),INT64_MAX};
    size_t writes=0,reads=0;
    /* Every bounded capacity and representative offset, including SIZE_MAX. */
    for (size_t i=0;i<sizeof edges/sizeof edges[0];++i)
        for (size_t j=0;j<sizeof edges/sizeof edges[0];++j)
            for (size_t cap=0;cap<=48;++cap) {
                const size_t offsets[]={0,1,cap/2,cap,cap+1,SIZE_MAX};
                for (size_t p=0;p<sizeof offsets/sizeof offsets[0];++p) {
                    check_write(edges[i],edges[j],cap,offsets[p]); ++writes;
                }
            }
    for (size_t k=0;k<20000;++k) {
        int64_t a=signed_value(next()),b=signed_value(next());
        size_t cap=(size_t)(next()%49),pos=(size_t)(next()%50);
        check_write(a,b,cap,pos); ++writes;
        uint8_t full[38];
        size_t n=dto_mp_write(full,sizeof full,0,a,b); assert(n>=22 && n<=38);
        size_t len=(size_t)(next()%40);
        uint8_t *input=malloc(len?len:1); assert(input);
        for(size_t i=0;i<len;++i) input[i]=(k%2==0 && i<n)?full[i]:(uint8_t)next();
        if (len && k%3==0) input[next()%len]^=(uint8_t)(1u<<(next()%8));
        check_read(input,len,17,-29); ++reads; free(input);
    }
    assert(writes==104966 && reads==20000);
    printf("DTO_REFINEMENT_CONCRETE_PASS writes=%zu reads=%zu\n",writes,reads);
    return 0;
}
#endif
