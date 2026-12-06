/* Host-only strict fixed DTO MessagePack decoder. */
#include <stdint.h>
#include <stddef.h>
#include <limits.h>

struct dto_row { int64_t account_id, balance; };
struct cursor { const uint8_t *buf; size_t len, pos; };

static int take(struct cursor *c, const uint8_t *expected, size_t n) {
    if (c->pos > c->len || n > c->len-c->pos) return 0;
    for (size_t i=0;i<n;++i) if(c->buf[c->pos+i]!=expected[i]) return 0;
    c->pos+=n;
    return 1;
}
static uint8_t canonical_tag(int64_t n) {
    if(n>=-32 && n<=127) return (uint8_t)(uint64_t)n;
    if(n>=0) {
        if(n<=UINT8_MAX) return 0xcc;
        if(n<=UINT16_MAX) return 0xcd;
        if(n<=UINT32_MAX) return 0xce;
        return 0xcf;
    }
    if(n>=INT8_MIN) return 0xd0;
    if(n>=INT16_MIN) return 0xd1;
    if(n>=INT32_MIN) return 0xd2;
    return 0xd3;
}
static int read_integer(struct cursor *c,int64_t *result) {
    if(c->pos>=c->len) return 0;
    uint8_t tag=c->buf[c->pos++];
    if(tag<=127) { *result=tag; return 1; }
    if(tag>=224) { *result=(int64_t)tag-256; return 1; }
    if(tag<0xcc || tag>0xd3) return 0;
    unsigned is_signed=tag>=0xd0;
    unsigned width=1u<<((tag-0xccu)&3u);
    if(width>c->len-c->pos) return 0;
    uint64_t bits=0;
    for(unsigned i=0;i<width;++i) bits=(bits<<8)|c->buf[c->pos++];
    if(is_signed && width<8 && (bits & (UINT64_C(1)<<(width*8-1))))
        bits |= UINT64_MAX << (width*8);
    if(!is_signed && bits>INT64_MAX) return 0;
    /* No out-of-range unsigned-to-signed cast or signed overflow. */
    int64_t value=bits<=INT64_MAX?(int64_t)bits:-1-(int64_t)(UINT64_MAX-bits);
    if(canonical_tag(value)!=tag) return 0;
    *result=value;
    return 1;
}
/* Exact frame length, valid immutable source and writable non-overlapping
 * output object are caller premises. On refusal, output remains unchanged.
 * No synchronization or concurrent publication claim. */
int dto_mp_read(const uint8_t *input,size_t length,struct dto_row *out) {
    static const uint8_t prefix[]={0x82,0xaa,'a','c','c','o','u','n','t','_','i','d'};
    static const uint8_t middle[]={0xa7,'b','a','l','a','n','c','e'};
    if(!input || !out || length<22 || length>38) return 0;
    struct cursor c={input,length,0};
    struct dto_row tmp;
    if(!take(&c,prefix,sizeof prefix) || !read_integer(&c,&tmp.account_id) ||
       !take(&c,middle,sizeof middle) || !read_integer(&c,&tmp.balance) ||
       c.pos!=length) return 0;
    *out=tmp;
    return 1;
}
