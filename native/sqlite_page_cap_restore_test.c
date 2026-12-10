#define _POSIX_C_SOURCE 200809L
#include "sqlite_local_store.h"
#include <sqlite3.h>
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
static void sql(sqlite3*d,const char*q){assert(sqlite3_exec(d,q,NULL,NULL,NULL)==SQLITE_OK);}
static int scalar(sqlite3*d,const char*q){
 sqlite3_stmt*s=NULL;assert(sqlite3_prepare_v2(d,q,-1,&s,NULL)==SQLITE_OK);
 assert(sqlite3_step(s)==SQLITE_ROW);int n=sqlite3_column_int(s,0);
 assert(sqlite3_finalize(s)==SQLITE_OK);return n;
}
int main(void){
 unsigned cases=0;unsigned char digest[32]={9};
 for(int size=512;size<=65536;size*=2){
  char path[]="/tmp/atto-limited-restore-XXXXXX";int fd=mkstemp(path);assert(fd>=0);assert(close(fd)==0);
  sqlite3*raw=NULL;assert(sqlite3_open(path,&raw)==SQLITE_OK);
  char q[80];snprintf(q,sizeof q,"PRAGMA page_size=%d",size);sql(raw,q);
  sql(raw,"VACUUM");assert(scalar(raw,"PRAGMA page_size")==size);assert(sqlite3_close(raw)==SQLITE_OK);
  atto_sqlite_store*disk=NULL;assert(atto_sqlite_open(path,&disk)==ATTO_SQLITE_OK);
  char data[8192];memset(data,42,sizeof data);
  atto_sqlite_result r=atto_sqlite_put(disk,"op",digest,"k",0,data,sizeof data);assert(r.status==ATTO_SQLITE_OK);
  assert(sqlite3_open(path,&raw)==SQLITE_OK);int pages=scalar(raw,"PRAGMA page_count");
  assert(pages>1);assert(sqlite3_close(raw)==SQLITE_OK);
  uint64_t bytes=(uint64_t)size*(uint64_t)pages;
  atto_sqlite_store*m=NULL;
  assert(atto_sqlite_restore_memory_limited(disk,pages-1,bytes,&m)==ATTO_SQLITE_BACKPRESSURE&&m==NULL);
  assert(atto_sqlite_restore_memory_limited(disk,pages,bytes-1,&m)==ATTO_SQLITE_BACKPRESSURE&&m==NULL);
  assert(atto_sqlite_restore_memory_limited(disk,pages,0,&m)==ATTO_SQLITE_INVALID&&m==NULL);
  assert(atto_sqlite_restore_memory_limited(disk,pages,bytes,&m)==ATTO_SQLITE_OK&&m);
  int64_t version=0;void*p=NULL;size_t len=0;
  assert(atto_sqlite_get(m,"k",&version,&p,&len)==ATTO_SQLITE_OK&&version==1&&len==sizeof data&&!memcmp(p,data,len));atto_sqlite_free(p);
  assert(atto_sqlite_put(m,"op",digest,"k",0,data,sizeof data).status==ATTO_SQLITE_REPLAYED);
  size_t large=(size_t)size*(size_t)(pages+8);void*big=calloc(1,large);assert(big);
  assert(atto_sqlite_put(m,"too-big",digest,"overflow",0,big,large).status==ATTO_SQLITE_BACKPRESSURE);
  free(big);assert(atto_sqlite_get(m,"overflow",&version,&p,&len)==ATTO_SQLITE_NOT_FOUND);
  assert(atto_sqlite_put(m,"op",digest,"k",0,data,sizeof data).status==ATTO_SQLITE_REPLAYED);
  atto_sqlite_close(m);m=NULL;
  assert(atto_sqlite_restore_memory_limited(disk,pages+8,bytes+(uint64_t)8*size,&m)==ATTO_SQLITE_OK&&m);
  assert(atto_sqlite_put(m,"new",digest,"n",0,"x",1).status==ATTO_SQLITE_OK);
  atto_sqlite_close(m);m=NULL;
  assert(atto_sqlite_claim_owner(disk,1,2,3,4,5)==ATTO_SQLITE_OK);
  assert(atto_sqlite_restore_memory_limited(disk,pages+8,UINT64_MAX,&m)==ATTO_SQLITE_FENCED&&m==NULL);
  atto_sqlite_close(disk);assert(unlink(path)==0);cases++;
 }
 printf("bounded restore: %u page geometries, rejection/replay/rollback/fence passed; SQLite %s\n",cases,sqlite3_libversion());return 0;
}
