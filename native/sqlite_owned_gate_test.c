#define _POSIX_C_SOURCE 200809L
#include "sqlite_owned_gate.h"
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <unistd.h>
int main(void){
    char path[]="/tmp/atto-owned-XXXXXX";int fd=mkstemp(path);assert(fd>=0);close(fd);
    atto_sqlite_owner o={1,2,3,4},other={1,2,3,5},next={1,2,4,6};
    atto_sqlite_gate *g=NULL;atto_sqlite_result put;atto_sqlite_status ack;
    atto_sqlite_ticket a,b,c,d;atto_sqlite_outbox_event e={0},f={0};const uint8_t digest[32]={1};
    assert(atto_gate_open(o,11,path,&g)==GATE_OK);
    assert(atto_gate_put(g,other,"op",digest,"key",0,"abc",3,2,8,&put)==GATE_FOREIGN);
    assert(atto_gate_put(g,o,"op",digest,"key",0,"abc",3,2,8,&put)==GATE_OK&&put.status==ATTO_SQLITE_OK);
    assert(atto_gate_begin(g,other,3,&a,&e)==GATE_FOREIGN);
    assert(atto_gate_begin(g,o,2,&a,&e)==GATE_PRESSURE);
    assert(atto_gate_begin(g,o,3,&a,&e)==GATE_OK);
    assert(atto_gate_cancel(g,other,a)==GATE_FOREIGN);
    assert(atto_gate_cancel(g,o,a)==GATE_OK);
    assert(atto_gate_begin(g,o,3,&b,&f)==GATE_BUSY);
    assert(atto_gate_finish(g,o,a,&e,1,&ack)==GATE_CANCELLED);
    atto_sqlite_free_outbox_event(&e);
    assert(atto_gate_begin(g,o,3,&b,&e)==GATE_OK&&b.serial!=a.serial);
    assert(atto_gate_finish(g,o,a,&e,1,&ack)==GATE_STALE);
    assert(atto_gate_finish(g,other,b,&e,1,&ack)==GATE_FOREIGN);
    ((char*)e.payload)[0]='z';assert(atto_gate_finish(g,o,b,&e,1,&ack)==GATE_INVALID);
    atto_sqlite_free_outbox_event(&e);
    assert(atto_gate_begin(g,o,3,&c,&e)==GATE_OK&&!memcmp(e.payload,"abc",3));
    assert(atto_gate_retire(g,o)==GATE_OK);
    assert(atto_gate_begin(g,o,3,&d,&f)==GATE_RETIRED);
    assert(atto_gate_destroy(&g,o)==GATE_BUSY);
    assert(atto_gate_finish(g,o,c,&e,1,&ack)==GATE_CANCELLED);
    atto_sqlite_free_outbox_event(&e);
    assert(atto_gate_destroy(&g,o)==GATE_OK&&g==NULL);
    assert(atto_gate_open(next,12,path,&g)==GATE_OK);
    assert(atto_gate_begin(g,next,3,&d,&e)==GATE_OK);
    assert(atto_gate_finish(g,next,c,&e,1,&ack)==GATE_STALE);
    assert(atto_gate_finish(g,o,d,&e,1,&ack)==GATE_FOREIGN);
    assert(atto_gate_finish(g,next,d,&e,1,&ack)==GATE_OK&&ack==ATTO_SQLITE_OK);
    atto_sqlite_free_outbox_event(&e);
    assert(atto_gate_begin(g,next,3,&d,&e)==GATE_IDLE);
    assert(atto_gate_retire(g,next)==GATE_OK);
    assert(atto_gate_destroy(&g,next)==GATE_OK);unlink(path);
    puts("PASS native owner gate: foreign/stale denial, cancellation drain, mutation isolation, restart ACK");return 0;
}
