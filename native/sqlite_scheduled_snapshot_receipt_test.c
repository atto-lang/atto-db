#define _POSIX_C_SOURCE 200809L
#include "sqlite_scheduled_snapshot.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#define UNIT (128ULL*4096)
static const atto_sqlite_snapshot_policy p={100,100,3,8,128,UNIT};
static uint64_t req(atto_snapshot_scheduler*s,uint64_t id,uint64_t t,uint64_t end){uint64_t k=0;assert(atto_snapshot_scheduler_request(s,id,t,end,&k)==ATTO_SQLITE_OK&&k);return k;}
static int put(atto_snapshot_scheduler*s,uint64_t id,uint64_t t,const char*key){uint8_t d[32]={0};return atto_snapshot_scheduler_put(s,id,t,key,d,key,0,"x",1).status;}
int main(void){
 char dirs[2][80],paths[2][128];uint64_t id[2];
 atto_snapshot_budget*b=NULL;atto_snapshot_scheduler*s=NULL;
 assert(atto_snapshot_budget_create(3*UNIT,&b)==ATTO_SQLITE_OK);
 assert(atto_snapshot_scheduler_create_with_tickets(2,4,1,0,&s)==ATTO_SQLITE_OK);
 for(int i=0;i<2;i++){assert(snprintf(dirs[i],sizeof dirs[i],"/tmp/atto-receipt-%d-XXXXXX",i)>0);assert(mkdtemp(dirs[i]));assert(snprintf(paths[i],sizeof paths[i],"%s/db",dirs[i])>0);atto_sqlite_snapshot_driver*d=NULL;assert(atto_snapshot_driver_open_dynamic(paths[i],p,0,b,UNIT,&d)==ATTO_SQLITE_OK);assert(atto_snapshot_scheduler_attach(s,&d,&id[i])==ATTO_SQLITE_OK&&!d);}
 atto_snapshot_receipt r[64];size_t n=99;
 assert(atto_snapshot_scheduler_collect(s,0,r,0,&n)==ATTO_SQLITE_INVALID&&!n);
 assert(atto_snapshot_scheduler_collect(s,0,r,65,&n)==ATTO_SQLITE_INVALID&&!n);
 assert(atto_snapshot_scheduler_collect(s,0,r,64,&n)==ATTO_SQLITE_NOT_FOUND&&!n);
 uint64_t a=req(s,id[0],0,10),z=req(s,id[1],0,10);
 assert(put(s,id[0],1,"a")==ATTO_SQLITE_OK&&put(s,id[1],1,"b")==ATTO_SQLITE_OK);
 uint64_t x=req(s,id[0],1,2),y=req(s,id[1],1,10);
 assert(atto_snapshot_scheduler_cancel_wait(s,id[1],y,1)==ATTO_SQLITE_OK);
 assert(atto_snapshot_scheduler_collect(s,2,r,1,&n)==ATTO_SQLITE_OK&&n==1&&r[0].ticket==a&&r[0].target==0&&r[0].outcome==SNAP_WAIT_DURABLE);
 assert(atto_snapshot_scheduler_collect(s,2,r,1,&n)==ATTO_SQLITE_OK&&n==1&&r[0].ticket==x&&r[0].target==1&&r[0].outcome==SNAP_WAIT_EXPIRED);
 assert(atto_snapshot_scheduler_collect(s,2,r,1,&n)==ATTO_SQLITE_OK&&n==1&&r[0].ticket==z&&r[0].id==id[1]);
 assert(atto_snapshot_scheduler_collect(s,2,r,1,&n)==ATTO_SQLITE_OK&&n==1&&r[0].ticket==y&&r[0].outcome==SNAP_WAIT_CANCELLED);
 assert(atto_snapshot_scheduler_collect(s,2,r,64,&n)==ATTO_SQLITE_OK&&n==4&&r[0].ticket==a);
 for(size_t i=0;i<n;i++){for(size_t j=0;j<i;j++)assert(r[i].ticket!=r[j].ticket);assert(atto_snapshot_scheduler_release_wait(s,r[i].id,r[i].ticket)==ATTO_SQLITE_OK);}
 assert(atto_snapshot_scheduler_collect(s,2,r,64,&n)==ATTO_SQLITE_NOT_FOUND&&!n);
 uint64_t k=req(s,id[0],2,20);assert(atto_snapshot_scheduler_collect(s,2,r,64,&n)==ATTO_SQLITE_NOT_FOUND&&!n);
 atto_snapshot_turn turn;for(int i=0;i<128;i++){assert(atto_snapshot_scheduler_turn(s,2,&turn)==ATTO_SQLITE_OK);if(turn.tick==SNAP_PUBLISHED)break;assert(turn.tick==SNAP_COPYING);}
 assert(atto_snapshot_scheduler_collect(s,2,r,64,&n)==ATTO_SQLITE_OK&&n==1&&r[0].ticket==k&&r[0].target==1&&r[0].outcome==SNAP_WAIT_DURABLE);
 assert(atto_snapshot_scheduler_collect(s,1,r,64,&n)==ATTO_SQLITE_INVALID&&!n);
 assert(atto_snapshot_scheduler_release_wait(s,id[1],k)==ATTO_SQLITE_INVALID);
 assert(atto_snapshot_scheduler_release_wait(s,id[0],k)==ATTO_SQLITE_OK);
 assert(atto_snapshot_scheduler_collect(s,2,r,64,&n)==ATTO_SQLITE_NOT_FOUND&&!n);
 uint64_t abandoned=req(s,id[0],2,20);assert(abandoned>k);
 assert(atto_snapshot_scheduler_abort(s,id[0])==ATTO_SQLITE_OK);
 assert(atto_snapshot_scheduler_collect(s,2,r,64,&n)==ATTO_SQLITE_NOT_FOUND&&!n);
 atto_snapshot_scheduler_destroy(s);assert(atto_snapshot_budget_destroy(&b)==ATTO_SQLITE_OK&&!b);
 for(int i=0;i<2;i++){assert(unlink(paths[i])==0);assert(rmdir(dirs[i])==0);}
 puts("receipt collection: bounded batches, fair redelivery, independent outcomes, ack, abort and stale identity passed");
}
