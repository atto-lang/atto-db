#define _POSIX_C_SOURCE 200809L
#include "sqlite_local_store.h"
#include <sqlite3.h>
#include <assert.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

static void sql(const char *path,const char *statement) {
    sqlite3 *db=NULL;
    assert(sqlite3_open_v2(path,&db,SQLITE_OPEN_READWRITE,NULL)==SQLITE_OK);
    assert(sqlite3_exec(db,statement,NULL,NULL,NULL)==SQLITE_OK);
    assert(sqlite3_close(db)==SQLITE_OK);
}
static void inspect(const char *path,int acked,int receipts) {
    sqlite3 *db=NULL;sqlite3_stmt *q=NULL;
    assert(sqlite3_open_v2(path,&db,SQLITE_OPEN_READONLY,NULL)==SQLITE_OK);
    assert(sqlite3_prepare_v2(db,"SELECT (SELECT sum(acked) FROM outbox),(SELECT count(*) FROM sync_ack)",-1,&q,NULL)==SQLITE_OK);
    assert(sqlite3_step(q)==SQLITE_ROW);
    assert(sqlite3_column_int(q,0)==acked&&sqlite3_column_int(q,1)==receipts);
    assert(sqlite3_finalize(q)==SQLITE_OK);assert(sqlite3_close(db)==SQLITE_OK);
}
int main(void) {
    char path[]="/tmp/atto-ack-crash-XXXXXX";
    int fd=mkstemp(path);assert(fd>=0);close(fd);
    const uint8_t d[32]={7};atto_sqlite_store *s=NULL;
    atto_sqlite_outbox_event event={0};
    assert(atto_sqlite_open(path,&s)==ATTO_SQLITE_OK);
    assert(atto_sqlite_put(s,"op",d,"doc",0,"payload",7).status==ATTO_SQLITE_OK);
    atto_sqlite_close(s);
    /* Fail the second statement after receipt insertion; the first must roll back. */
    sql(path,"CREATE TRIGGER reject_ack BEFORE UPDATE OF acked ON outbox BEGIN SELECT RAISE(ABORT,'injected'); END;");
    assert(atto_sqlite_open(path,&s)==ATTO_SQLITE_OK);
    assert(atto_sqlite_next_durable_outbox(s,&event,7)==ATTO_SQLITE_OK);
    assert(atto_sqlite_ack_durable_head(s,&event,4)==ATTO_SQLITE_ERROR);
    atto_sqlite_close(s);inspect(path,0,0);
    sql(path,"DROP TRIGGER reject_ack;");
    /* Kill the worker after a durable commit but before returning a success response. */
    pid_t child=fork();assert(child>=0);
    if(child==0){
        atto_sqlite_store *worker=NULL;
        if(atto_sqlite_open(path,&worker)!=ATTO_SQLITE_OK)_exit(11);
        if(atto_sqlite_ack_durable_head(worker,&event,4)!=ATTO_SQLITE_OK)_exit(12);
        kill(getpid(),SIGKILL);_exit(13);
    }
    int status=0;assert(waitpid(child,&status,0)==child);
    assert(WIFSIGNALED(status)&&WTERMSIG(status)==SIGKILL);
    inspect(path,1,1);
    assert(atto_sqlite_open(path,&s)==ATTO_SQLITE_OK);
    assert(atto_sqlite_ack_durable_head(s,&event,4)==ATTO_SQLITE_REPLAYED);
    assert(atto_sqlite_ack_durable_head(s,&event,5)==ATTO_SQLITE_ID_COLLISION);
    atto_sqlite_free_outbox_event(&event);
    assert(atto_sqlite_next_durable_outbox(s,&event,7)==ATTO_SQLITE_NOT_FOUND);
    atto_sqlite_close(s);unlink(path);
    puts("PASS durable ACK: injected second-statement failure rollback, post-commit SIGKILL and exact replay");
    return 0;
}
