#define _POSIX_C_SOURCE 200809L
#include "sqlite_receipt_auth.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
static uint8_t key[32],wrong_key[32],digest[32]={9};
static const atto_sqlite_owner owner={1,2,3,4};
static void vector(void){
    const uint8_t expected[32]={0x6b,0x23,0x3a,0x8b,0xaa,0xe9,0x34,0x73,0xc9,0xf3,0x1e,0x2d,0x92,0xf5,0x8e,0x3e,0x6f,0xa3,0xcd,0xda,0xff,0x4f,0xee,0x02,0x0c,0x78,0x2e,0x9c,0x3c,0x7b,0xb0,0x92};
    atto_sqlite_outbox_event e={.operation_id="op",.record_key="key",.version=1,.payload="abc",.payload_length=3};
    memcpy(e.request_digest,digest,32);uint8_t tag[32];
    assert(atto_receipt_tag(key,"stream-a",owner,(atto_sqlite_ticket){5,6},&e,17,tag));assert(!memcmp(tag,expected,32));
    assert(!atto_receipt_tag(key,"",owner,(atto_sqlite_ticket){5,6},&e,17,tag));
    for(size_t i=0;i<32;i++)assert(!tag[i]);
}
int main(void){
    for(unsigned i=0;i<32;i++){key[i]=(uint8_t)i;wrong_key[i]=(uint8_t)(i+1);}vector();
    char path[]="/tmp/atto-receipt-XXXXXX";int fd=mkstemp(path);assert(fd>=0);close(fd);
    atto_sqlite_gate *g=NULL;atto_sqlite_result put;atto_sqlite_status ack;atto_sqlite_ticket t,old={0,0};
    atto_sqlite_outbox_event e;uint8_t tag[32],previous[32];
    assert(atto_gate_open(owner,5,path,&g)==GATE_OK);
    assert(atto_gate_put(g,owner,"op",digest,"key",0,"abc",3,2,10,&put)==GATE_OK&&put.status==ATTO_SQLITE_OK);
    for(int defect=0;defect<13;defect++){
        assert(atto_gate_begin(g,owner,3,&t,&e)==GATE_OK);
        assert(atto_receipt_tag(key,"stream-a",owner,t,&e,17,tag));
        atto_sqlite_outbox_event altered=e;atto_sqlite_owner signer=owner;const char *stream="stream-a";const uint8_t *verifykey=key;
        int64_t seq=17;const uint8_t *provided=tag;
        switch(defect){
            case 0:tag[0]^=1;break;
            case 1:stream="stream-b";break;
            case 2:verifykey=wrong_key;break;
            case 3:seq++;break;
            case 4:altered.operation_id="different";break;
            case 5:altered.record_key="different";break;
            case 6:altered.version++;break;
            case 7:altered.request_digest[0]^=1;break;
            case 8:altered.payload="xyz";break;
            case 9:provided=previous;break;
            case 10:signer.incarnation++;assert(atto_receipt_tag(key,stream,signer,t,&e,seq,tag));break;
            case 11:provided=NULL;break;
            case 12:/* Even validly authenticated different operation cannot settle retained head. */
                altered.payload="xyz";assert(atto_receipt_tag(key,stream,owner,t,&altered,seq,tag));break;
        }
        if(old.serial){assert(atto_gate_finish_authenticated(g,owner,old,"stream-a",key,&e,17,tag,&ack)==GATE_STALE);}
        assert(atto_gate_finish_authenticated(g,owner,t,stream,verifykey,&altered,seq,provided,&ack)==GATE_INVALID&&ack==ATTO_SQLITE_INVALID);
        assert(atto_receipt_tag(key,"stream-a",owner,t,&e,17,previous));old=t;
        atto_sqlite_free_outbox_event(&e);
    }
    assert(atto_gate_begin(g,owner,3,&t,&e)==GATE_OK);assert(atto_receipt_tag(key,"stream-a",owner,t,&e,17,tag));
    assert(atto_gate_cancel(g,owner,t)==GATE_OK);
    assert(atto_gate_finish_authenticated(g,owner,t,"stream-a",key,&e,17,tag,&ack)==GATE_CANCELLED);
    atto_sqlite_free_outbox_event(&e);
    assert(atto_gate_begin(g,owner,3,&t,&e)==GATE_OK);assert(atto_receipt_tag(key,"stream-a",owner,t,&e,17,tag));
    assert(atto_gate_finish_authenticated(g,owner,t,"stream-a",key,&e,17,tag,&ack)==GATE_OK&&ack==ATTO_SQLITE_OK);
    atto_sqlite_free_outbox_event(&e);
    assert(atto_gate_begin(g,owner,3,&t,&e)==GATE_IDLE);
    assert(atto_gate_retire(g,owner)==GATE_OK);assert(atto_gate_destroy(&g,owner)==GATE_OK);unlink(path);
    puts("PASS authenticated receipt: fixed HMAC vector, 13 tamper/replay controls, cancellation, actual SQLite settlement");return 0;
}
