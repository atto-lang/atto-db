#ifndef ATTO_SQLITE_SNAPSHOT_COPY_INTERNAL_H
#define ATTO_SQLITE_SNAPSHOT_COPY_INTERNAL_H
#include "sqlite_local_store.h"
/* Private driver protocol: both stores are inaccessible to other operations
 * until copy completes or cancels. Never call SQLite on the destination in flight. */
typedef struct sqlite3_backup atto_snapshot_copy;
typedef enum { COPY_MORE,COPY_PUBLISHED,COPY_RETRY,COPY_UNKNOWN,COPY_ERROR } atto_copy_result;
/* Extra private in-memory main database; caller budgets it separately. */
atto_sqlite_status atto_snapshot_clone_memory(atto_sqlite_store*,int,uint64_t,atto_sqlite_store**);
atto_sqlite_status atto_snapshot_copy_start(atto_sqlite_store*,atto_sqlite_store*,atto_snapshot_copy**);
atto_copy_result atto_snapshot_copy_step(atto_snapshot_copy**,int);
atto_copy_result atto_snapshot_copy_cancel(atto_snapshot_copy**);
#endif
