#include "sqlite_local_store.h"
#include "sqlite_snapshot_copy_internal.h"
#include "sqlite_page_cap.h"
#include <sqlite3.h>
#include <limits.h>
#include <stdlib.h>
#include <string.h>
struct atto_sqlite_store { sqlite3 *db; int memory; int64_t owner[5]; };
static int ex(sqlite3*d,const char*q){return sqlite3_exec(d,q,0,0,0);}
static int prep(sqlite3*d,sqlite3_stmt**s,const char*q){return sqlite3_prepare_v2(d,q,-1,s,0);}
static int bt(sqlite3_stmt*s,int i,const char*v){return sqlite3_bind_text(s,i,v,-1,SQLITE_TRANSIENT);}
static int bb(sqlite3_stmt*s,int i,const void*v,size_t n){return n>(size_t)INT_MAX?SQLITE_TOOBIG:(n==0?sqlite3_bind_zeroblob(s,i,0):sqlite3_bind_blob(s,i,v,(int)n,SQLITE_TRANSIENT));}
static void fin(sqlite3_stmt*s){if(s)sqlite3_finalize(s);}
static atto_sqlite_status failure(int rc){return (rc&255)==SQLITE_FULL?ATTO_SQLITE_BACKPRESSURE:ATTO_SQLITE_ERROR;}
static const char *ddl=
"CREATE TABLE IF NOT EXISTS local_owner_fence(id INTEGER PRIMARY KEY CHECK(id=1),tenant INTEGER NOT NULL CHECK(tenant>0),actor INTEGER NOT NULL CHECK(actor>0),epoch INTEGER NOT NULL CHECK(epoch>0),issuer INTEGER NOT NULL CHECK(issuer>0),gate INTEGER NOT NULL CHECK(gate>0));"
"CREATE TABLE IF NOT EXISTS records(k TEXT PRIMARY KEY,v INTEGER NOT NULL CHECK(v>0),b BLOB NOT NULL);"
"CREATE TABLE IF NOT EXISTS ops(id TEXT PRIMARY KEY,d BLOB NOT NULL CHECK(length(d)=32),k TEXT NOT NULL,v INTEGER NOT NULL);"
"CREATE TABLE IF NOT EXISTS changes(seq INTEGER PRIMARY KEY AUTOINCREMENT,id TEXT NOT NULL UNIQUE REFERENCES ops(id),k TEXT NOT NULL,v INTEGER NOT NULL,b BLOB NOT NULL);"
"CREATE TABLE IF NOT EXISTS outbox(id TEXT PRIMARY KEY REFERENCES ops(id),acked INTEGER NOT NULL DEFAULT 0 CHECK(acked IN(0,1)));"
"CREATE TABLE IF NOT EXISTS sync_ack(id TEXT PRIMARY KEY REFERENCES outbox(id),seq INTEGER NOT NULL UNIQUE CHECK(seq>0));"
"CREATE INDEX IF NOT EXISTS outbox_ack_idx ON outbox(acked);"
"CREATE TABLE IF NOT EXISTS inbox(id TEXT PRIMARY KEY,d BLOB NOT NULL CHECK(length(d)=32),seq INTEGER NOT NULL UNIQUE,k TEXT NOT NULL,v INTEGER NOT NULL);"
"CREATE TABLE IF NOT EXISTS inbox_payload(id TEXT PRIMARY KEY REFERENCES inbox(id) ON DELETE CASCADE,b BLOB NOT NULL);"
"CREATE TABLE IF NOT EXISTS remote_records(k TEXT PRIMARY KEY,v INTEGER NOT NULL CHECK(v>0),b BLOB NOT NULL);"
"CREATE TABLE IF NOT EXISTS sync_meta(id INTEGER PRIMARY KEY CHECK(id=1),cursor INTEGER NOT NULL CHECK(cursor>=0));"
"INSERT OR IGNORE INTO sync_meta VALUES(1,0);";
static atto_sqlite_status open_store(const char*p,atto_sqlite_store**o,int memory){
 if(!p||!*p||!o) return ATTO_SQLITE_INVALID;
 *o=0;
 atto_sqlite_store*s=calloc(1,sizeof(*s));if(!s)return ATTO_SQLITE_ERROR;
 int r=sqlite3_open_v2(p,&s->db,SQLITE_OPEN_READWRITE|SQLITE_OPEN_CREATE|SQLITE_OPEN_FULLMUTEX,0);
 if(r!=SQLITE_OK)goto bad;
 if(ex(s->db,"PRAGMA foreign_keys=ON;PRAGMA synchronous=FULL;PRAGMA busy_timeout=5000;")!=SQLITE_OK)goto bad;
 sqlite3_stmt*q=0;
 if(prep(s->db,&q,memory?"PRAGMA journal_mode=MEMORY":"PRAGMA journal_mode=WAL")!=SQLITE_OK||sqlite3_step(q)!=SQLITE_ROW||(!sqlite3_column_text(q,0)||sqlite3_stricmp((const char*)sqlite3_column_text(q,0),memory?"memory":"wal"))){fin(q);goto bad;}fin(q);
 q=0;if(prep(s->db,&q,"PRAGMA synchronous")!=SQLITE_OK||sqlite3_step(q)!=SQLITE_ROW||sqlite3_column_int(q,0)!=2){fin(q);goto bad;}fin(q);
 q=0;if(prep(s->db,&q,"PRAGMA foreign_keys")!=SQLITE_OK||sqlite3_step(q)!=SQLITE_ROW||sqlite3_column_int(q,0)!=1){fin(q);goto bad;}fin(q);
 if(ex(s->db,ddl)!=SQLITE_OK) goto bad;
 s->memory=memory;
 *o=s;
 return ATTO_SQLITE_OK;
bad:if(s->db)sqlite3_close_v2(s->db);free(s);return ATTO_SQLITE_ERROR;
}
atto_sqlite_status atto_sqlite_open(const char*p,atto_sqlite_store**o){return open_store(p,o,0);}
atto_sqlite_status atto_sqlite_open_memory(atto_sqlite_store**o){return open_store(":memory:",o,1);}
/* Main database pages only. Trusted, exclusive host ownership required. */
atto_sqlite_status atto_sqlite_set_memory_page_limit(atto_sqlite_store*s,int max_pages){
 if(!s||!s->memory||max_pages<=0||!sqlite3_get_autocommit(s->db))return ATTO_SQLITE_INVALID;
 int rc=atto_page_cap(s->db,max_pages);
 return rc==SQLITE_OK?ATTO_SQLITE_OK:((rc&255)==SQLITE_FULL?ATTO_SQLITE_BACKPRESSURE:ATTO_SQLITE_ERROR);
}
atto_sqlite_status atto_sqlite_open_memory_limited(int max_pages,atto_sqlite_store**out){
 if(!out)return ATTO_SQLITE_INVALID;
 *out=NULL;
 if(max_pages<=0)return ATTO_SQLITE_INVALID;
 atto_sqlite_store*s=NULL;atto_sqlite_status rc=atto_sqlite_open_memory(&s);
 if(rc!=ATTO_SQLITE_OK)return rc;
 rc=atto_sqlite_set_memory_page_limit(s,max_pages);
 if(rc!=ATTO_SQLITE_OK){atto_sqlite_close(s);return rc;}
 *out=s;return ATTO_SQLITE_OK;
}

/* An unknown commit is not proof of rollback. Close/reconcile durable receipts. */
static int commit_store(sqlite3*db){int r=ex(db,"COMMIT");if(r!=SQLITE_OK&&!sqlite3_get_autocommit(db)) (void)ex(db,"ROLLBACK");return r;}
/* Caller holds a transaction on this connection. All participating mutations
 * obtain BEGIN IMMEDIATE before checking the persisted owner. */
static atto_sqlite_status check_fence(atto_sqlite_store *s) {
 sqlite3_stmt *q=NULL;
 int rc=prep(s->db,&q,"SELECT tenant,actor,epoch,issuer,gate FROM local_owner_fence WHERE id=1");
 if(rc==SQLITE_OK)rc=sqlite3_step(q);
 atto_sqlite_status result=ATTO_SQLITE_ERROR;
 if(rc==SQLITE_DONE)result=s->owner[0]?ATTO_SQLITE_FENCED:ATTO_SQLITE_OK;
 else if(rc==SQLITE_ROW){
   result=ATTO_SQLITE_OK;
   for(int i=0;i<5;i++)if(sqlite3_column_type(q,i)!=SQLITE_INTEGER||!s->owner[i]||sqlite3_column_int64(q,i)!=s->owner[i])result=ATTO_SQLITE_FENCED;
 }
 fin(q);return result;
}
static atto_sqlite_status rollback_status(sqlite3 *db,atto_sqlite_status status){
 /* SQLITE_FULL and other statement failures may already roll back the transaction. */
 return sqlite3_get_autocommit(db)||ex(db,"ROLLBACK")==SQLITE_OK?status:ATTO_SQLITE_UNKNOWN;
}
/* Trusted runtime only. A strictly newer incarnation of the same actor is
 * required even when a process restarts or a previous claim response is lost. */
atto_sqlite_status atto_sqlite_claim_owner(atto_sqlite_store *s,uint64_t tenant,uint64_t actor,uint64_t epoch,uint64_t issuer,uint64_t gate){
 const uint64_t input[5]={tenant,actor,epoch,issuer,gate};
 if(!s||s->memory||s->owner[0])return ATTO_SQLITE_INVALID;
 for(int i=0;i<5;i++)if(!input[i]||input[i]>(uint64_t)INT64_MAX)return ATTO_SQLITE_INVALID;
 sqlite3 *db=s->db;sqlite3_stmt *q=NULL;
 if(ex(db,"BEGIN IMMEDIATE")!=SQLITE_OK)return ATTO_SQLITE_ERROR;
 int rc=prep(db,&q,"INSERT INTO local_owner_fence VALUES(1,?1,?2,?3,?4,?5) ON CONFLICT(id) DO UPDATE SET epoch=excluded.epoch,issuer=excluded.issuer,gate=excluded.gate WHERE local_owner_fence.tenant=excluded.tenant AND local_owner_fence.actor=excluded.actor AND local_owner_fence.epoch<excluded.epoch");
 for(int i=0;i<5&&rc==SQLITE_OK;i++)rc=sqlite3_bind_int64(q,i+1,(int64_t)input[i]);
 if(rc==SQLITE_OK)rc=sqlite3_step(q);
 fin(q);
 if(rc!=SQLITE_DONE)return rollback_status(db,ATTO_SQLITE_ERROR);
 if(sqlite3_changes(db)!=1)return rollback_status(db,ATTO_SQLITE_FENCED);
 if(commit_store(db)!=SQLITE_OK)return ATTO_SQLITE_UNKNOWN;
 for(int i=0;i<5;i++)s->owner[i]=(int64_t)input[i];
 return ATTO_SQLITE_OK;
}
void atto_sqlite_close(atto_sqlite_store*s){if(s){sqlite3_close_v2(s->db);free(s);}}
/* Both handles must be exclusively held by the same caller. Destination is
 * an explicitly disposable/replacable snapshot store, never a live writer. */
atto_sqlite_status atto_snapshot_copy_start(atto_sqlite_store*s,atto_sqlite_store*d,atto_snapshot_copy**out){
 if(!out)return ATTO_SQLITE_INVALID;
 *out=NULL;
 if(!s||!d||s==d||!s->memory||d->memory||
    !sqlite3_get_autocommit(s->db)||!sqlite3_get_autocommit(d->db))return ATTO_SQLITE_INVALID;
 if(s->owner[0]||d->owner[0]||check_fence(s)!=ATTO_SQLITE_OK||check_fence(d)!=ATTO_SQLITE_OK)return ATTO_SQLITE_FENCED;
 *out=sqlite3_backup_init(d->db,"main",s->db,"main");
 return *out?ATTO_SQLITE_OK:ATTO_SQLITE_ERROR;
}
atto_copy_result atto_snapshot_copy_step(atto_snapshot_copy**owner,int pages){
 if(!owner||!*owner||pages<=0)return COPY_ERROR;
 int step=sqlite3_backup_step(*owner,pages);
 if(step==SQLITE_OK)return COPY_MORE;
 int finish=sqlite3_backup_finish(*owner);*owner=NULL;
 if(step==SQLITE_DONE)return finish==SQLITE_OK?COPY_PUBLISHED:COPY_UNKNOWN;
 if(finish!=SQLITE_OK)return COPY_UNKNOWN;
 return step==SQLITE_BUSY||step==SQLITE_LOCKED?COPY_RETRY:COPY_ERROR;
}
atto_copy_result atto_snapshot_copy_cancel(atto_snapshot_copy**owner){
 if(!owner||!*owner)return COPY_ERROR;
 int rc=sqlite3_backup_finish(*owner);*owner=NULL;
 return rc==SQLITE_OK?COPY_RETRY:COPY_UNKNOWN;
}
static atto_sqlite_status copy_store(atto_sqlite_store*source,atto_sqlite_store*destination,int max_pages){
 if(!source||!destination||source==destination||max_pages<=0)
   return ATTO_SQLITE_INVALID;
 if(!sqlite3_get_autocommit(source->db)||!sqlite3_get_autocommit(destination->db))
   return ATTO_SQLITE_INVALID;
 if(source->owner[0]||destination->owner[0]||check_fence(source)!=ATTO_SQLITE_OK||check_fence(destination)!=ATTO_SQLITE_OK)
   return ATTO_SQLITE_FENCED;
 sqlite3_backup *backup=sqlite3_backup_init(destination->db,"main",source->db,"main");
 if(!backup) return ATTO_SQLITE_ERROR;
 int step=sqlite3_backup_step(backup,max_pages);
 int finish=sqlite3_backup_finish(backup);
 if(step==SQLITE_DONE) return finish==SQLITE_OK?ATTO_SQLITE_OK:ATTO_SQLITE_UNKNOWN;
 /* finish rolls back an incomplete destination backup transaction. */
 if(finish!=SQLITE_OK) return ATTO_SQLITE_UNKNOWN;
 if(step==SQLITE_OK||step==SQLITE_BUSY||step==SQLITE_LOCKED) return ATTO_SQLITE_BACKPRESSURE;
 return ATTO_SQLITE_ERROR;
}
atto_sqlite_status atto_sqlite_snapshot_to_disk(atto_sqlite_store*source,atto_sqlite_store*destination,int max_pages){
 if(!source||!destination||!source->memory||destination->memory) return ATTO_SQLITE_INVALID;
 return copy_store(source,destination,max_pages);
}
atto_sqlite_status atto_sqlite_restore_memory(atto_sqlite_store*source,int max_pages,atto_sqlite_store**out){
 if(!out) return ATTO_SQLITE_INVALID;
 *out=NULL;
 if(!source||source->memory||max_pages<=0) return ATTO_SQLITE_INVALID;
 atto_sqlite_store*memory=NULL;
 atto_sqlite_status status=atto_sqlite_open_memory(&memory);
 if(status!=ATTO_SQLITE_OK) return status;
 status=copy_store(source,memory,max_pages);
 if(status!=ATTO_SQLITE_OK){atto_sqlite_close(memory);return status;}
 *out=memory;
 return ATTO_SQLITE_OK;
}
/* Bounded restore uses a pinned source read transaction, so the page
 * size/count, fence and copied contents refer to the same SQLite snapshot.
 * Neither the cap nor publication depends on an unpinned preflight read. */
static atto_sqlite_status clone_memory_limited(atto_sqlite_store*source,int max_pages,uint64_t max_bytes,atto_sqlite_store**out){
 if(!out)return ATTO_SQLITE_INVALID;
 *out=NULL;
 if(!source||max_pages<=0||!max_bytes||!sqlite3_get_autocommit(source->db))return ATTO_SQLITE_INVALID;
 sqlite3*db=source->db;
 int rc=ex(db,"BEGIN");
 if(rc!=SQLITE_OK)return failure(rc);
 atto_sqlite_status status=check_fence(source);
 if(source->owner[0]||status!=ATTO_SQLITE_OK)return rollback_status(db,source->owner[0]?ATTO_SQLITE_FENCED:status);
 sqlite3_int64 pages=0,size=0,actual=0;
 atto_sqlite_store*memory=NULL;
 status=ATTO_SQLITE_ERROR;
 if(atto_page_scalar(db,"PRAGMA main.page_count",&pages)!=SQLITE_OK||
    atto_page_scalar(db,"PRAGMA main.page_size",&size)!=SQLITE_OK||
    pages<=0||size<512||size>65536||(size&(size-1)))goto done;
 uint64_t budget=max_bytes/(uint64_t)size;
 if(budget>(uint64_t)max_pages)budget=(uint64_t)max_pages;
 if((uint64_t)pages>budget){status=ATTO_SQLITE_BACKPRESSURE;goto done;}
 memory=calloc(1,sizeof(*memory));
 if(!memory)goto done;
 rc=sqlite3_open_v2(":memory:",&memory->db,SQLITE_OPEN_READWRITE|SQLITE_OPEN_CREATE|SQLITE_OPEN_FULLMUTEX,NULL);
 if(rc!=SQLITE_OK)goto done;
 memory->memory=1;
 char sql[80];
 int n=snprintf(sql,sizeof sql,"PRAGMA main.page_size=%lld",(long long)size);
 if(n<0||(size_t)n>=sizeof sql||ex(memory->db,sql)!=SQLITE_OK||
    ex(memory->db,"PRAGMA foreign_keys=ON;PRAGMA synchronous=FULL;PRAGMA journal_mode=MEMORY;PRAGMA busy_timeout=5000;")!=SQLITE_OK)goto done;
 if(atto_page_scalar(memory->db,"PRAGMA main.page_size",&actual)!=SQLITE_OK||actual!=size)goto done;
 rc=atto_page_cap(memory->db,(int)budget);
 if(rc!=SQLITE_OK){status=failure(rc);goto done;}
 sqlite3_backup*b=sqlite3_backup_init(memory->db,"main",db,"main");
 if(!b)goto done;
 int step=sqlite3_backup_step(b,(int)budget);
 int finish=sqlite3_backup_finish(b);
 if(step!=SQLITE_DONE||finish!=SQLITE_OK){
   status=(step==SQLITE_OK||step==SQLITE_BUSY||step==SQLITE_LOCKED||(step&255)==SQLITE_FULL)?ATTO_SQLITE_BACKPRESSURE:ATTO_SQLITE_ERROR;
   goto done;
 }
 /* The destination is still private: verify the copied geometry and
  * reinstall/read back the cap before releasing it to the caller. */
 if(atto_page_scalar(memory->db,"PRAGMA main.page_size",&actual)!=SQLITE_OK||actual!=size||
    atto_page_scalar(memory->db,"PRAGMA main.page_count",&actual)!=SQLITE_OK||actual!=pages)goto done;
 rc=atto_page_cap(memory->db,(int)budget);
 if(rc!=SQLITE_OK){status=failure(rc);goto done;}
 if(atto_page_scalar(memory->db,"PRAGMA foreign_keys",&actual)!=SQLITE_OK||actual!=1||
    atto_page_scalar(memory->db,"PRAGMA synchronous",&actual)!=SQLITE_OK||actual!=2)goto done;
 status=ATTO_SQLITE_OK;
done:
 /* End the read transaction regardless of result. No partial destination
  * has ever been published; on any uncertainty, destroy it. */
 status=rollback_status(db,status);
 if(status!=ATTO_SQLITE_OK){atto_sqlite_close(memory);return status;}
 *out=memory;return ATTO_SQLITE_OK;
}
atto_sqlite_status atto_sqlite_restore_memory_limited(atto_sqlite_store*source,int max_pages,uint64_t max_bytes,atto_sqlite_store**out){
 if(!out)return ATTO_SQLITE_INVALID;
 *out=NULL;
 if(!source||source->memory)return ATTO_SQLITE_INVALID;
 return clone_memory_limited(source,max_pages,max_bytes,out);
}
atto_sqlite_status atto_snapshot_clone_memory(atto_sqlite_store*source,int max_pages,uint64_t max_bytes,atto_sqlite_store**out){
 if(!out)return ATTO_SQLITE_INVALID;
 *out=NULL;
 if(!source||!source->memory)return ATTO_SQLITE_INVALID;
 return clone_memory_limited(source,max_pages,max_bytes,out);
}
static atto_sqlite_result put_store(atto_sqlite_store*s,const char*id,const uint8_t d[32],const char*k,int64_t expected,const void*b,size_t n,int64_t max_pending,int64_t max_payload_bytes){
 atto_sqlite_result o={ATTO_SQLITE_INVALID,0,0};if(!s||!id||!*id||!d||!k||!*k||(!b&&n)||n>(size_t)INT_MAX||expected<0||expected==INT64_MAX)return o;
 sqlite3*db=s->db;sqlite3_stmt*q=0;int r=ex(db,"BEGIN IMMEDIATE");if(r!=SQLITE_OK){o.status=failure(r);return o;}
 atto_sqlite_status fence=check_fence(s);if(fence!=ATTO_SQLITE_OK){o.status=rollback_status(db,fence);return o;}
 r=prep(db,&q,"SELECT p.d,p.v,p.k,c.b,c.seq FROM ops p JOIN changes c ON c.id=p.id WHERE p.id=?1");if(r==SQLITE_OK)r=bt(q,1,id);if(r==SQLITE_OK)r=sqlite3_step(q);
 if(r==SQLITE_ROW){const void*x=sqlite3_column_blob(q,0);int z=sqlite3_column_bytes(q,0);const unsigned char*key=sqlite3_column_text(q,2);const void*payload=sqlite3_column_blob(q,3);int bytes=sqlite3_column_bytes(q,3);int64_t saved=sqlite3_column_int64(q,1);int same=x&&z==32&&!memcmp(x,d,32)&&key&&!strcmp((const char*)key,k)&&saved>0&&saved-1==expected&&bytes>=0&&(size_t)bytes==n&&(n==0||(payload&&!memcmp(payload,b,n)));if(same){o.version=saved;o.change_sequence=sqlite3_column_int64(q,4);}fin(q);ex(db,"ROLLBACK");o.status=same?ATTO_SQLITE_REPLAYED:ATTO_SQLITE_ID_COLLISION;return o;}fin(q);q=0;if(r!=SQLITE_DONE)goto bad;
 int64_t cur=0;r=prep(db,&q,"SELECT v FROM records WHERE k=?1");if(r==SQLITE_OK)r=bt(q,1,k);if(r==SQLITE_OK)r=sqlite3_step(q);if(r==SQLITE_ROW)cur=sqlite3_column_int64(q,0);else if(r!=SQLITE_DONE){goto bad;}fin(q);q=0;
 if(cur!=expected){ex(db,"ROLLBACK");o.status=ATTO_SQLITE_CONFLICT;o.version=cur;return o;}int64_t next=cur+1;
 if(max_pending>0){
   r=prep(db,&q,"SELECT 1 FROM outbox WHERE acked=0 LIMIT 1 OFFSET ?1");
   if(r==SQLITE_OK)r=sqlite3_bind_int64(q,1,max_pending-1);
   if(r==SQLITE_OK)r=sqlite3_step(q);
   fin(q);q=0;
   if(r==SQLITE_ROW){ex(db,"ROLLBACK");o.status=ATTO_SQLITE_BACKPRESSURE;return o;}
   if(r!=SQLITE_DONE)goto bad;
 }
 if(max_payload_bytes>0){
   if((uint64_t)n>(uint64_t)max_payload_bytes){ex(db,"ROLLBACK");o.status=ATTO_SQLITE_BACKPRESSURE;return o;}
   r=prep(db,&q,"SELECT coalesce(sum(length(c.b)),0) FROM outbox o JOIN changes c ON c.id=o.id WHERE o.acked=0");
   if(r==SQLITE_OK)r=sqlite3_step(q);
   if(r!=SQLITE_ROW)goto bad;
   int64_t pending_bytes=sqlite3_column_int64(q,0);
   fin(q);q=0;
   if(pending_bytes<0||pending_bytes>max_payload_bytes-(int64_t)n){ex(db,"ROLLBACK");o.status=ATTO_SQLITE_BACKPRESSURE;return o;}
 }
 r=prep(db,&q,"INSERT INTO records VALUES(?1,?2,?3) ON CONFLICT(k) DO UPDATE SET v=excluded.v,b=excluded.b");if(r==SQLITE_OK)r=bt(q,1,k);if(r==SQLITE_OK)r=sqlite3_bind_int64(q,2,next);if(r==SQLITE_OK)r=bb(q,3,b,n);if(r==SQLITE_OK)r=sqlite3_step(q);fin(q);q=0;if(r!=SQLITE_DONE)goto bad;
 r=prep(db,&q,"INSERT INTO ops VALUES(?1,?2,?3,?4)");if(r==SQLITE_OK)r=bt(q,1,id);if(r==SQLITE_OK)r=bb(q,2,d,32);if(r==SQLITE_OK)r=bt(q,3,k);if(r==SQLITE_OK)r=sqlite3_bind_int64(q,4,next);if(r==SQLITE_OK)r=sqlite3_step(q);fin(q);q=0;if(r!=SQLITE_DONE)goto bad;
 r=prep(db,&q,"INSERT INTO changes(id,k,v,b) VALUES(?1,?2,?3,?4)");if(r==SQLITE_OK)r=bt(q,1,id);if(r==SQLITE_OK)r=bt(q,2,k);if(r==SQLITE_OK)r=sqlite3_bind_int64(q,3,next);if(r==SQLITE_OK)r=bb(q,4,b,n);if(r==SQLITE_OK)r=sqlite3_step(q);fin(q);q=0;if(r!=SQLITE_DONE)goto bad;
 r=prep(db,&q,"INSERT INTO outbox(id) VALUES(?1)");if(r==SQLITE_OK)r=bt(q,1,id);if(r==SQLITE_OK)r=sqlite3_step(q);fin(q);q=0;if(r!=SQLITE_DONE)goto bad;
 r=prep(db,&q,"SELECT seq FROM changes WHERE id=?1");if(r==SQLITE_OK)r=bt(q,1,id);if(r==SQLITE_OK)r=sqlite3_step(q);if(r!=SQLITE_ROW)goto bad;o.change_sequence=sqlite3_column_int64(q,0);fin(q);
 if(commit_store(db)!=SQLITE_OK){o.status=ATTO_SQLITE_UNKNOWN;return o;}o.status=ATTO_SQLITE_OK;o.version=next;return o;
bad:fin(q);o.status=rollback_status(db,failure(r));return o;
}
atto_sqlite_result atto_sqlite_put(atto_sqlite_store*s,const char*id,const uint8_t d[32],const char*k,int64_t expected,const void*b,size_t n){
 return put_store(s,id,d,k,expected,b,n,0,0);
}
atto_sqlite_result atto_sqlite_put_bounded(atto_sqlite_store*s,const char*id,const uint8_t d[32],const char*k,int64_t expected,const void*b,size_t n,int64_t max_pending){
 if(max_pending<=0){atto_sqlite_result invalid={ATTO_SQLITE_INVALID,0,0};return invalid;}
 return put_store(s,id,d,k,expected,b,n,max_pending,0);
}
atto_sqlite_result atto_sqlite_put_limited(atto_sqlite_store*s,const char*id,const uint8_t d[32],const char*k,int64_t expected,const void*b,size_t n,int64_t max_pending,int64_t max_payload_bytes){
 if(max_pending<=0||max_payload_bytes<=0){atto_sqlite_result invalid={ATTO_SQLITE_INVALID,0,0};return invalid;}
 return put_store(s,id,d,k,expected,b,n,max_pending,max_payload_bytes);
}
atto_sqlite_status atto_sqlite_ack_outbox(atto_sqlite_store*s,const char*id,const uint8_t digest[32]){
 if(!s||!id||!*id||!digest)return ATTO_SQLITE_INVALID;
 sqlite3 *db=s->db;sqlite3_stmt*q=NULL;
 if(ex(db,"BEGIN IMMEDIATE")!=SQLITE_OK)return ATTO_SQLITE_ERROR;
 atto_sqlite_status fence=check_fence(s);
 if(fence!=ATTO_SQLITE_OK||s->owner[0])return rollback_status(db,fence==ATTO_SQLITE_OK?ATTO_SQLITE_FENCED:fence);
 int r=prep(db,&q,"SELECT d,acked FROM ops JOIN outbox USING(id) WHERE id=?1");
 if(r==SQLITE_OK)r=bt(q,1,id);
 if(r==SQLITE_OK)r=sqlite3_step(q);
 if(r==SQLITE_DONE){fin(q);return rollback_status(db,ATTO_SQLITE_NOT_FOUND);}
 if(r!=SQLITE_ROW){fin(q);return rollback_status(db,ATTO_SQLITE_ERROR);}
 const void *stored=sqlite3_column_blob(q,0);
 int matches=stored&&sqlite3_column_bytes(q,0)==32&&!memcmp(stored,digest,32);
 int acked=sqlite3_column_int(q,1);fin(q);q=NULL;
 if(!matches)return rollback_status(db,ATTO_SQLITE_ID_COLLISION);
 if(acked)return rollback_status(db,ATTO_SQLITE_REPLAYED);
 r=prep(db,&q,"UPDATE outbox SET acked=1 WHERE id=?1 AND acked=0");
 if(r==SQLITE_OK)r=bt(q,1,id);
 if(r==SQLITE_OK)r=sqlite3_step(q);
 int changed=sqlite3_changes(db);fin(q);
 if(r!=SQLITE_DONE||changed!=1)return rollback_status(db,ATTO_SQLITE_ERROR);
 return commit_store(db)==SQLITE_OK?ATTO_SQLITE_OK:ATTO_SQLITE_UNKNOWN;
}
/* Full remote view at one authenticated high-water mark. Equal cursor is a
 * replay only when the canonical row set is identical. The staging table is
 * connection-private and all writes roll back together with the cursor. */
static atto_sqlite_status install_snapshot(atto_sqlite_store*s,int64_t hwm,const atto_sqlite_snapshot_row*rows,size_t count,size_t max_rows,size_t max_bytes){
 if(!s||hwm<0||(count&&!rows)||count>(size_t)INT_MAX) return ATTO_SQLITE_INVALID;
 if(count>max_rows)return ATTO_SQLITE_BACKPRESSURE;
 size_t remaining=max_bytes;
 for(size_t i=0;i<count;i++){
   if(!rows[i].record_key||!*rows[i].record_key||rows[i].version<=0||
      (!rows[i].payload&&rows[i].payload_length)||rows[i].payload_length>(size_t)INT_MAX)
     return ATTO_SQLITE_INVALID;
   size_t key_bytes=strlen(rows[i].record_key);
   if(key_bytes>(size_t)INT_MAX)return ATTO_SQLITE_INVALID;
   if(key_bytes>remaining)return ATTO_SQLITE_BACKPRESSURE;
   remaining-=key_bytes;
   if(rows[i].payload_length>remaining)return ATTO_SQLITE_BACKPRESSURE;
   remaining-=rows[i].payload_length;
 }
 sqlite3*db=s->db;sqlite3_stmt*q=0;int r=ex(db,"BEGIN IMMEDIATE");
 if(r!=SQLITE_OK)return failure(r);
 atto_sqlite_status fence=check_fence(s);if(fence!=ATTO_SQLITE_OK)return rollback_status(db,fence);
 r=prep(db,&q,"SELECT cursor FROM sync_meta WHERE id=1");
 if(r==SQLITE_OK)r=sqlite3_step(q);
 if(r!=SQLITE_ROW)goto snapshot_bad;
 int64_t current_cursor=sqlite3_column_int64(q,0);
 fin(q);q=0;
 if(hwm<current_cursor)return rollback_status(db,ATTO_SQLITE_GAP);
 r=ex(db,"CREATE TEMP TABLE atto_snapshot_stage(k TEXT PRIMARY KEY NOT NULL,v INTEGER NOT NULL,b BLOB NOT NULL) WITHOUT ROWID");
 if(r!=SQLITE_OK)goto snapshot_bad;
 r=prep(db,&q,"INSERT INTO temp.atto_snapshot_stage(k,v,b) VALUES(?1,?2,?3)");
 if(r!=SQLITE_OK)goto snapshot_bad;
 for(size_t i=0;i<count;i++){
   r=sqlite3_reset(q);if(r==SQLITE_OK)r=sqlite3_clear_bindings(q);
   if(r==SQLITE_OK)r=bt(q,1,rows[i].record_key);
   if(r==SQLITE_OK)r=sqlite3_bind_int64(q,2,rows[i].version);
   if(r==SQLITE_OK)r=bb(q,3,rows[i].payload,rows[i].payload_length);
   if(r==SQLITE_OK)r=sqlite3_step(q);
   if((r&255)==SQLITE_CONSTRAINT){fin(q);return rollback_status(db,ATTO_SQLITE_INVALID);}
   if(r!=SQLITE_DONE)goto snapshot_bad;
 }
 fin(q);q=0;
 if(hwm==current_cursor){
   r=prep(db,&q,"SELECT EXISTS(SELECT k,v,b FROM temp.atto_snapshot_stage EXCEPT SELECT k,v,b FROM remote_records) OR EXISTS(SELECT k,v,b FROM remote_records EXCEPT SELECT k,v,b FROM temp.atto_snapshot_stage)");
   if(r==SQLITE_OK)r=sqlite3_step(q);
   if(r!=SQLITE_ROW)goto snapshot_bad;
   int different=sqlite3_column_int(q,0);fin(q);
   return rollback_status(db,different?ATTO_SQLITE_ID_COLLISION:ATTO_SQLITE_REPLAYED);
 }
 r=ex(db,"DELETE FROM remote_records;DELETE FROM inbox;INSERT INTO remote_records(k,v,b) SELECT k,v,b FROM temp.atto_snapshot_stage;DROP TABLE temp.atto_snapshot_stage");
 if(r!=SQLITE_OK)goto snapshot_bad;
 r=prep(db,&q,"UPDATE sync_meta SET cursor=?1 WHERE id=1 AND cursor=?2");
 if(r==SQLITE_OK)r=sqlite3_bind_int64(q,1,hwm);
 if(r==SQLITE_OK)r=sqlite3_bind_int64(q,2,current_cursor);
 if(r==SQLITE_OK)r=sqlite3_step(q);
 fin(q);q=0;
 if(r!=SQLITE_DONE||sqlite3_changes(db)!=1)goto snapshot_bad;
 if(commit_store(db)!=SQLITE_OK)return ATTO_SQLITE_UNKNOWN;
 return ATTO_SQLITE_OK;
snapshot_bad:
 fin(q);return rollback_status(db,failure(r));
}
atto_sqlite_status atto_sqlite_install_snapshot(atto_sqlite_store*s,int64_t hwm,const atto_sqlite_snapshot_row*rows,size_t count){
 return install_snapshot(s,hwm,rows,count,SIZE_MAX,SIZE_MAX);
}
atto_sqlite_status atto_sqlite_install_snapshot_bounded(atto_sqlite_store*s,int64_t hwm,const atto_sqlite_snapshot_row*rows,size_t count,size_t max_rows,size_t max_bytes){
 return install_snapshot(s,hwm,rows,count,max_rows,max_bytes);
}
atto_sqlite_status atto_sqlite_get_remote(atto_sqlite_store*s,const char*k,int64_t*v,void**b,size_t*n){
 if(!s||!k||!*k||!v||!b||!n) return ATTO_SQLITE_INVALID;
 *b=NULL;*n=0;sqlite3_stmt*q=0;
 int r=prep(s->db,&q,"SELECT v,b FROM remote_records WHERE k=?1");
 if(r==SQLITE_OK) r=bt(q,1,k);
 if(r==SQLITE_OK) r=sqlite3_step(q);
 if(r==SQLITE_DONE){fin(q);return ATTO_SQLITE_NOT_FOUND;}
 if(r!=SQLITE_ROW){fin(q);return failure(r);}
 int bytes=sqlite3_column_bytes(q,1);const void*src=sqlite3_column_blob(q,1);
 void*copy=malloc(bytes>0?(size_t)bytes:1);
 if(!copy){fin(q);return ATTO_SQLITE_ERROR;}
 if(bytes>0)memcpy(copy,src,(size_t)bytes);
 *v=sqlite3_column_int64(q,0);*b=copy;*n=(size_t)bytes;fin(q);return ATTO_SQLITE_OK;
}
atto_sqlite_status atto_sqlite_get_remote_cursor(atto_sqlite_store*s,int64_t*o){
 if(!s||!o) return ATTO_SQLITE_INVALID;
 sqlite3_stmt*q=0;
 int r=prep(s->db,&q,"SELECT cursor FROM sync_meta WHERE id=1");
 if(r==SQLITE_OK) r=sqlite3_step(q);
 if(r==SQLITE_ROW) *o=sqlite3_column_int64(q,0);
 fin(q);
 return r==SQLITE_ROW?ATTO_SQLITE_OK:failure(r);
}
atto_sqlite_result atto_sqlite_apply_remote(atto_sqlite_store*s,int64_t seq,const char*id,const uint8_t d[32],const char*k,int64_t v,const void*b,size_t n){
 atto_sqlite_result o={ATTO_SQLITE_INVALID,0,0};if(!s||seq<=0||!id||!*id||!d||!k||!*k||v<=0||(!b&&n)||n>(size_t)INT_MAX)return o;
 sqlite3*db=s->db;sqlite3_stmt*q=0;int r=ex(db,"BEGIN IMMEDIATE");if(r!=SQLITE_OK){o.status=failure(r);return o;}
 atto_sqlite_status fence=check_fence(s);if(fence!=ATTO_SQLITE_OK){o.status=rollback_status(db,fence);return o;}
 r=prep(db,&q,"SELECT cursor FROM sync_meta WHERE id=1");if(r==SQLITE_OK)r=sqlite3_step(q);if(r!=SQLITE_ROW)goto bad;int64_t cur=sqlite3_column_int64(q,0);fin(q);q=0;
 r=prep(db,&q,"SELECT i.d,i.seq,i.k,i.v,p.b FROM inbox i LEFT JOIN inbox_payload p ON p.id=i.id WHERE i.id=?1");if(r==SQLITE_OK)r=bt(q,1,id);if(r==SQLITE_OK)r=sqlite3_step(q);
 if(r==SQLITE_ROW){const void*x=sqlite3_column_blob(q,0);int z=sqlite3_column_bytes(q,0);int same=x&&z==32&&!memcmp(x,d,32)&&sqlite3_column_int64(q,1)==seq&&sqlite3_column_text(q,2)&&!strcmp((const char*)sqlite3_column_text(q,2),k)&&sqlite3_column_int64(q,3)==v&&sqlite3_column_type(q,4)==SQLITE_BLOB&&sqlite3_column_bytes(q,4)>=0&&(size_t)sqlite3_column_bytes(q,4)==n&&(n==0||(sqlite3_column_blob(q,4)&&!memcmp(sqlite3_column_blob(q,4),b,n)));if(same){o.version=v;o.change_sequence=seq;}fin(q);ex(db,"ROLLBACK");o.status=same?ATTO_SQLITE_REPLAYED:ATTO_SQLITE_ID_COLLISION;return o;}fin(q);q=0;if(r!=SQLITE_DONE)goto bad;
 if(cur==INT64_MAX){ex(db,"ROLLBACK");o.status=ATTO_SQLITE_GAP;return o;}
 if(seq!=cur+1){ex(db,"ROLLBACK");o.status=ATTO_SQLITE_GAP;o.change_sequence=cur+1;return o;}
 r=prep(db,&q,"INSERT INTO remote_records VALUES(?1,?2,?3) ON CONFLICT(k) DO UPDATE SET v=excluded.v,b=excluded.b WHERE excluded.v>remote_records.v");if(r==SQLITE_OK)r=bt(q,1,k);if(r==SQLITE_OK)r=sqlite3_bind_int64(q,2,v);if(r==SQLITE_OK)r=bb(q,3,b,n);if(r==SQLITE_OK)r=sqlite3_step(q);fin(q);q=0;if(r!=SQLITE_DONE||sqlite3_changes(db)!=1)goto bad;
 r=prep(db,&q,"INSERT INTO inbox VALUES(?1,?2,?3,?4,?5)");if(r==SQLITE_OK)r=bt(q,1,id);if(r==SQLITE_OK)r=bb(q,2,d,32);if(r==SQLITE_OK)r=sqlite3_bind_int64(q,3,seq);if(r==SQLITE_OK)r=bt(q,4,k);if(r==SQLITE_OK)r=sqlite3_bind_int64(q,5,v);if(r==SQLITE_OK)r=sqlite3_step(q);fin(q);q=0;if(r!=SQLITE_DONE)goto bad;
 r=prep(db,&q,"INSERT INTO inbox_payload VALUES(?1,?2)");if(r==SQLITE_OK)r=bt(q,1,id);if(r==SQLITE_OK)r=bb(q,2,b,n);if(r==SQLITE_OK)r=sqlite3_step(q);fin(q);q=0;if(r!=SQLITE_DONE)goto bad;
 r=prep(db,&q,"UPDATE sync_meta SET cursor=?1 WHERE id=1 AND cursor=?2");if(r==SQLITE_OK)r=sqlite3_bind_int64(q,1,seq);if(r==SQLITE_OK)r=sqlite3_bind_int64(q,2,cur);if(r==SQLITE_OK)r=sqlite3_step(q);fin(q);q=0;if(r!=SQLITE_DONE||sqlite3_changes(db)!=1)goto bad;
 if(commit_store(db)!=SQLITE_OK){o.status=ATTO_SQLITE_UNKNOWN;return o;}o.status=ATTO_SQLITE_OK;o.version=v;o.change_sequence=seq;return o;
bad:fin(q);o.status=rollback_status(db,failure(r));return o;
}

/* Returned payloads and event strings are caller-owned and freed with the
 * matching helper. An unacknowledged event remains available after restart. */
static char *copy_text(const unsigned char *p) {
    if (!p) return NULL;
    size_t n = strlen((const char *)p);
    char *out = malloc(n + 1);
    if (out) memcpy(out, p, n + 1);
    return out;
}
atto_sqlite_status atto_sqlite_get(atto_sqlite_store *store, const char *key,
    int64_t *version_out, void **payload_out, size_t *payload_length_out) {
    if (!store || !key || !*key || !version_out || !payload_out || !payload_length_out)
        return ATTO_SQLITE_INVALID;
    *payload_out = NULL;
    *payload_length_out = 0;
    sqlite3_stmt *stmt = NULL;
    int rc = prep(store->db, &stmt, "SELECT v,b FROM records WHERE k=?1");
    if (rc == SQLITE_OK) rc = bt(stmt, 1, key);
    if (rc == SQLITE_OK) rc = sqlite3_step(stmt);
    if (rc == SQLITE_DONE) { fin(stmt); return ATTO_SQLITE_NOT_FOUND; }
    if (rc != SQLITE_ROW) { fin(stmt); return failure(rc); }
    int bytes = sqlite3_column_bytes(stmt, 1);
    const void *source = sqlite3_column_blob(stmt, 1);
    void *copy = malloc(bytes > 0 ? (size_t)bytes : 1);
    if (!copy) { fin(stmt); return ATTO_SQLITE_ERROR; }
    if (bytes > 0) memcpy(copy, source, (size_t)bytes);
    *version_out = sqlite3_column_int64(stmt, 0);
    *payload_out = copy;
    *payload_length_out = (size_t)bytes;
    fin(stmt);
    return ATTO_SQLITE_OK;
}
void atto_sqlite_free(void *value) { free(value); }

static atto_sqlite_status read_outbox(atto_sqlite_store *store,
    atto_sqlite_outbox_event *event, size_t max_bytes) {
    if (!store || !event) return ATTO_SQLITE_INVALID;
    memset(event, 0, sizeof(*event));
    const char *sql =
        "SELECT o.id,p.d,c.k,c.v,c.b FROM outbox o "
        "JOIN ops p ON p.id=o.id JOIN changes c ON c.id=o.id "
        "WHERE o.acked=0 ORDER BY c.seq LIMIT 1";
    sqlite3_stmt *stmt = NULL;
    int rc = prep(store->db, &stmt, sql);
    if (rc == SQLITE_OK) rc = sqlite3_step(stmt);
    if (rc == SQLITE_DONE) { fin(stmt); return ATTO_SQLITE_NOT_FOUND; }
    if (rc != SQLITE_ROW) { fin(stmt); return failure(rc); }
    const unsigned char *id = sqlite3_column_text(stmt, 0);
    const void *digest = sqlite3_column_blob(stmt, 1);
    int digest_length = sqlite3_column_bytes(stmt, 1);
    const unsigned char *key = sqlite3_column_text(stmt, 2);
    int payload_length = sqlite3_column_bytes(stmt, 4);
    if (payload_length < 0 || (size_t)payload_length > max_bytes) { fin(stmt); return ATTO_SQLITE_BACKPRESSURE; }
    const void *payload = sqlite3_column_blob(stmt, 4);
    if (!id || !key || !digest || digest_length != 32 || payload_length < 0) {
        fin(stmt); return ATTO_SQLITE_ERROR;
    }
    event->operation_id = copy_text(id);
    event->record_key = copy_text(key);
    event->payload = malloc(payload_length > 0 ? (size_t)payload_length : 1);
    if (!event->operation_id || !event->record_key || !event->payload) {
        fin(stmt); atto_sqlite_free_outbox_event(event); return ATTO_SQLITE_ERROR;
    }
    memcpy(event->request_digest, digest, 32);
    if (payload_length > 0) memcpy(event->payload, payload, (size_t)payload_length);
    event->version = sqlite3_column_int64(stmt, 3);
    event->payload_length = (size_t)payload_length;
    fin(stmt);
    return ATTO_SQLITE_OK;
}

static atto_sqlite_status next_outbox(atto_sqlite_store *s,atto_sqlite_outbox_event *e,size_t max_bytes){
 if(!s||!e)return ATTO_SQLITE_INVALID;
 memset(e,0,sizeof(*e));
 if(ex(s->db,"BEGIN")!=SQLITE_OK)return ATTO_SQLITE_ERROR;
 atto_sqlite_status rc=check_fence(s);
 if(rc==ATTO_SQLITE_OK)rc=read_outbox(s,e,max_bytes);
 if(ex(s->db,"ROLLBACK")!=SQLITE_OK){atto_sqlite_free_outbox_event(e);return ATTO_SQLITE_UNKNOWN;}
 return rc;
}
atto_sqlite_status atto_sqlite_next_outbox(atto_sqlite_store *s, atto_sqlite_outbox_event *e) {
    return next_outbox(s,e,SIZE_MAX);
}
atto_sqlite_status atto_sqlite_next_durable_outbox(atto_sqlite_store *s, atto_sqlite_outbox_event *e,size_t max_bytes) {
    if (!e) return ATTO_SQLITE_INVALID;
    memset(e,0,sizeof(*e));
    if (!s || s->memory || max_bytes==0) return ATTO_SQLITE_INVALID;
    return next_outbox(s,e,max_bytes);
}
/* Trusted owner has verified stream, complete receipt and incarnation.
 * This reference DB is dedicated to one remote stream. No network await here. */
atto_sqlite_status atto_sqlite_ack_durable_head(atto_sqlite_store *s,const atto_sqlite_outbox_event *e,int64_t seq) {
    if (!s || s->memory || !e || !e->operation_id || !*e->operation_id ||
        !e->record_key || !*e->record_key || e->version<=0 || seq<=0 ||
        (!e->payload && e->payload_length) || e->payload_length>(size_t)INT_MAX)
        return ATTO_SQLITE_INVALID;
    sqlite3 *db=s->db; sqlite3_stmt *q=NULL;
    if(ex(db,"BEGIN IMMEDIATE")!=SQLITE_OK) return ATTO_SQLITE_ERROR;
    atto_sqlite_status fence=check_fence(s);if(fence!=ATTO_SQLITE_OK)return rollback_status(db,fence);
    atto_sqlite_status status=ATTO_SQLITE_ERROR;
    int rc=prep(db,&q,"SELECT p.d,c.k,c.v,c.b,o.acked,a.seq,c.seq,(SELECT min(c2.seq) FROM outbox o2 JOIN changes c2 USING(id) WHERE o2.acked=0) FROM outbox o JOIN ops p USING(id) JOIN changes c USING(id) LEFT JOIN sync_ack a USING(id) WHERE o.id=?1");
    if(rc==SQLITE_OK) rc=bt(q,1,e->operation_id);
    if(rc==SQLITE_OK) rc=sqlite3_step(q);
    if(rc==SQLITE_DONE){status=ATTO_SQLITE_NOT_FOUND;goto done;}
    if(rc!=SQLITE_ROW)goto done;
    const void *digest=sqlite3_column_blob(q,0);
    const unsigned char *key=sqlite3_column_text(q,1);
    int n=sqlite3_column_bytes(q,3);
    const void *payload=sqlite3_column_blob(q,3);
    if(!digest || sqlite3_column_bytes(q,0)!=32 || memcmp(digest,e->request_digest,32) ||
       !key || strcmp((const char*)key,e->record_key) || sqlite3_column_int64(q,2)!=e->version ||
       n<0 || (size_t)n!=e->payload_length || (n && (!payload || memcmp(payload,e->payload,(size_t)n)))) {
       status=ATTO_SQLITE_ID_COLLISION;goto done;
    }
    if(sqlite3_column_int(q,4)){
       status=sqlite3_column_type(q,5)==SQLITE_INTEGER && sqlite3_column_int64(q,5)==seq
          ?ATTO_SQLITE_REPLAYED:ATTO_SQLITE_ID_COLLISION;goto done;
    }
    if(sqlite3_column_type(q,5)!=SQLITE_NULL || sqlite3_column_type(q,7)!=SQLITE_INTEGER ||
       sqlite3_column_int64(q,6)!=sqlite3_column_int64(q,7)){status=ATTO_SQLITE_GAP;goto done;}
    fin(q);q=NULL;
    rc=prep(db,&q,"SELECT 1 FROM sync_ack WHERE seq>=?1 LIMIT 1");
    if(rc==SQLITE_OK)rc=sqlite3_bind_int64(q,1,seq);
    if(rc==SQLITE_OK)rc=sqlite3_step(q);
    if(rc==SQLITE_ROW){status=ATTO_SQLITE_GAP;goto done;}
    if(rc!=SQLITE_DONE)goto done;
    fin(q);q=NULL;
    rc=prep(db,&q,"INSERT INTO sync_ack VALUES(?1,?2)");
    if(rc==SQLITE_OK)rc=bt(q,1,e->operation_id);
    if(rc==SQLITE_OK)rc=sqlite3_bind_int64(q,2,seq);
    if(rc==SQLITE_OK)rc=sqlite3_step(q);
    if(rc!=SQLITE_DONE)goto done;
    fin(q);q=NULL;
    rc=prep(db,&q,"UPDATE outbox SET acked=1 WHERE id=?1 AND acked=0");
    if(rc==SQLITE_OK)rc=bt(q,1,e->operation_id);
    if(rc==SQLITE_OK)rc=sqlite3_step(q);
    if(rc!=SQLITE_DONE || sqlite3_changes(db)!=1)goto done;
    fin(q);
    return commit_store(db)==SQLITE_OK?ATTO_SQLITE_OK:ATTO_SQLITE_UNKNOWN;
done:
    fin(q);
    if(ex(db,"ROLLBACK")!=SQLITE_OK) return ATTO_SQLITE_UNKNOWN;
    return status;
}

void atto_sqlite_free_outbox_event(atto_sqlite_outbox_event *event) {
    if (!event) return;
    free(event->operation_id);
    free(event->record_key);
    free(event->payload);
    memset(event, 0, sizeof(*event));
}
