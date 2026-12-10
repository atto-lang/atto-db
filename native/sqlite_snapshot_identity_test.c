#define _POSIX_C_SOURCE 200809L
#include "sqlite_local_store.h"
#include <assert.h>
#include <sqlite3.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
static void sql(const char *path,const char *statement){
 sqlite3 *db=NULL;assert(sqlite3_open(path,&db)==SQLITE_OK);
 assert(sqlite3_exec(db,statement,NULL,NULL,NULL)==SQLITE_OK);assert(sqlite3_close(db)==SQLITE_OK);
}
static void check(atto_sqlite_store *s,int64_t cursor,const char *key,const char *payload){
 int64_t c=-1,v=0;void *b=NULL;size_t n=0;
 assert(atto_sqlite_get_remote_cursor(s,&c)==ATTO_SQLITE_OK&&c==cursor);
 if(payload){assert(atto_sqlite_get_remote(s,key,&v,&b,&n)==ATTO_SQLITE_OK);assert(n==strlen(payload)&&(!n||!memcmp(b,payload,n)));atto_sqlite_free(b);}
 else assert(atto_sqlite_get_remote(s,key,&v,&b,&n)==ATTO_SQLITE_NOT_FOUND);
}
int main(void){
 char path[]="/tmp/atto-snapshot-identity-XXXXXX";int fd=mkstemp(path);assert(fd>=0);close(fd);
 atto_sqlite_store *s=NULL,*next=NULL;uint8_t digest[32]={1};
 assert(atto_sqlite_open(path,&s)==ATTO_SQLITE_OK);
 assert(atto_sqlite_install_snapshot_bounded(s,0,NULL,0,0,0)==ATTO_SQLITE_REPLAYED);
 assert(atto_sqlite_claim_owner(s,1,2,1,1,1)==ATTO_SQLITE_OK);
 assert(atto_sqlite_apply_remote(s,1,"id",digest,"a",1,"A",1).status==ATTO_SQLITE_OK);
 assert(atto_sqlite_apply_remote(s,2,"id2",digest,"b",1,NULL,0).status==ATTO_SQLITE_OK);
 atto_sqlite_snapshot_row equal[]={{"b",1,NULL,0},{"a",1,"A",1}},bad[]={{"b",1,NULL,0},{"a",1,"X",1}},dup[]={{"a",1,"A",1},{"a",1,"A",1}},higher[]={{"a",2,"B",1}};
 assert(atto_sqlite_install_snapshot_bounded(s,2,equal,2,2,3)==ATTO_SQLITE_REPLAYED);
 assert(atto_sqlite_install_snapshot_bounded(s,2,bad,2,2,3)==ATTO_SQLITE_ID_COLLISION);
 assert(atto_sqlite_install_snapshot_bounded(s,2,equal,1,2,3)==ATTO_SQLITE_ID_COLLISION);
 assert(atto_sqlite_install_snapshot_bounded(s,3,dup,2,2,4)==ATTO_SQLITE_INVALID);
 assert(atto_sqlite_install_snapshot_bounded(s,3,equal,2,1,3)==ATTO_SQLITE_BACKPRESSURE);
 assert(atto_sqlite_install_snapshot_bounded(s,3,equal,2,2,2)==ATTO_SQLITE_BACKPRESSURE);
 assert(atto_sqlite_install_snapshot(s,1,NULL,0)==ATTO_SQLITE_GAP);
 check(s,2,"a","A");check(s,2,"b","");
 assert(atto_sqlite_apply_remote(s,1,"id",digest,"a",1,"A",1).status==ATTO_SQLITE_REPLAYED);
 sql(path,"CREATE TRIGGER reject_snapshot BEFORE UPDATE ON sync_meta BEGIN SELECT RAISE(ABORT,'injected'); END;");
 assert(atto_sqlite_install_snapshot_bounded(s,3,higher,1,1,2)==ATTO_SQLITE_ERROR);
 check(s,2,"a","A");check(s,2,"b","");
 assert(atto_sqlite_apply_remote(s,1,"id",digest,"a",1,"A",1).status==ATTO_SQLITE_REPLAYED);
 sql(path,"DROP TRIGGER reject_snapshot");
 assert(atto_sqlite_open(path,&next)==ATTO_SQLITE_OK);
 assert(atto_sqlite_claim_owner(next,1,2,2,2,2)==ATTO_SQLITE_OK);
 assert(atto_sqlite_install_snapshot_bounded(s,3,higher,1,1,2)==ATTO_SQLITE_FENCED);
 assert(atto_sqlite_install_snapshot_bounded(next,3,higher,1,1,2)==ATTO_SQLITE_OK);
 check(next,3,"a","B");check(next,3,"b",NULL);
 assert(atto_sqlite_apply_remote(next,1,"id",digest,"a",1,"A",1).status==ATTO_SQLITE_GAP);
 atto_sqlite_close(s);atto_sqlite_close(next);
 assert(atto_sqlite_open(path,&s)==ATTO_SQLITE_OK);assert(atto_sqlite_claim_owner(s,1,2,3,3,3)==ATTO_SQLITE_OK);
 assert(atto_sqlite_install_snapshot_bounded(s,3,higher,1,1,2)==ATTO_SQLITE_REPLAYED);
 assert(atto_sqlite_install_snapshot_bounded(s,3,NULL,0,0,0)==ATTO_SQLITE_ID_COLLISION);
 check(s,3,"a","B");atto_sqlite_close(s);unlink(path);
 puts("PASS bounded snapshot identity, byte/row limits, rollback, owner takeover, replay after reopen");return 0;
}
