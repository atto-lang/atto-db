#ifndef ATTO_SQLITE_PAGE_CAP_H
#define ATTO_SQLITE_PAGE_CAP_H
#include <sqlite3.h>
#include <stdio.h>
/* Exclusive connection ownership, outside a transaction. Main database
 * page cap only: excludes journals, temp tables, caches and host allocations. */
static inline int atto_page_scalar(sqlite3 *db,const char *sql,sqlite3_int64 *out){
 sqlite3_stmt *q=NULL; int rc=sqlite3_prepare_v2(db,sql,-1,&q,NULL);
 if(rc==SQLITE_OK){rc=sqlite3_step(q);if(rc==SQLITE_ROW&&sqlite3_column_type(q,0)==SQLITE_INTEGER){*out=sqlite3_column_int64(q,0);rc=SQLITE_OK;}else if(rc==SQLITE_ROW||rc==SQLITE_DONE)rc=SQLITE_ERROR;}
 int f=sqlite3_finalize(q);return rc==SQLITE_OK?f:rc;
}
static inline int atto_page_cap(sqlite3 *db,int cap){
 if(!db||cap<=0||!sqlite3_get_autocommit(db))return SQLITE_MISUSE;
 sqlite3_int64 count=0,actual=0;int rc=atto_page_scalar(db,"PRAGMA main.page_count",&count);
 if(rc!=SQLITE_OK)return rc;
 if(count>cap)return SQLITE_FULL;
 char sql[80];int n=snprintf(sql,sizeof sql,"PRAGMA main.max_page_count=%d",cap);
 if(n<0||(size_t)n>=sizeof sql)return SQLITE_MISUSE;
 rc=atto_page_scalar(db,sql,&actual);
 return rc!=SQLITE_OK?rc:(actual==cap?SQLITE_OK:SQLITE_ERROR);
}
#endif
