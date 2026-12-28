#define _POSIX_C_SOURCE 200809L
#include "sqlite_scheduled_snapshot.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#define UNIT (128ULL*4096)
static const atto_sqlite_snapshot_policy p={10,1,3,8,128,UNIT};
static int put(atto_snapshot_scheduler*s,uint64_t id,uint64_t t,const char*key){uint8_t dg[32]={0};return atto_snapshot_scheduler_put(s,id,t,key,dg,key,0,"x",1).status;}
static void use(atto_snapshot_budget*b,uint64_t expected){uint64_t n=0;assert(atto_snapshot_budget_usage(b,&n)==ATTO_SQLITE_OK&&n==expected);}
int main(void){
 char dirs[3][80],paths[3][128];uint64_t id[3],due=0;
 atto_snapshot_budget*b=NULL;assert(atto_snapshot_budget_create_headroom(4*UNIT,UNIT,&b)==ATTO_SQLITE_OK);
 atto_snapshot_scheduler*s=NULL;assert(atto_snapshot_scheduler_create(0,1,0,&s)==ATTO_SQLITE_INVALID&&!s);
 assert(atto_snapshot_scheduler_create(3,1,0,&s)==ATTO_SQLITE_OK);
 for(int i=0;i<3;i++){assert(snprintf(dirs[i],sizeof dirs[i],"/tmp/atto-fair-%d-XXXXXX",i)>0);assert(mkdtemp(dirs[i]));assert(snprintf(paths[i],sizeof paths[i],"%s/db",dirs[i])>0);
  atto_sqlite_snapshot_driver*d=NULL;assert(atto_snapshot_driver_open_dynamic(paths[i],p,0,b,UNIT,&d)==ATTO_SQLITE_OK);
  assert(atto_snapshot_scheduler_attach(s,&d,&id[i])==ATTO_SQLITE_OK&&!d&&id[i]==(uint64_t)i+1);}
 use(b,3*UNIT);assert(atto_snapshot_scheduler_deadline(s,&due)==ATTO_SQLITE_NOT_FOUND);
 for(int i=0;i<3;i++)assert(put(s,id[i],1,"a")==ATTO_SQLITE_OK);
 assert(atto_snapshot_scheduler_deadline(s,&due)==ATTO_SQLITE_OK&&due==1);
 atto_snapshot_turn r;
 for(int i=0;i<3;i++){assert(atto_snapshot_scheduler_turn(s,1,&r)==ATTO_SQLITE_OK&&r.id==id[i]&&r.tick==SNAP_COPYING);}
 use(b,4*UNIT);
 assert(put(s,id[0],1,"later")==ATTO_SQLITE_OK);
 assert(put(s,id[1],1,"blocked")==ATTO_SQLITE_BACKPRESSURE);
 assert(atto_snapshot_scheduler_cancel(s,id[1],1)==SNAP_RETRY);
 assert(atto_snapshot_scheduler_turn(s,1,&r)==ATTO_SQLITE_OK&&r.id==id[0]);
 assert(atto_snapshot_scheduler_turn(s,1,&r)==ATTO_SQLITE_OK&&r.id==id[2]);
 assert(atto_snapshot_scheduler_turn(s,0,&r)==ATTO_SQLITE_INVALID);
 for(int i=0;i<3;i++)assert(atto_snapshot_scheduler_drain(s,id[i],2)==ATTO_SQLITE_BACKPRESSURE);
 assert(atto_snapshot_scheduler_finish(s,id[1])==ATTO_SQLITE_BACKPRESSURE);
 int finished[3]={0};int total=0;for(int k=0;k<512&&total<3;k++){
  atto_sqlite_status z=atto_snapshot_scheduler_turn(s,4,&r);
  assert(z==ATTO_SQLITE_OK||z==ATTO_SQLITE_NOT_FOUND);
  for(int i=0;i<3;i++)if(!finished[i]){z=atto_snapshot_scheduler_finish(s,id[i]);if(z==ATTO_SQLITE_OK){finished[i]=1;total++;}else assert(z==ATTO_SQLITE_BACKPRESSURE);}
 }
 assert(total==3);use(b,0);
 atto_sqlite_snapshot_driver*d=NULL;assert(atto_snapshot_driver_open_dynamic(paths[0],p,4,b,UNIT,&d)==ATTO_SQLITE_OK);
 uint64_t fresh=0;assert(atto_snapshot_scheduler_attach(s,&d,&fresh)==ATTO_SQLITE_OK&&!d&&fresh>id[2]);
 assert(put(s,id[0],4,"stale")==ATTO_SQLITE_INVALID);
 assert(put(s,fresh,4,"a")==ATTO_SQLITE_REPLAYED&&put(s,fresh,4,"later")==ATTO_SQLITE_REPLAYED);
 assert(atto_snapshot_scheduler_abort(s,id[0])==ATTO_SQLITE_INVALID);
 assert(atto_snapshot_scheduler_abort(s,fresh)==ATTO_SQLITE_OK);
 atto_snapshot_scheduler_destroy(s);use(b,0);assert(atto_snapshot_budget_destroy(&b)==ATTO_SQLITE_OK&&!b);
 for(int i=0;i<3;i++){assert(unlink(paths[i])==0);assert(rmdir(dirs[i])==0);}
 puts("round robin: 3 drivers, protected headroom, retry skip, drain, stale ID and durable reopen passed");
}
