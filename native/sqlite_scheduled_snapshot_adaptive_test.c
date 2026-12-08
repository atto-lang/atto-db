#define _POSIX_C_SOURCE 200809L
#include "sqlite_scheduled_snapshot.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#define UNIT (128ULL*4096)
static const atto_sqlite_snapshot_policy p={10,2,3,8,128,UNIT};
static int put(atto_sqlite_snapshot_driver*d,uint64_t t,const char*id){uint8_t dg[32]={0};return atto_snapshot_driver_put(d,t,id,dg,id,0,"x",1).status;}
static void usage(atto_snapshot_budget*b,uint64_t expected){uint64_t n=0;assert(atto_snapshot_budget_usage(b,&n)==ATTO_SQLITE_OK&&n==expected);}
static void finish(atto_sqlite_snapshot_driver*d,uint64_t t,int pages,uint64_t bytes){int n=0;atto_snapshot_tick r;do{assert(++n<=128);r=atto_snapshot_driver_tick_adaptive(d,t,1,pages,bytes);}while(r==SNAP_COPYING);assert(r==SNAP_PUBLISHED);}
int main(void){
 unsigned cases=0;
 for(int pages=1;pages<=4;pages++)for(int headroom=0;headroom<=1;headroom++){
  char a[]="/tmp/atto-adaptive-a-XXXXXX",z[]="/tmp/atto-adaptive-b-XXXXXX";assert(mkdtemp(a)&&mkdtemp(z));
  char pa[128],pz[128];assert(snprintf(pa,sizeof pa,"%s/db",a)>0&&snprintf(pz,sizeof pz,"%s/db",z)>0);
  atto_snapshot_budget*b=NULL;assert(atto_snapshot_budget_create((2+headroom)*UNIT,&b)==ATTO_SQLITE_OK);
  atto_sqlite_snapshot_driver*x=NULL,*y=NULL;
  assert(atto_snapshot_driver_open_dynamic(pa,p,0,b,UNIT,&x)==ATTO_SQLITE_OK);
  assert(atto_snapshot_driver_open_dynamic(pz,p,0,b,UNIT,&y)==ATTO_SQLITE_OK);usage(b,2*UNIT);
  assert(put(x,1,"a")==ATTO_SQLITE_OK&&put(y,1,"b")==ATTO_SQLITE_OK);
  assert(atto_snapshot_driver_tick_adaptive(x,1,1,pages,UNIT)==SNAP_COPYING);
  usage(b,(2+headroom)*UNIT);
  assert(put(x,2,"later")== (headroom?ATTO_SQLITE_OK:ATTO_SQLITE_BACKPRESSURE));
  /* Both with and without initial headroom, y must fall back. */
  assert(atto_snapshot_driver_tick_adaptive(y,2,1,pages,UNIT)==SNAP_COPYING);
  assert(put(y,2,"blocked")==ATTO_SQLITE_BACKPRESSURE);
  assert(atto_snapshot_driver_cancel_copy(y,2)==SNAP_RETRY);
  assert(atto_snapshot_driver_tick_adaptive(y,4,1,pages,UNIT)==SNAP_BACKOFF);
  finish(x,2,pages,UNIT);usage(b,2*UNIT);
  assert(atto_snapshot_driver_begin_shutdown(y,5)==ATTO_SQLITE_BACKPRESSURE);
  assert(atto_snapshot_driver_tick_adaptive(y,5,0,pages,UNIT)==SNAP_COPYING);
  usage(b,2*UNIT);finish(y,5,pages,UNIT);
  assert(atto_snapshot_driver_finish_shutdown(&y)==ATTO_SQLITE_OK&&!y);usage(b,UNIT);
  /* A too-small clone budget also falls back rather than retry forever. */
  assert(put(x,6,"new")==ATTO_SQLITE_OK);
  assert(atto_snapshot_driver_tick_adaptive(x,6,1,pages,1)==SNAP_COPYING);usage(b,UNIT);
  assert(put(x,6,"blocked")==ATTO_SQLITE_BACKPRESSURE);
  finish(x,6,pages,1);atto_snapshot_driver_close(x);x=NULL;usage(b,0);
  assert(atto_snapshot_driver_open_dynamic(pa,p,0,b,UNIT,&x)==ATTO_SQLITE_OK);
  assert(put(x,1,"a")==ATTO_SQLITE_REPLAYED&&put(x,1,"new")==ATTO_SQLITE_REPLAYED);
  if(headroom)assert(put(x,1,"later")==ATTO_SQLITE_REPLAYED);
  atto_snapshot_driver_close(x);x=NULL;
  assert(atto_snapshot_driver_open_dynamic(pz,p,0,b,UNIT,&y)==ATTO_SQLITE_OK);
  assert(put(y,1,"b")==ATTO_SQLITE_REPLAYED);atto_snapshot_driver_close(y);
  usage(b,0);assert(atto_snapshot_budget_destroy(&b)==ATTO_SQLITE_OK&&!b);
  assert(unlink(pa)==0&&unlink(pz)==0&&rmdir(a)==0&&rmdir(z)==0);cases++;
 }
 printf("adaptive capture: %u full-pool/headroom/clone-denial/drain/reopen scenarios passed\n",cases);
}
