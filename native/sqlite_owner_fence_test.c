#define _POSIX_C_SOURCE 200809L
#include "sqlite_owned_gate.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <time.h>

static const uint8_t digest[32]={1};
static const atto_sqlite_owner a={1,2,3,4},b={1,2,4,5};
static void close_gate(atto_sqlite_gate **g,atto_sqlite_owner o){
 assert(atto_gate_retire(*g,o)==GATE_OK);assert(atto_gate_destroy(g,o)==GATE_OK);
}
static void init(char *path,atto_sqlite_gate **g,atto_sqlite_ticket *t,atto_sqlite_outbox_event *e){
 int fd=mkstemp(path);assert(fd>=0);close(fd);
 assert(atto_gate_open(a,10,path,g)==GATE_OK);
 atto_sqlite_result put;
 assert(atto_gate_put(*g,a,"op",digest,"key",0,"abc",3,4,16,&put)==GATE_OK&&put.status==ATTO_SQLITE_OK);
 assert(atto_gate_begin(*g,a,3,t,e)==GATE_OK);
}
static void sequential(void){
 char path[]="/tmp/atto-fence-seq-XXXXXX";
 atto_sqlite_gate *old=NULL,*current=NULL,*bad=NULL;
 atto_sqlite_ticket t,u;atto_sqlite_outbox_event e={0},f={0};atto_sqlite_status ack;
 init(path,&old,&t,&e);
 assert(atto_gate_open(a,12,path,&bad)==GATE_STALE&&bad==NULL);
 assert(atto_gate_open((atto_sqlite_owner){9,2,999,5},12,path,&bad)==GATE_STALE&&bad==NULL);
 assert(atto_gate_open((atto_sqlite_owner){1,9,999,5},12,path,&bad)==GATE_STALE&&bad==NULL);
 assert(atto_gate_open((atto_sqlite_owner){1,2,UINT64_MAX,5},12,path,&bad)==GATE_INVALID&&bad==NULL);
 assert(atto_gate_open(b,11,path,&current)==GATE_OK);
 assert(atto_gate_finish(old,a,t,&e,7,&ack)==GATE_STALE&&ack==ATTO_SQLITE_FENCED);
 atto_sqlite_free_outbox_event(&e);
 assert(atto_gate_begin(old,a,3,&u,&f)==GATE_STALE);
 atto_sqlite_result put;
 assert(atto_gate_put(old,a,"stale",digest,"key",1,"z",1,4,16,&put)==GATE_STALE&&put.status==ATTO_SQLITE_FENCED);
 atto_sqlite_store *raw=NULL;
 assert(atto_sqlite_open(path,&raw)==ATTO_SQLITE_OK);
 assert(atto_sqlite_put(raw,"bypass",digest,"key",1,"z",1).status==ATTO_SQLITE_FENCED);
 assert(atto_sqlite_ack_outbox(raw,"op",digest)==ATTO_SQLITE_FENCED);
 assert(atto_sqlite_next_durable_outbox(raw,&f,3)==ATTO_SQLITE_FENCED);
 assert(atto_sqlite_install_snapshot(raw,1,NULL,0)==ATTO_SQLITE_FENCED);
 assert(atto_sqlite_apply_remote(raw,1,"remote",digest,"key",1,"z",1).status==ATTO_SQLITE_FENCED);
 atto_sqlite_store *mem=NULL;assert(atto_sqlite_open_memory(&mem)==ATTO_SQLITE_OK);
 assert(atto_sqlite_snapshot_to_disk(mem,raw,1000)==ATTO_SQLITE_FENCED);
 atto_sqlite_close(mem);atto_sqlite_close(raw);
 assert(atto_gate_begin(current,b,3,&u,&f)==GATE_OK);
 assert(atto_gate_finish(current,b,u,&f,7,&ack)==GATE_OK&&ack==ATTO_SQLITE_OK);
 atto_sqlite_free_outbox_event(&f);close_gate(&old,a);close_gate(&current,b);
 assert(atto_gate_open(b,99,path,&bad)==GATE_STALE&&bad==NULL);
 atto_sqlite_owner newer={1,2,5,6};assert(atto_gate_open(newer,13,path,&current)==GATE_OK);
 assert(atto_gate_begin(current,newer,3,&u,&f)==GATE_IDLE);close_gate(&current,newer);unlink(path);
}
struct race {pthread_barrier_t barrier;atto_sqlite_gate *old;atto_sqlite_ticket t;atto_sqlite_outbox_event e;atto_gate_status status;atto_sqlite_status ack;int delay;};
static void pause_short(void){struct timespec t={0,2000000};nanosleep(&t,NULL);}
static void wait_barrier(pthread_barrier_t *p){int rc=pthread_barrier_wait(p);assert(rc==0||rc==PTHREAD_BARRIER_SERIAL_THREAD);}
static void *finish_old(void *p){struct race *r=p;wait_barrier(&r->barrier);if(r->delay)pause_short();r->status=atto_gate_finish(r->old,a,r->t,&r->e,7,&r->ack);return NULL;}
int main(void){
 sequential();unsigned before=0,after=0;
 for(unsigned i=0;i<64;i++){
  char path[]="/tmp/atto-fence-race-XXXXXX";struct race r={0};atto_sqlite_store *current=NULL;
  init(path,&r.old,&r.t,&r.e);assert(atto_sqlite_open(path,&current)==ATTO_SQLITE_OK);r.delay=i%2;assert(pthread_barrier_init(&r.barrier,NULL,2)==0);
  pthread_t thread;assert(pthread_create(&thread,NULL,finish_old,&r)==0);
  wait_barrier(&r.barrier);if(!r.delay)pause_short();assert(atto_sqlite_claim_owner(current,b.tenant,b.actor,b.incarnation,b.issuer,11)==ATTO_SQLITE_OK);
  assert(pthread_join(thread,NULL)==0);assert(pthread_barrier_destroy(&r.barrier)==0);
  atto_sqlite_outbox_event f={0};
  atto_sqlite_status pending=atto_sqlite_next_durable_outbox(current,&f,3);
  if(r.status==GATE_OK){assert(r.ack==ATTO_SQLITE_OK&&pending==ATTO_SQLITE_NOT_FOUND);before++;}
  else {assert(r.status==GATE_STALE&&r.ack==ATTO_SQLITE_FENCED&&pending==ATTO_SQLITE_OK);after++;
   assert(atto_sqlite_ack_durable_head(current,&f,7)==ATTO_SQLITE_OK);atto_sqlite_free_outbox_event(&f);}
  assert(atto_sqlite_next_durable_outbox(current,&f,3)==ATTO_SQLITE_NOT_FOUND);
  atto_sqlite_free_outbox_event(&r.e);close_gate(&r.old,a);atto_sqlite_close(current);unlink(path);
 }
 printf("PASS owner fence: 64 actual claim/ACK races (%u ACK-first, %u claim-first), stale/raw bypass rejected\n",before,after);return 0;
}
