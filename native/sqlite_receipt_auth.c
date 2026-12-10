#include "sqlite_receipt_auth.h"
#include <openssl/crypto.h>
#include <openssl/evp.h>
#include <openssl/core_names.h>
#include <openssl/params.h>
#include <string.h>
static int number(EVP_MAC_CTX *ctx,uint64_t v) {
    unsigned char b[8];
    for(int i=7;i>=0;i--){b[i]=(unsigned char)v;v>>=8;}
    return EVP_MAC_update(ctx,b,sizeof(b))==1;
}
static int blob(EVP_MAC_CTX *ctx,const void *p,size_t n) {
    return number(ctx,(uint64_t)n)&&(!n||EVP_MAC_update(ctx,p,n)==1);
}
static int text(EVP_MAC_CTX *ctx,const char *p) {
    if(!p)return 0;
    size_t n=0;
    while(n<=ATTO_RECEIPT_MAX_TEXT&&p[n])n++;
    return n>0&&n<=ATTO_RECEIPT_MAX_TEXT&&blob(ctx,p,n);
}
int atto_receipt_tag(const uint8_t key[32],const char *stream,atto_sqlite_owner o,
    atto_sqlite_ticket t,const atto_sqlite_outbox_event *e,int64_t seq,uint8_t tag[32]) {
    if(!tag)return 0;
    /* Output must not overlap inputs. Never leave a partial tag on failure. */
    memset(tag,0,32);
    if(!key||!e||seq<=0||e->version<=0||!o.tenant||!o.actor||!o.incarnation||!o.issuer||!t.gate_id||!t.serial||
        o.tenant>INT64_MAX||o.actor>INT64_MAX||o.incarnation>INT64_MAX||o.issuer>INT64_MAX||t.gate_id>INT64_MAX||
        e->payload_length>ATTO_RECEIPT_MAX_PAYLOAD||(!e->payload&&e->payload_length))return 0;
    static const unsigned char domain[]="AttoSQLiteReceipt/v1";
    EVP_MAC *mac=EVP_MAC_fetch(NULL,"HMAC",NULL);
    if(!mac)return 0;
    EVP_MAC_CTX *ctx=EVP_MAC_CTX_new(mac);EVP_MAC_free(mac);
    if(!ctx)return 0;
    char digest[]="SHA256";
    OSSL_PARAM params[]={OSSL_PARAM_construct_utf8_string(OSSL_MAC_PARAM_DIGEST,digest,0),OSSL_PARAM_construct_end()};
    size_t n=0;
    int ok=EVP_MAC_init(ctx,key,32,params)==1&&EVP_MAC_update(ctx,domain,sizeof(domain)-1)==1&&
        text(ctx,stream)&&number(ctx,o.tenant)&&number(ctx,o.actor)&&number(ctx,o.incarnation)&&number(ctx,o.issuer)&&
        number(ctx,t.gate_id)&&number(ctx,t.serial)&&text(ctx,e->operation_id)&&text(ctx,e->record_key)&&
        number(ctx,(uint64_t)e->version)&&EVP_MAC_update(ctx,e->request_digest,32)==1&&
        blob(ctx,e->payload,e->payload_length)&&number(ctx,(uint64_t)seq)&&EVP_MAC_final(ctx,tag,&n,32)==1&&n==32;
    EVP_MAC_CTX_free(ctx);
    if(!ok)OPENSSL_cleanse(tag,32);
    return ok;
}
atto_gate_status atto_gate_finish_authenticated(atto_sqlite_gate *g,atto_sqlite_owner o,
    atto_sqlite_ticket t,const char *stream,const uint8_t key[32],const atto_sqlite_outbox_event *e,
    int64_t seq,const uint8_t tag[32],atto_sqlite_status *out) {
    unsigned char expected[32];
    int valid=tag&&atto_receipt_tag(key,stream,o,t,e,seq,expected)&&CRYPTO_memcmp(expected,tag,32)==0;
    OPENSSL_cleanse(expected,sizeof(expected));
    return atto_gate_finish(g,o,t,valid?e:NULL,valid?seq:0,out);
}
