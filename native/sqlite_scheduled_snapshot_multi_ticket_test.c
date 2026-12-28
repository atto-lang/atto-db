#define _POSIX_C_SOURCE 200809L
#include "sqlite_scheduled_snapshot.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#define UNIT (128ULL*4096)
static const atto_sqlite_snapshot_policy p={100,100,3,8,128,UNIT};
static int put(atto_snapshot_scheduler*s,uint64_t id,uint64_t t,const char*key){uint8_t dg[32]={0};return atto_snapshot_scheduler_put(s,id,t,key,dg,key,0,"x",1).status;}
static uint64_t req(atto_snapshot_scheduler*s,uint64_t id,uint64_t now,uint64_t end){uint64_t k=0;assert(atto_snapshot_scheduler_request(s,id,now,end,&k)==ATTO_SQLITE_OK&&k);return k;}
static void wait_is(atto_snapshot_scheduler*s,uint64_t id,uint64_t k,uint64_t t,atto_snapshot_wait expect){atto_snapshot_wait w;assert(atto_snapshot_scheduler_wait(s,id,k,t,&w)==ATTO_SQLITE_OK&&w==expect);}
static void publish(atto_snapshot_scheduler*s,uint64_t t){atto_snapshot_turn r;for(int i=0;i<128;i++){assert(atto_snapshot_scheduler_turn(s,t,&r)==ATTO_SQLITE_OK);if(r.tick==SNAP_PUBLISHED)return;assert(r.tick==SNAP_COPYING);}assert(0);}
int main(void){
 char dir[]="/tmp/atto-multi-ticket-XXXXXX";assert(mkdtemp(dir));char path[128];assert(snprintf(path,sizeof path,"%s/db",dir)>0);
 atto_snapshot_budget*b=NULL;atto_snapshot_scheduler*s=NULL;atto_sqlite_snapshot_driver*d=NULL;
 assert(atto_snapshot_budget_create(2*UNIT,&b)==ATTO_SQLITE_OK);
 assert(atto_snapshot_scheduler_create_with_tickets(1,0,1,0,&s)==ATTO_SQLITE_INVALID&&!s);
 assert(atto_snapshot_scheduler_create_with_tickets(1,9,1,0,&s)==ATTO_SQLITE_INVALID&&!s);
 assert(atto_snapshot_scheduler_create_with_tickets(1,8,1,0,&s)==ATTO_SQLITE_OK);
 assert(atto_snapshot_driver_open_dynamic(path,p,0,b,UNIT,&d)==ATTO_SQLITE_OK);
 uint64_t id=0,ks[8],out=0;assert(atto_snapshot_scheduler_attach(s,&d,&id)==ATTO_SQLITE_OK&&!d);
 assert(put(s,id,1,"a")==ATTO_SQLITE_OK);
 ks[0]=req(s,id,1,20);ks[1]=req(s,id,1,2);ks[2]=req(s,id,1,20);
 atto_snapshot_turn r;assert(atto_snapshot_scheduler_turn(s,1,&r)==ATTO_SQLITE_OK&&r.tick==SNAP_COPYING);
 assert(put(s,id,1,"b")==ATTO_SQLITE_OK);
 for(int i=3;i<8;i++)ks[i]=req(s,id,1,20);
 assert(atto_snapshot_scheduler_request(s,id,1,20,&out)==ATTO_SQLITE_BACKPRESSURE&&!out);
 assert(atto_snapshot_scheduler_cancel_wait(s,id,ks[2],1)==ATTO_SQLITE_OK);
 publish(s,2);wait_is(s,id,ks[0],2,SNAP_WAIT_DURABLE);wait_is(s,id,ks[1],2,SNAP_WAIT_EXPIRED);wait_is(s,id,ks[2],2,SNAP_WAIT_CANCELLED);
 for(int i=3;i<8;i++)wait_is(s,id,ks[i],2,SNAP_WAIT_PENDING);
 assert(atto_snapshot_scheduler_request(s,id,2,20,&out)==ATTO_SQLITE_BACKPRESSURE&&!out);
 assert(atto_snapshot_scheduler_release_wait(s,id,ks[1])==ATTO_SQLITE_OK);
 uint64_t fresh=req(s,id,2,20);assert(fresh>ks[7]);
 atto_snapshot_wait w;assert(atto_snapshot_scheduler_wait(s,id,ks[1],2,&w)==ATTO_SQLITE_INVALID);
 assert(atto_snapshot_scheduler_release_wait(s,id,ks[3])==ATTO_SQLITE_BACKPRESSURE);
 publish(s,3);
 for(int i=3;i<8;i++)wait_is(s,id,ks[i],3,SNAP_WAIT_DURABLE);
 wait_is(s,id,fresh,3,SNAP_WAIT_DURABLE);wait_is(s,id,ks[2],3,SNAP_WAIT_CANCELLED);
 assert(atto_snapshot_scheduler_drain(s,id,3)==ATTO_SQLITE_OK);
 assert(atto_snapshot_scheduler_finish(s,id)==ATTO_SQLITE_BACKPRESSURE);
 for(int i=0;i<8;i++)if(i!=1)assert(atto_snapshot_scheduler_release_wait(s,id,ks[i])==ATTO_SQLITE_OK);
 assert(atto_snapshot_scheduler_release_wait(s,id,fresh)==ATTO_SQLITE_OK);
 assert(atto_snapshot_scheduler_finish(s,id)==ATTO_SQLITE_OK);
 assert(atto_snapshot_driver_open_dynamic(path,p,3,b,UNIT,&d)==ATTO_SQLITE_OK);
 uint64_t id2=0;assert(atto_snapshot_scheduler_attach(s,&d,&id2)==ATTO_SQLITE_OK&&id2!=id);
 assert(put(s,id2,3,"a")==ATTO_SQLITE_REPLAYED&&put(s,id2,3,"b")==ATTO_SQLITE_REPLAYED);
 assert(atto_snapshot_scheduler_wait(s,id2,fresh,3,&w)==ATTO_SQLITE_INVALID);
 atto_snapshot_scheduler_destroy(s);assert(atto_snapshot_budget_destroy(&b)==ATTO_SQLITE_OK);
 assert(unlink(path)==0&&rmdir(dir)==0);puts("multi tickets: eight retained waits, two distinct cuts, independent expiry/cancel, capacity reuse, drain and replay passed");
}
