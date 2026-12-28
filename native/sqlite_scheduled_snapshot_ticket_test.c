#define _POSIX_C_SOURCE 200809L
#include "sqlite_scheduled_snapshot.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#define UNIT (128ULL*4096)
static const atto_sqlite_snapshot_policy p={100,100,3,8,128,UNIT};
static int put(atto_snapshot_scheduler*s,uint64_t id,uint64_t t,const char*key){uint8_t dg[32]={0};return atto_snapshot_scheduler_put(s,id,t,key,dg,key,0,"x",1).status;}
static void wait_is(atto_snapshot_scheduler*s,uint64_t id,uint64_t k,uint64_t t,atto_snapshot_wait expect){atto_snapshot_wait w;assert(atto_snapshot_scheduler_wait(s,id,k,t,&w)==ATTO_SQLITE_OK&&w==expect);}
static void publish(atto_snapshot_scheduler*s,uint64_t t){atto_snapshot_turn r;for(int i=0;i<128;i++){assert(atto_snapshot_scheduler_turn(s,t,&r)==ATTO_SQLITE_OK);if(r.tick==SNAP_PUBLISHED)return;assert(r.tick==SNAP_COPYING);}assert(0);}
int main(void){
 char dir[]="/tmp/atto-ticket-XXXXXX";assert(mkdtemp(dir));char path[128];assert(snprintf(path,sizeof path,"%s/db",dir)>0);
 atto_snapshot_budget*b=NULL;atto_snapshot_scheduler*s=NULL;atto_sqlite_snapshot_driver*d=NULL;
 assert(atto_snapshot_budget_create(2*UNIT,&b)==ATTO_SQLITE_OK);
 assert(atto_snapshot_scheduler_create(1,1,0,&s)==ATTO_SQLITE_OK);
 assert(atto_snapshot_driver_open_dynamic(path,p,0,b,UNIT,&d)==ATTO_SQLITE_OK);
 uint64_t id=0,k=0,k2=0,due=0;assert(atto_snapshot_scheduler_attach(s,&d,&id)==ATTO_SQLITE_OK);
 assert(put(s,id,1,"a")==ATTO_SQLITE_OK);
 assert(atto_snapshot_scheduler_deadline(s,&due)==ATTO_SQLITE_OK&&due==101);
 assert(atto_snapshot_scheduler_request(s,id,1,20,&k)==ATTO_SQLITE_OK&&k);
 assert(atto_snapshot_scheduler_request(s,id,1,20,&k2)==ATTO_SQLITE_BACKPRESSURE&&!k2);
 assert(atto_snapshot_scheduler_deadline(s,&due)==ATTO_SQLITE_OK&&due==1);
 assert(atto_snapshot_scheduler_release_wait(s,id,k)==ATTO_SQLITE_BACKPRESSURE);
 atto_snapshot_turn r;assert(atto_snapshot_scheduler_turn(s,1,&r)==ATTO_SQLITE_OK&&r.tick==SNAP_COPYING);
 assert(put(s,id,2,"later")==ATTO_SQLITE_OK);
 wait_is(s,id,k,2,SNAP_WAIT_PENDING);publish(s,2);wait_is(s,id,k,2,SNAP_WAIT_DURABLE);
 assert(atto_snapshot_scheduler_release_wait(s,id,k)==ATTO_SQLITE_OK);
 assert(atto_snapshot_scheduler_request(s,id,3,5,&k2)==ATTO_SQLITE_OK&&k2>k);
 assert(atto_snapshot_scheduler_turn(s,3,&r)==ATTO_SQLITE_OK&&r.tick==SNAP_COPYING);
 assert(atto_snapshot_scheduler_cancel(s,id,3)==SNAP_RETRY);
 assert(atto_snapshot_scheduler_deadline(s,&due)==ATTO_SQLITE_OK&&due==5);
 wait_is(s,id,k2,5,SNAP_WAIT_EXPIRED);assert(atto_snapshot_scheduler_release_wait(s,id,k2)==ATTO_SQLITE_OK);
 assert(atto_snapshot_scheduler_request(s,id,5,20,&k)==ATTO_SQLITE_OK&&k>k2);
 assert(atto_snapshot_scheduler_turn(s,5,&r)==ATTO_SQLITE_NOT_FOUND);
 assert(atto_snapshot_scheduler_cancel_wait(s,id,k,5)==ATTO_SQLITE_OK);
 wait_is(s,id,k,5,SNAP_WAIT_CANCELLED);
 assert(atto_snapshot_scheduler_release_wait(s,id,k)==ATTO_SQLITE_OK);
 assert(atto_snapshot_scheduler_request(s,id,6,20,&k2)==ATTO_SQLITE_OK);
 publish(s,6);wait_is(s,id,k2,20,SNAP_WAIT_DURABLE);
 assert(atto_snapshot_scheduler_drain(s,id,20)==ATTO_SQLITE_OK);
 assert(atto_snapshot_scheduler_finish(s,id)==ATTO_SQLITE_BACKPRESSURE);
 assert(atto_snapshot_scheduler_release_wait(s,id,k2)==ATTO_SQLITE_OK);
 assert(atto_snapshot_scheduler_finish(s,id)==ATTO_SQLITE_OK);
 assert(atto_snapshot_driver_open_dynamic(path,p,20,b,UNIT,&d)==ATTO_SQLITE_OK);
 uint64_t fresh=0;assert(atto_snapshot_scheduler_attach(s,&d,&fresh)==ATTO_SQLITE_OK&&fresh!=id);
 assert(put(s,fresh,20,"a")==ATTO_SQLITE_REPLAYED&&put(s,fresh,20,"later")==ATTO_SQLITE_REPLAYED);
 assert(atto_snapshot_scheduler_request(s,fresh,20,21,&k)==ATTO_SQLITE_OK);
 wait_is(s,fresh,k,21,SNAP_WAIT_DURABLE);
 atto_snapshot_wait w;assert(atto_snapshot_scheduler_wait(s,id,k,21,&w)==ATTO_SQLITE_INVALID);
 atto_snapshot_scheduler_destroy(s);assert(atto_snapshot_budget_destroy(&b)==ATTO_SQLITE_OK);
 assert(unlink(path)==0&&rmdir(dir)==0);puts("durability tickets: captured cut, early wake, retry, expiry, cancel, release and reopen passed");
}
