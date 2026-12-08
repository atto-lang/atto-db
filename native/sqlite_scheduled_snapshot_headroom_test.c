#define _POSIX_C_SOURCE 200809L
#include "sqlite_scheduled_snapshot.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#define UNIT (128ULL*4096)
#define N 8
static const atto_sqlite_snapshot_policy p={10,2,3,8,128,UNIT};
static atto_snapshot_budget*b;
static pthread_barrier_t ready,release;
static char dirs[N][80],paths[N][128];
static int results[N];
static void usage(uint64_t expected){uint64_t n=0;assert(atto_snapshot_budget_usage(b,&n)==ATTO_SQLITE_OK&&n==expected);}
static void barrier(pthread_barrier_t*x){int r=pthread_barrier_wait(x);assert(r==0||r==PTHREAD_BARRIER_SERIAL_THREAD);}
static void*worker(void*arg){int i=*(int*)arg;atto_sqlite_snapshot_driver*d=NULL;
 results[i]=atto_snapshot_driver_open_dynamic(paths[i],p,0,b,UNIT,&d);
 assert((results[i]==ATTO_SQLITE_OK&&d)||(results[i]==ATTO_SQLITE_BACKPRESSURE&&!d));
 barrier(&ready);barrier(&release);atto_snapshot_driver_close(d);return NULL;}
int main(void){
 assert(atto_snapshot_budget_create_headroom(UNIT,UNIT,&b)==ATTO_SQLITE_INVALID&&!b);
 assert(atto_snapshot_budget_create_headroom(3*UNIT,UNIT,&b)==ATTO_SQLITE_OK);
 for(int i=0;i<N;i++){assert(snprintf(dirs[i],sizeof dirs[i],"/tmp/atto-headroom-%d-XXXXXX",i)>0);assert(mkdtemp(dirs[i]));assert(snprintf(paths[i],sizeof paths[i],"%s/db",dirs[i])>0);}
 pthread_t th[N];int ids[N];
 for(int round=0;round<16;round++){
  assert(pthread_barrier_init(&ready,NULL,N+1)==0&&pthread_barrier_init(&release,NULL,N+1)==0);
  for(int i=0;i<N;i++){ids[i]=i;assert(pthread_create(&th[i],NULL,worker,&ids[i])==0);}
  barrier(&ready);int count=0;for(int i=0;i<N;i++)count+=results[i]==ATTO_SQLITE_OK;assert(count==2);usage(2*UNIT);
  barrier(&release);for(int i=0;i<N;i++)assert(pthread_join(th[i],NULL)==0);
  assert(pthread_barrier_destroy(&ready)==0&&pthread_barrier_destroy(&release)==0);usage(0);
 }
 atto_sqlite_snapshot_driver*x=NULL,*y=NULL,*z=NULL;
 assert(atto_snapshot_driver_open_dynamic("bad",p,0,b,UNIT,&x)==ATTO_SQLITE_INVALID&&!x);usage(0);
 assert(atto_snapshot_driver_open_dynamic(paths[0],p,0,b,UNIT,&x)==ATTO_SQLITE_OK);
 assert(atto_snapshot_driver_open_dynamic(paths[1],p,0,b,UNIT,&y)==ATTO_SQLITE_OK);usage(2*UNIT);
 assert(atto_snapshot_driver_open_dynamic(paths[2],p,0,b,UNIT,&z)==ATTO_SQLITE_BACKPRESSURE&&!z);usage(2*UNIT);
 uint8_t dg[32]={0};assert(atto_snapshot_driver_put(x,1,"a",dg,"a",0,"x",1).status==ATTO_SQLITE_OK);
 assert(atto_snapshot_driver_tick_adaptive(x,1,1,1,UNIT)==SNAP_COPYING);usage(3*UNIT);
 assert(atto_snapshot_driver_put(x,1,"b",dg,"b",0,"x",1).status==ATTO_SQLITE_OK);
 atto_snapshot_driver_close(y);usage(2*UNIT);
 /* Fixed two-unit open passes persistent ceiling but fails total ceiling.
  * A one-unit dynamic open immediately afterwards must succeed. */
 atto_sqlite_snapshot_driver_close(x);usage(0);
 assert(atto_snapshot_driver_open_budgeted(paths[0],p,0,b,UNIT,&x)==ATTO_SQLITE_OK);usage(2*UNIT);
 assert(atto_snapshot_driver_open_dynamic(paths[1],p,0,b,UNIT,&y)==ATTO_SQLITE_BACKPRESSURE&&!y);
 atto_snapshot_driver_close(x);usage(0);
 assert(atto_snapshot_budget_destroy(&b)==ATTO_SQLITE_OK&&!b);
 /* Exercise second-stage failure: live cap 3 units; active extra 2 units. */
 assert(atto_snapshot_budget_create_headroom(4*UNIT,UNIT,&b)==ATTO_SQLITE_OK);
 assert(atto_snapshot_driver_open_dynamic(paths[0],p,0,b,2*UNIT,&x)==ATTO_SQLITE_OK);
 assert(atto_snapshot_driver_put(x,1,"c",dg,"c",0,"x",1).status==ATTO_SQLITE_OK);
 assert(atto_snapshot_driver_tick_isolated(x,1,1,1,2*UNIT)==SNAP_COPYING);usage(3*UNIT);
 assert(atto_snapshot_driver_open_budgeted(paths[1],p,0,b,UNIT,&y)==ATTO_SQLITE_BACKPRESSURE&&!y);
 assert(atto_snapshot_driver_open_dynamic(paths[1],p,0,b,UNIT,&y)==ATTO_SQLITE_OK);usage(4*UNIT);
 atto_snapshot_driver_close(y);atto_snapshot_driver_close(x);usage(0);
 assert(atto_snapshot_budget_destroy(&b)==ATTO_SQLITE_OK&&!b);
 for(int i=0;i<N;i++){if(access(paths[i],F_OK)==0)assert(unlink(paths[i])==0);assert(rmdir(dirs[i])==0);}
 puts("emergency headroom: 16 x 8 competing opens, exactly 2 admitted; capture admission, fixed ceiling and second-stage refund passed");
}
