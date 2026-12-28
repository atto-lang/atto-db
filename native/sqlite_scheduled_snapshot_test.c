#define _POSIX_C_SOURCE 200809L
#include "sqlite_scheduled_snapshot.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
static const uint8_t digest[32]={1};
static atto_sqlite_result put(atto_sqlite_snapshot_driver*d,uint64_t t,const char*id,const char*k){return atto_snapshot_driver_put(d,t,id,digest,k,0,"a",1);}
static void progress(atto_sqlite_snapshot_driver*d,uint64_t c,uint64_t p){atto_snapshot_progress x;assert(atto_snapshot_driver_progress(d,&x)==ATTO_SQLITE_OK);assert(x.committed==c&&x.durable==p&&!x.uncertain);}
int main(void){
 char dir[]="/tmp/atto-scheduled-snapshot-XXXXXX";assert(mkdtemp(dir));char path[256];assert(snprintf(path,sizeof path,"%s/db",dir)>0);
 atto_sqlite_snapshot_policy p={.interval=10,.threshold=2,.retry_base=3,.retry_cap=8,.max_pages=128,.max_bytes=128*4096};
 atto_sqlite_snapshot_driver*d=NULL;
 assert(atto_snapshot_driver_open(path,p,0,&d)==ATTO_SQLITE_OK&&d);
 assert(atto_snapshot_driver_tick(d,0,0,128)==SNAP_CLEAN);
 assert(put(d,1,"a","a").status==ATTO_SQLITE_OK);
 assert(put(d,2,"a","a").status==ATTO_SQLITE_REPLAYED);progress(d,1,0);
 assert(atto_snapshot_driver_tick(d,10,0,128)==SNAP_NOT_DUE);
 assert(atto_snapshot_driver_tick(d,11,0,1)==SNAP_RETRY);progress(d,1,0);
 assert(atto_snapshot_driver_tick(d,12,1,128)==SNAP_BACKOFF);
 assert(atto_snapshot_driver_tick(d,14,0,128)==SNAP_PUBLISHED);progress(d,1,1);
 assert(put(d,15,"b","b").status==ATTO_SQLITE_OK);
 assert(put(d,16,"c","c").status==ATTO_SQLITE_OK);
 assert(atto_snapshot_driver_tick(d,16,0,128)==SNAP_PUBLISHED);progress(d,3,3);
 assert(put(d,17,"d","d").status==ATTO_SQLITE_OK);
 assert(atto_snapshot_driver_tick(d,16,1,128)==SNAP_INVALID);
 assert(atto_snapshot_driver_tick(d,UINT64_MAX,1,128)==SNAP_EXHAUSTED);
 atto_snapshot_driver_close(d);d=NULL;
 assert(atto_snapshot_driver_open(path,p,0,&d)==ATTO_SQLITE_OK);
 assert(put(d,1,"a","a").status==ATTO_SQLITE_REPLAYED);
 assert(put(d,2,"b","b").status==ATTO_SQLITE_REPLAYED);
 assert(put(d,3,"c","c").status==ATTO_SQLITE_REPLAYED);progress(d,0,0);
 assert(put(d,4,"d","d").status==ATTO_SQLITE_OK);progress(d,1,0);
 assert(atto_snapshot_driver_tick(d,4,1,128)==SNAP_PUBLISHED);progress(d,1,1);
 atto_snapshot_driver_close(d);
 assert(unlink(path)==0);assert(rmdir(dir)==0);
 puts("native scheduled snapshot: interval, threshold, backoff, replay, reopen and forced flush passed");
 return 0;
}
