/* Golden scalar cross-product; exact physical extent and full-buffer preservation. */
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>

struct dto_row { int64_t account_id, balance; };
size_t dto_mp_write(uint8_t *, size_t, size_t, int64_t, int64_t);
int dto_mp_read(const uint8_t *, size_t, struct dto_row *);

static const struct { int64_t value; const char *hex; } cases[] = {
    {0,"00"},{4,"04"},{2,"02"},{-32,"e0"},{-1,"ff"},
    {-33,"d0df"},{-128,"d080"},{-129,"d1ff7f"},{-32768,"d18000"},
    {-32769,"d2ffff7fff"},{INT32_MIN,"d280000000"},
    {INT64_C(-2147483649),"d3ffffffff7fffffff"},{INT64_MIN,"d38000000000000000"},
    {127,"7f"},{1,"01"},{128,"cc80"},{255,"ccff"},{256,"cd0100"},
    {65535,"cdffff"},{65536,"ce00010000"},{INT64_C(4294967295),"ceffffffff"},
    {INT64_C(4294967296),"cf0000000100000000"},{INT64_MAX,"cf7fffffffffffffff"}
};
static size_t hex_append(uint8_t *dst, const char *hex) {
    size_t n = strlen(hex)/2;
    for (size_t i=0;i<n;++i) {
        unsigned v=0;
        assert(sscanf(hex+2*i,"%2x",&v)==1);
        dst[i]=(uint8_t)v;
    }
    return n;
}
int main(void) {
    size_t pairs=0, writes=0, reads=0;
    const size_t count=sizeof cases/sizeof cases[0];
    for(size_t i=0;i<count;++i) for(size_t j=0;j<count;++j) {
        uint8_t golden[38];
        size_t n=hex_append(golden,"82aa6163636f756e745f6964");
        n+=hex_append(golden+n,cases[i].hex);
        n+=hex_append(golden+n,"a762616c616e6365");
        n+=hex_append(golden+n,cases[j].hex);
        assert(n>=22 && n<=38);
        for(size_t pos=0;pos<=7;++pos) {
            for(size_t slack=0;slack<=2;++slack) {
                /* Test one short, exact and one extra byte. */
                size_t cap=pos+n-1+slack;
                uint8_t *buf=malloc(cap), *expected=malloc(cap);
                assert(buf && expected);
                memset(buf,0xa5,cap); memset(expected,0xa5,cap);
                if(slack) memcpy(expected+pos,golden,n);
                assert(dto_mp_write(buf,cap,pos,cases[i].value,cases[j].value)==(slack?n:0));
                assert(memcmp(buf,expected,cap)==0);
                ++writes;
                if(slack) {
                    struct dto_row out={11,22};
                    assert(dto_mp_read(buf+pos,n,&out));
                    assert(out.account_id==cases[i].value && out.balance==cases[j].value);
                    ++reads;
                    if(slack==2) {
                        out=(struct dto_row){11,22};
                        assert(!dto_mp_read(buf+pos,n+1,&out));
                        assert(out.account_id==11 && out.balance==22);
                        ++reads;
                    }
                }
                free(expected); free(buf);
            }
        }
        ++pairs;
    }
    assert(pairs==529 && writes==12696 && reads==12696);
    printf("DTO_CROSS_PRODUCT_PASS pairs=%zu writes=%zu reads=%zu\n",pairs,writes,reads);
    return 0;
}
