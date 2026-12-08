#include "sqlite_owned_gate.h"
#include <stdlib.h>
#include <string.h>
struct atto_sqlite_gate {
    atto_sqlite_owner owner;
    uint64_t gate_id,next,flight;
    int retired,cancelled;
    atto_sqlite_store *store;
    atto_sqlite_outbox_event pending;
};
static int same_owner(atto_sqlite_owner a,atto_sqlite_owner b) {
    return a.tenant==b.tenant&&a.actor==b.actor&&a.incarnation==b.incarnation&&a.issuer==b.issuer;
}
static atto_gate_status check(atto_sqlite_gate *g,atto_sqlite_owner o) {
    if(!g)return GATE_INVALID;
    return same_owner(g->owner,o)?GATE_OK:GATE_FOREIGN;
}
static atto_gate_status live(atto_sqlite_gate *g,atto_sqlite_owner o) {
    atto_gate_status s=check(g,o);
    return s!=GATE_OK?s:g->retired?GATE_RETIRED:GATE_OK;
}
static atto_gate_status ticket(atto_sqlite_gate *g,atto_sqlite_owner o,atto_sqlite_ticket t) {
    atto_gate_status s=check(g,o);
    if(s!=GATE_OK)return s;
    return g->flight&&t.gate_id==g->gate_id&&t.serial==g->flight?GATE_OK:GATE_STALE;
}
static char *copystr(const char *s) {size_t n=strlen(s)+1;char *p=malloc(n);if(p)memcpy(p,s,n);return p;}
static int copy_event(atto_sqlite_outbox_event *dst,const atto_sqlite_outbox_event *src) {
    *dst=*src;
    dst->operation_id=copystr(src->operation_id);dst->record_key=copystr(src->record_key);
    dst->payload=malloc(src->payload_length?src->payload_length:1);
    if(!dst->operation_id||!dst->record_key||!dst->payload){atto_sqlite_free_outbox_event(dst);return 0;}
    if(src->payload_length)memcpy(dst->payload,src->payload,src->payload_length);
    return 1;
}
static int same_event(const atto_sqlite_outbox_event *a,const atto_sqlite_outbox_event *b) {
    return b&&b->operation_id&&b->record_key&&!strcmp(a->operation_id,b->operation_id)&&!strcmp(a->record_key,b->record_key)&&a->version==b->version&&!memcmp(a->request_digest,b->request_digest,32)&&a->payload_length==b->payload_length&&(!a->payload_length||(b->payload&&!memcmp(a->payload,b->payload,a->payload_length)));
}
atto_gate_status atto_gate_open(atto_sqlite_owner o,uint64_t id,const char *path,atto_sqlite_gate **out) {
    if(!out)return GATE_INVALID;
    *out=NULL;
    if(!o.tenant||!o.actor||!o.incarnation||!o.issuer||!id||!path||!*path)return GATE_INVALID;
    atto_sqlite_gate *g=calloc(1,sizeof(*g));if(!g)return GATE_STORE;
    if(atto_sqlite_open(path,&g->store)!=ATTO_SQLITE_OK){free(g);return GATE_STORE;}
    atto_sqlite_status claim=atto_sqlite_claim_owner(g->store,o.tenant,o.actor,o.incarnation,o.issuer,id);
    if(claim!=ATTO_SQLITE_OK){atto_sqlite_close(g->store);free(g);return claim==ATTO_SQLITE_FENCED?GATE_STALE:claim==ATTO_SQLITE_INVALID?GATE_INVALID:GATE_STORE;}
    g->owner=o;g->gate_id=id;g->next=1;*out=g;return GATE_OK;
}
atto_gate_status atto_gate_put(atto_sqlite_gate *g,atto_sqlite_owner o,const char *id,const uint8_t d[32],const char *key,int64_t v,const void *p,size_t n,int64_t count,int64_t bytes,atto_sqlite_result *out) {
    if(!out)return GATE_INVALID;
    *out=(atto_sqlite_result){ATTO_SQLITE_INVALID,0,0};
    atto_gate_status s=live(g,o);if(s!=GATE_OK)return s;
    *out=atto_sqlite_put_limited(g->store,id,d,key,v,p,n,count,bytes);return out->status==ATTO_SQLITE_FENCED?GATE_STALE:GATE_OK;
}
atto_gate_status atto_gate_begin(atto_sqlite_gate *g,atto_sqlite_owner o,size_t max,atto_sqlite_ticket *t,atto_sqlite_outbox_event *e) {
    if(!t||!e||!max)return GATE_INVALID;
    *t=(atto_sqlite_ticket){0,0};memset(e,0,sizeof(*e));
    atto_gate_status s=live(g,o);if(s!=GATE_OK)return s;
    if(g->flight)return GATE_BUSY;
    if(g->next==UINT64_MAX)return GATE_EXHAUSTED;
    atto_sqlite_status rc=atto_sqlite_next_durable_outbox(g->store,&g->pending,max);
    if(rc!=ATTO_SQLITE_OK)return rc==ATTO_SQLITE_NOT_FOUND?GATE_IDLE:rc==ATTO_SQLITE_BACKPRESSURE?GATE_PRESSURE:rc==ATTO_SQLITE_FENCED?GATE_STALE:GATE_STORE;
    if(!copy_event(e,&g->pending)){atto_sqlite_free_outbox_event(&g->pending);return GATE_STORE;}
    g->flight=g->next++;g->cancelled=0;*t=(atto_sqlite_ticket){g->gate_id,g->flight};return GATE_OK;
}
atto_gate_status atto_gate_cancel(atto_sqlite_gate *g,atto_sqlite_owner o,atto_sqlite_ticket t) {
    atto_gate_status s=ticket(g,o,t);if(s==GATE_OK)g->cancelled=1;return s;
}
atto_gate_status atto_gate_finish(atto_sqlite_gate *g,atto_sqlite_owner o,atto_sqlite_ticket t,const atto_sqlite_outbox_event *receipt,int64_t seq,atto_sqlite_status *out) {
    if(!out)return GATE_INVALID;
    *out=ATTO_SQLITE_INVALID;
    atto_gate_status s=ticket(g,o,t);if(s!=GATE_OK)return s;
    if(g->retired||g->cancelled)s=GATE_CANCELLED;
    else if(!same_event(&g->pending,receipt)||seq<=0)s=GATE_INVALID;
    else {*out=atto_sqlite_ack_durable_head(g->store,&g->pending,seq);s=*out==ATTO_SQLITE_FENCED?GATE_STALE:GATE_OK;}
    g->flight=0;atto_sqlite_free_outbox_event(&g->pending);return s;
}
atto_gate_status atto_gate_retire(atto_sqlite_gate *g,atto_sqlite_owner o) {
    atto_gate_status s=live(g,o);if(s!=GATE_OK)return s;
    g->retired=1;g->cancelled=1;return GATE_OK;
}
atto_gate_status atto_gate_destroy(atto_sqlite_gate **p,atto_sqlite_owner o) {
    if(!p)return GATE_INVALID;
    atto_sqlite_gate *g=*p;atto_gate_status s=check(g,o);if(s!=GATE_OK)return s;
    if(!g->retired||g->flight)return GATE_BUSY;
    atto_sqlite_close(g->store);free(g);*p=NULL;return GATE_OK;
}
