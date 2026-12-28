#define _POSIX_C_SOURCE 200809L
#include "sqlite_scheduled_snapshot.h"
#include <assert.h>
#include <stdlib.h>
#include <stdio.h>
#include <unistd.h>
#include <sys/wait.h>
#include <signal.h>
static const atto_sqlite_snapshot_policy p={10,2,3,8,128,128*4096};
static int put(atto_sqlite_snapshot_driver*d,uint64_t now,const char*id){uint8_t digest[32]={0};return atto_snapshot_driver_put(d,now,id,digest,id,0,"x",1).status;}
static void state(atto_sqlite_snapshot_driver*d,uint64_t c,uint64_t durable){atto_snapshot_progress s;assert(atto_snapshot_driver_progress(d,&s)==ATTO_SQLITE_OK);assert(s.committed==c&&s.durable==durable&&!s.uncertain);}
static int finish(atto_sqlite_snapshot_driver*d,uint64_t t,int pages){int n=0;atto_snapshot_tick s;do{assert(++n<=128);s=atto_snapshot_driver_tick_incremental(d,t,1,pages);}while(s==SNAP_COPYING);assert(s==SNAP_PUBLISHED);return n;}
int main(void){
 char dir[]="/tmp/atto-copy-XXXXXX";assert(mkdtemp(dir));char path[512];assert(snprintf(path,sizeof path,"%s/db",dir)>0);
 unsigned batches=0;
 for(int pages=1;pages<=4;pages++){
  atto_sqlite_snapshot_driver*d=NULL;assert(atto_snapshot_driver_open_exclusive(path,p,0,&d)==ATTO_SQLITE_OK);
  assert(put(d,1,"base")==ATTO_SQLITE_OK);assert(atto_snapshot_driver_tick(d,1,1,128)==SNAP_PUBLISHED);
  assert(put(d,2,"candidate")==ATTO_SQLITE_OK);
  assert(atto_snapshot_driver_tick_incremental(d,2,1,pages)==SNAP_COPYING);
  assert(put(d,2,"blocked")==ATTO_SQLITE_BACKPRESSURE);
  assert(atto_snapshot_driver_tick(d,2,1,128)==SNAP_COPYING);
  state(d,2,1);
  assert(atto_snapshot_driver_cancel_copy(d,2)==SNAP_RETRY);
  state(d,2,1);
  assert(atto_snapshot_driver_tick_incremental(d,4,1,pages)==SNAP_BACKOFF);
  atto_snapshot_driver_close(d);d=NULL;
  assert(atto_snapshot_driver_open_exclusive(path,p,0,&d)==ATTO_SQLITE_OK);
  assert(put(d,1,"base")==ATTO_SQLITE_REPLAYED);
  assert(put(d,1,"candidate")==ATTO_SQLITE_OK);
  assert(atto_snapshot_driver_begin_shutdown(d,1)==ATTO_SQLITE_BACKPRESSURE);
  assert(atto_snapshot_driver_finish_shutdown(&d)==ATTO_SQLITE_BACKPRESSURE);
  batches+=(unsigned)finish(d,1,pages);state(d,1,1);
  assert(atto_snapshot_driver_finish_shutdown(&d)==ATTO_SQLITE_OK&&!d);
  assert(atto_snapshot_driver_open_exclusive(path,p,0,&d)==ATTO_SQLITE_OK);
  assert(put(d,1,"candidate")==ATTO_SQLITE_REPLAYED);
  assert(put(d,1,"blocked")==ATTO_SQLITE_OK);
  atto_snapshot_driver_close(d);assert(unlink(path)==0);
 }
 /* Independent process dies with a real unfinished SQLite backup. */
 atto_sqlite_snapshot_driver*d=NULL;assert(atto_snapshot_driver_open_exclusive(path,p,0,&d)==ATTO_SQLITE_OK);
 assert(put(d,1,"base")==ATTO_SQLITE_OK);assert(atto_snapshot_driver_tick(d,1,1,128)==SNAP_PUBLISHED);atto_snapshot_driver_close(d);
 int ready[2];assert(pipe(ready)==0);pid_t pid=fork();assert(pid>=0);
 if(pid==0){close(ready[0]);atto_sqlite_snapshot_driver*x=NULL;if(atto_snapshot_driver_open_exclusive(path,p,0,&x)!=ATTO_SQLITE_OK||put(x,1,"crash")!=ATTO_SQLITE_OK||atto_snapshot_driver_tick_incremental(x,1,1,1)!=SNAP_COPYING)_exit(20);if(write(ready[1],"x",1)!=1)_exit(21);for(;;)pause();}
 close(ready[1]);char ch;assert(read(ready[0],&ch,1)==1&&ch=='x');close(ready[0]);assert(kill(pid,SIGKILL)==0);int status;assert(waitpid(pid,&status,0)==pid&&WIFSIGNALED(status));
 d=NULL;assert(atto_snapshot_driver_open_exclusive(path,p,0,&d)==ATTO_SQLITE_OK);
 assert(put(d,1,"base")==ATTO_SQLITE_REPLAYED);assert(put(d,1,"crash")==ATTO_SQLITE_OK);
 atto_snapshot_driver_close(d);assert(unlink(path)==0);assert(rmdir(dir)==0);
 printf("incremental copy: 4 page batch sizes, %u completion batches, cancellation and process-death rollback passed\n",batches);
}
