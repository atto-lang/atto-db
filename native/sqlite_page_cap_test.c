#include "sqlite_page_cap.h"
#include <assert.h>
#include <stdlib.h>
static void exec_ok(sqlite3 *db,const char *s){assert(sqlite3_exec(db,s,NULL,NULL,NULL)==SQLITE_OK);}
static sqlite3_int64 scalar(sqlite3 *db,const char *s){sqlite3_int64 v=-1;assert(atto_page_scalar(db,s,&v)==SQLITE_OK);return v;}
static sqlite3 *open_mem(int size){sqlite3 *db=NULL;assert(sqlite3_open(":memory:",&db)==SQLITE_OK);char sql[80];snprintf(sql,sizeof sql,"PRAGMA page_size=%d",size);exec_ok(db,sql);exec_ok(db,"CREATE TABLE t(k INTEGER PRIMARY KEY,v BLOB)");return db;}
int main(void){
 unsigned cases=0;
 for(int size=512;size<=4096;size*=2)for(int extra=1;extra<=16;extra++){
  sqlite3 *s=open_mem(size);int initial=(int)scalar(s,"PRAGMA page_count");int cap=initial+extra;
  assert(atto_page_cap(s,cap)==SQLITE_OK);
  assert(atto_page_cap(s,initial-1)==SQLITE_FULL);
  assert(scalar(s,"PRAGMA max_page_count")==cap);
  exec_ok(s,"BEGIN; INSERT INTO t VALUES(1,zeroblob(0))");
  assert(atto_page_cap(s,cap+1)==SQLITE_MISUSE);
  assert(sqlite3_exec(s,"INSERT INTO t VALUES(2,zeroblob(1048576))",NULL,NULL,NULL)==SQLITE_FULL);
  assert(sqlite3_get_autocommit(s));assert(scalar(s,"SELECT count(*) FROM t")==0);
  assert(scalar(s,"PRAGMA page_count")<=cap);
  exec_ok(s,"INSERT INTO t VALUES(3,zeroblob(0))");
  assert(scalar(s,"SELECT count(*) FROM t")==1);
  sqlite3 *src=open_mem(size);exec_ok(src,"INSERT INTO t VALUES(5,zeroblob(1048576))");
  sqlite3_backup *b=sqlite3_backup_init(s,"main",src,"main");assert(b);
  assert(sqlite3_backup_step(b,-1)==SQLITE_FULL);assert(sqlite3_backup_finish(b)==SQLITE_FULL);
  assert(scalar(s,"SELECT k FROM t")==3);assert(scalar(s,"PRAGMA page_count")<=cap);
  assert(sqlite3_close(src)==SQLITE_OK);assert(sqlite3_close(s)==SQLITE_OK);cases++;
 }
 printf("SQLite %s: %u cap/rollback/backup cases passed\n",sqlite3_libversion(),cases);return 0;
}
