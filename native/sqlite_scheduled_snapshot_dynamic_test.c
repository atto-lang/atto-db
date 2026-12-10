#define _POSIX_C_SOURCE 200809L
#include "sqlite_scheduled_snapshot.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#define UNIT (128ULL*4096)
static const atto_sqlite_snapshot_policy p={10,2,3,8,128,UNIT};
static atto_snapshot_budget*b;
static void usage(uint64_t expected){uint64_t n=0;assert(atto_snapshot_budget_usage(b,&n)==ATTO_SQLITE_OK&&n==expected);}
static void put(atto_sqlite_snapshot_driver*d,uint64_t t,const char*id){uint8_t dg[32]={0};assert(atto_snapshot_driver_put(d,t,id,dg,id,0,"x",1).status==ATTO_SQLITE_OK);}
static void flush(atto_sqlite_snapshot_driver*d,uint64_t t){int n=0;atto_snapshot_tick r;do{assert(++n<=128);r=atto_snapshot_driver_tick_isolated(d,t,1,1,UNIT);}while(r==SNAP_COPYING);assert(r==SNAP_PUBLISHED);}
int main(void){
 char a[]="/tmp/atto-dynamic-a-XXXXXX",z[]="/tmp/atto-dynamic-b-XXXXXX";assert(mkdtemp(a)&&mkdtemp(z));
 char pa[128],pz[128];assert(snprintf(pa,sizeof pa,"%s/db",a)>0&&snprintf(pz,sizeof pz,"%s/db",z)>0);
 assert(atto_snapshot_budget_create(3*UNIT,&b)==ATTO_SQLITE_OK);
 atto_sqlite_snapshot_driver*x=NULL,*y=NULL;
 assert(atto_snapshot_driver_open_dynamic(pa,p,0,b,UNIT,&x)==ATTO_SQLITE_OK);
 assert(atto_snapshot_driver_open_dynamic(pz,p,0,b,UNIT,&y)==ATTO_SQLITE_OK);usage(2*UNIT);
 put(x,1,"a");put(y,1,"b");
 assert(atto_snapshot_driver_tick_isolated(x,1,1,1,1)==SNAP_RETRY);usage(2*UNIT);
 assert(atto_snapshot_driver_tick_isolated(x,4,1,1,UNIT)==SNAP_COPYING);usage(3*UNIT);
 assert(atto_snapshot_driver_tick_isolated(x,4,1,1,UNIT-1)==SNAP_INVALID);usage(3*UNIT);
 assert(atto_snapshot_driver_tick_isolated(y,4,1,1,UNIT)==SNAP_RETRY);usage(3*UNIT);
 assert(atto_snapshot_driver_cancel_copy(x,4)==SNAP_RETRY);usage(2*UNIT);
 assert(atto_snapshot_driver_tick_isolated(y,6,1,1,UNIT)==SNAP_BACKOFF);
 assert(atto_snapshot_driver_tick_isolated(y,7,1,1,UNIT)==SNAP_COPYING);usage(3*UNIT);
 put(y,8,"later");flush(y,8);usage(2*UNIT);
 assert(atto_snapshot_driver_tick_isolated(x,9,1,1,UNIT)==SNAP_BACKOFF);
 assert(atto_snapshot_driver_tick_isolated(x,10,1,1,UNIT)==SNAP_COPYING);usage(3*UNIT);
 assert(atto_snapshot_driver_tick_isolated(x,UINT64_MAX,1,1,UNIT)==SNAP_EXHAUSTED);usage(2*UNIT);
 atto_snapshot_driver_close(x);usage(UNIT);
 assert(atto_snapshot_driver_tick_isolated(y,10,1,1,UNIT)==SNAP_COPYING);usage(2*UNIT);
 atto_snapshot_driver_close(y);usage(0);
 assert(atto_snapshot_budget_destroy(&b)==ATTO_SQLITE_OK&&!b);
 assert(unlink(pa)==0&&unlink(pz)==0&&rmdir(a)==0&&rmdir(z)==0);
 puts("dynamic capture: contention, failed clone refund, cancel, publication, exhaustion and close passed");
}
