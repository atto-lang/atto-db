#define _POSIX_C_SOURCE 200809L
#include "sqlite_scheduled_snapshot.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#define N 8
#define UNIT (128ULL*4096)
static const atto_sqlite_snapshot_policy p={10,2,3,8,128,UNIT};
static atto_snapshot_budget*b;
static pthread_barrier_t ready,release;
static char dirs[N][80],paths[N][128];
static int results[N];
static void usage(uint64_t expected){uint64_t n=0;assert(atto_snapshot_budget_usage(b,&n)==ATTO_SQLITE_OK&&n==expected);}
static void barrier(pthread_barrier_t*x){int r=pthread_barrier_wait(x);assert(r==0||r==PTHREAD_BARRIER_SERIAL_THREAD);}
static void*worker(void*arg){
 int i=*(int*)arg;atto_sqlite_snapshot_driver*d=NULL;
 results[i]=atto_snapshot_driver_open_budgeted(paths[i],p,0,b,UNIT,&d);
 assert((results[i]==ATTO_SQLITE_OK&&d)||(results[i]==ATTO_SQLITE_BACKPRESSURE&&!d));
 barrier(&ready);barrier(&release);atto_snapshot_driver_close(d);return NULL;
}
int main(void){
 assert(atto_snapshot_budget_create(6*UNIT,&b)==ATTO_SQLITE_OK);
 for(int i=0;i<N;i++){assert(snprintf(dirs[i],sizeof dirs[i],"/tmp/atto-budget-%d-XXXXXX",i)>0);assert(mkdtemp(dirs[i]));assert(snprintf(paths[i],sizeof paths[i],"%s/db",dirs[i])>0);}
 pthread_t th[N];int ids[N];
 for(int round=0;round<16;round++){
  assert(pthread_barrier_init(&ready,NULL,N+1)==0);assert(pthread_barrier_init(&release,NULL,N+1)==0);
  for(int i=0;i<N;i++){ids[i]=i;assert(pthread_create(&th[i],NULL,worker,&ids[i])==0);}
  barrier(&ready);int count=0;for(int i=0;i<N;i++)count+=results[i]==ATTO_SQLITE_OK;assert(count==3);usage(6*UNIT);
  assert(atto_snapshot_budget_destroy(&b)==ATTO_SQLITE_BACKPRESSURE&&b);
  barrier(&release);for(int i=0;i<N;i++)assert(pthread_join(th[i],NULL)==0);
  assert(pthread_barrier_destroy(&ready)==0);assert(pthread_barrier_destroy(&release)==0);usage(0);
 }
 atto_sqlite_snapshot_driver*d=NULL,*other=NULL;
 assert(atto_snapshot_driver_open_budgeted("bad",p,0,b,UNIT,&d)==ATTO_SQLITE_INVALID&&!d);usage(0);
 assert(atto_snapshot_driver_open_budgeted(paths[0],p,0,b,UINT64_MAX,&d)==ATTO_SQLITE_INVALID&&!d);usage(0);
 assert(atto_snapshot_driver_open_budgeted(paths[0],p,0,b,UNIT,&d)==ATTO_SQLITE_OK);usage(2*UNIT);
 assert(atto_snapshot_driver_open_budgeted(paths[0],p,0,b,UNIT,&other)==ATTO_SQLITE_BACKPRESSURE&&!other);usage(2*UNIT);
 uint8_t digest[32]={0};assert(atto_snapshot_driver_put(d,1,"a",digest,"a",0,"x",1).status==ATTO_SQLITE_OK);
 assert(atto_snapshot_driver_tick_isolated(d,1,1,1,UNIT+1)==SNAP_INVALID);usage(2*UNIT);
 assert(atto_snapshot_driver_tick_isolated(d,1,1,1,UNIT)==SNAP_COPYING);usage(2*UNIT);
 assert(atto_snapshot_driver_cancel_copy(d,1)==SNAP_RETRY);usage(2*UNIT);
 assert(atto_snapshot_driver_begin_shutdown(d,1)==ATTO_SQLITE_BACKPRESSURE);
 assert(atto_snapshot_driver_finish_shutdown(&d)==ATTO_SQLITE_BACKPRESSURE&&d);usage(2*UNIT);
 assert(atto_snapshot_driver_tick(d,4,1,128)==SNAP_PUBLISHED);
 assert(atto_snapshot_driver_finish_shutdown(&d)==ATTO_SQLITE_OK&&!d);usage(0);
 assert(atto_snapshot_budget_destroy(&b)==ATTO_SQLITE_OK&&!b);
 for(int i=0;i<N;i++){if(access(paths[i],F_OK)==0)assert(unlink(paths[i])==0);assert(rmdir(dirs[i])==0);}
 puts("aggregate budget: 16 rounds x 8 competing opens, exactly 3 admitted per round; rollback, capture cap and drain release passed");
}
