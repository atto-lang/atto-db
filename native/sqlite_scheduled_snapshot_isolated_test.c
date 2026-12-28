#define _POSIX_C_SOURCE 200809L
#include "sqlite_scheduled_snapshot.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
static const atto_sqlite_snapshot_policy p={10,2,3,8,128,128*4096};
static int put(atto_sqlite_snapshot_driver*d,uint64_t t,const char*id){uint8_t digest[32]={0};return atto_snapshot_driver_put(d,t,id,digest,id,0,"x",1).status;}
static void state(atto_sqlite_snapshot_driver*d,uint64_t c,uint64_t durable){atto_snapshot_progress s;assert(atto_snapshot_driver_progress(d,&s)==ATTO_SQLITE_OK&&s.committed==c&&s.durable==durable&&!s.uncertain);}
static void finish(atto_sqlite_snapshot_driver*d,uint64_t t,int pages){int n=0;atto_snapshot_tick s;do{assert(++n<=128);s=atto_snapshot_driver_tick_isolated(d,t,1,pages,p.max_bytes);}while(s==SNAP_COPYING);assert(s==SNAP_PUBLISHED);}
int main(void){
 char dir[]="/tmp/atto-isolated-XXXXXX";assert(mkdtemp(dir));char path[512];assert(snprintf(path,sizeof path,"%s/db",dir)>0);
 unsigned cases=0;
 for(int pages=1;pages<=4;pages++)for(int cancel=0;cancel<=1;cancel++){
  atto_sqlite_snapshot_driver*d=NULL;assert(atto_snapshot_driver_open_exclusive(path,p,0,&d)==ATTO_SQLITE_OK);
  assert(put(d,1,"base")==ATTO_SQLITE_OK);assert(atto_snapshot_driver_tick(d,1,1,128)==SNAP_PUBLISHED);
  assert(put(d,2,"captured")==ATTO_SQLITE_OK);
  assert(atto_snapshot_driver_tick_isolated(d,2,1,pages,1)==SNAP_RETRY);
  assert(atto_snapshot_driver_tick_isolated(d,4,1,pages,p.max_bytes)==SNAP_BACKOFF);
  assert(atto_snapshot_driver_tick_isolated(d,5,1,pages,p.max_bytes)==SNAP_COPYING);
  assert(atto_snapshot_driver_tick_incremental(d,5,1,pages)==SNAP_INVALID);
  assert(put(d,6,"later")==ATTO_SQLITE_OK);assert(put(d,6,"later")==ATTO_SQLITE_REPLAYED);
  state(d,3,1);
  if(cancel){assert(atto_snapshot_driver_cancel_copy(d,6)==SNAP_RETRY);state(d,3,1);}
  else{finish(d,6,pages);state(d,3,2);}
  atto_snapshot_driver_close(d);d=NULL;
  assert(atto_snapshot_driver_open_exclusive(path,p,0,&d)==ATTO_SQLITE_OK);
  assert(put(d,1,"base")==ATTO_SQLITE_REPLAYED);
  assert(put(d,1,"captured")== (cancel?ATTO_SQLITE_OK:ATTO_SQLITE_REPLAYED));
  assert(put(d,1,"later")==ATTO_SQLITE_OK);
  assert(atto_snapshot_driver_begin_shutdown(d,1)==ATTO_SQLITE_BACKPRESSURE);
  assert(atto_snapshot_driver_finish_shutdown(&d)==ATTO_SQLITE_BACKPRESSURE);
  finish(d,1,pages);assert(atto_snapshot_driver_finish_shutdown(&d)==ATTO_SQLITE_OK&&!d);
  assert(atto_snapshot_driver_open_exclusive(path,p,0,&d)==ATTO_SQLITE_OK);
  assert(put(d,1,"later")==ATTO_SQLITE_REPLAYED);
  atto_snapshot_driver_close(d);assert(unlink(path)==0);cases++;
 }
 printf("isolated capture: %u interleaved mutation/cancel/publish/reopen cases passed\n",cases);
}
