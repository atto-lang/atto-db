#define _GNU_SOURCE
#include "sqlite_scheduled_snapshot.h"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <poll.h>
#include <sys/timerfd.h>
#include <time.h>
#include <unistd.h>
static uint64_t now_ms(void){struct timespec t;assert(clock_gettime(CLOCK_MONOTONIC,&t)==0);return (uint64_t)t.tv_sec*1000+(uint64_t)t.tv_nsec/1000000;}
static void wait_due(int fd,uint64_t due){
 struct itimerspec t={0};t.it_value.tv_sec=(time_t)(due/1000);t.it_value.tv_nsec=(long)(due%1000)*1000000;
 assert(timerfd_settime(fd,TFD_TIMER_ABSTIME,&t,NULL)==0);
 struct pollfd p={.fd=fd,.events=POLLIN};assert(poll(&p,1,3000)==1&&(p.revents&POLLIN));
 uint64_t n=0;assert(read(fd,&n,sizeof n)==sizeof n&&n>0);assert(now_ms()>=due);
}
static atto_sqlite_result put(atto_sqlite_snapshot_driver*d,uint64_t t,const char*id){const uint8_t digest[32]={0};return atto_snapshot_driver_put(d,t,id,digest,id,0,"x",1);}
int main(void){
 char dir[]="/tmp/atto-timer-XXXXXX";assert(mkdtemp(dir));char path[256];assert(snprintf(path,sizeof path,"%s/db",dir)>0);
 const atto_sqlite_snapshot_policy p={20,3,15,60,128,128*4096};
 atto_sqlite_snapshot_driver*d=NULL;uint64_t t=now_ms(),due=9;
 assert(atto_snapshot_driver_open(path,p,t,&d)==ATTO_SQLITE_OK);
 assert(atto_snapshot_driver_deadline(d,&due)==ATTO_SQLITE_NOT_FOUND&&due==0);
 assert(put(d,t,"a").status==ATTO_SQLITE_OK);
 assert(atto_snapshot_driver_deadline(d,&due)==ATTO_SQLITE_OK&&due==t+20);
 int fd=timerfd_create(CLOCK_MONOTONIC,TFD_CLOEXEC);assert(fd>=0);
 wait_due(fd,due);t=now_ms();assert(atto_snapshot_driver_tick(d,t,0,128)==SNAP_PUBLISHED);
 assert(atto_snapshot_driver_deadline(d,&due)==ATTO_SQLITE_NOT_FOUND);
 assert(put(d,t,"b").status==ATTO_SQLITE_OK);
 assert(atto_snapshot_driver_finish_shutdown(&d)==ATTO_SQLITE_INVALID&&d);
 assert(atto_snapshot_driver_begin_shutdown(d,t)==ATTO_SQLITE_BACKPRESSURE);
 assert(put(d,t,"c").status==ATTO_SQLITE_FENCED);
 assert(atto_snapshot_driver_finish_shutdown(&d)==ATTO_SQLITE_BACKPRESSURE&&d);
 assert(atto_snapshot_driver_deadline(d,&due)==ATTO_SQLITE_OK&&due==t);
 assert(atto_snapshot_driver_tick(d,t,0,1)==SNAP_RETRY);
 assert(atto_snapshot_driver_deadline(d,&due)==ATTO_SQLITE_OK&&due==t+15);
 assert(atto_snapshot_driver_tick(d,t,1,128)==SNAP_BACKOFF);
 wait_due(fd,due);t=now_ms();assert(atto_snapshot_driver_tick(d,t,0,128)==SNAP_PUBLISHED);
 assert(atto_snapshot_driver_finish_shutdown(&d)==ATTO_SQLITE_OK&&!d);
 assert(atto_snapshot_driver_open(path,p,t,&d)==ATTO_SQLITE_OK);
 assert(put(d,t,"a").status==ATTO_SQLITE_REPLAYED);assert(put(d,t,"b").status==ATTO_SQLITE_REPLAYED);
 assert(put(d,t,"c").status==ATTO_SQLITE_OK);
 assert(atto_snapshot_driver_begin_shutdown(d,t)==ATTO_SQLITE_BACKPRESSURE);
 assert(atto_snapshot_driver_tick(d,t,0,128)==SNAP_PUBLISHED);
 assert(atto_snapshot_driver_finish_shutdown(&d)==ATTO_SQLITE_OK&&!d);
 assert(close(fd)==0);assert(unlink(path)==0);assert(rmdir(dir)==0);
 puts("Linux timerfd: interval wake, retry wake, drain fencing and durable reopen passed");
}
