#ifndef ATTO_SQLITE_LOCAL_STORE_H
#define ATTO_SQLITE_LOCAL_STORE_H
#include <stddef.h>
#include <stdint.h>
typedef struct atto_sqlite_store atto_sqlite_store;
typedef enum { ATTO_SQLITE_OK=0, ATTO_SQLITE_REPLAYED, ATTO_SQLITE_CONFLICT, ATTO_SQLITE_ID_COLLISION, ATTO_SQLITE_NOT_FOUND, ATTO_SQLITE_GAP, ATTO_SQLITE_UNKNOWN, ATTO_SQLITE_INVALID, ATTO_SQLITE_ERROR, ATTO_SQLITE_BACKPRESSURE, ATTO_SQLITE_FENCED } atto_sqlite_status;
typedef struct { atto_sqlite_status status; int64_t version; int64_t change_sequence; } atto_sqlite_result;
typedef struct {
  char *operation_id;
  uint8_t request_digest[32];
  char *record_key;
  int64_t version;
  void *payload;
  size_t payload_length;
} atto_sqlite_outbox_event;
typedef struct {
  const char *record_key;
  int64_t version;
  const void *payload;
  size_t payload_length;
} atto_sqlite_snapshot_row;
atto_sqlite_status atto_sqlite_open(const char *, atto_sqlite_store **);
/* Volatile, single-owner host reference; OK is not a durable receipt. */
atto_sqlite_status atto_sqlite_open_memory(atto_sqlite_store **);
/* Exclusive trusted host; main page count only, not total memory. */
atto_sqlite_status atto_sqlite_set_memory_page_limit(atto_sqlite_store *,int max_pages);
atto_sqlite_status atto_sqlite_open_memory_limited(int max_pages,atto_sqlite_store **);
/* Trusted authority only: same tenant/actor, strictly newer positive signed-63 epoch.
 * Local writes and outbox reads/ACKs check the durable fence in their transaction.
 * Unbound legacy clients fail closed after the first claim. */
atto_sqlite_status atto_sqlite_claim_owner(atto_sqlite_store *,uint64_t,uint64_t,uint64_t,uint64_t,uint64_t);
void atto_sqlite_close(atto_sqlite_store *);
/* Replace an explicitly designated disk snapshot using SQLite's backup transaction.
 * Caller owns both handles exclusively; no live destination writers.
 * max_pages bounds the single copy attempt; incomplete copies are rolled back. */
atto_sqlite_status atto_sqlite_snapshot_to_disk(atto_sqlite_store *,atto_sqlite_store *,int max_pages);
/* Restore a fresh volatile handle only after complete copy; *out is NULL on failure. */
atto_sqlite_status atto_sqlite_restore_memory(atto_sqlite_store *,int max_pages,atto_sqlite_store **);
/* Main-page and byte budgets on a pinned source snapshot; destination stays private until verified. */
atto_sqlite_status atto_sqlite_restore_memory_limited(atto_sqlite_store *,int max_pages,uint64_t max_bytes,atto_sqlite_store **);
atto_sqlite_result atto_sqlite_put(atto_sqlite_store *,const char *,const uint8_t[32],const char *,int64_t,const void *,size_t);
/* Admission cap on unacknowledged operation count; replay is allowed at capacity. */
atto_sqlite_result atto_sqlite_put_bounded(atto_sqlite_store *,const char *,const uint8_t[32],const char *,int64_t,const void *,size_t,int64_t max_pending);
/* Combined count and pending payload-byte limit; not a total storage bound. */
atto_sqlite_result atto_sqlite_put_limited(atto_sqlite_store *,const char *,const uint8_t[32],const char *,int64_t,const void *,size_t,int64_t max_pending,int64_t max_payload_bytes);
atto_sqlite_status atto_sqlite_get(atto_sqlite_store *,const char *,int64_t *,void **,size_t *);
void atto_sqlite_free(void *);
atto_sqlite_status atto_sqlite_next_outbox(atto_sqlite_store *,atto_sqlite_outbox_event *);
/* Disk-only bounded pending read. The caller must serialize ownership. */
atto_sqlite_status atto_sqlite_next_durable_outbox(atto_sqlite_store *,atto_sqlite_outbox_event *,size_t max_bytes);
/* Trusted verified receipt, dedicated remote stream; atomic oldest-head settlement.
 * Do not mix legacy ACK or replace an active sync store with a stale snapshot. */
atto_sqlite_status atto_sqlite_ack_durable_head(atto_sqlite_store *,const atto_sqlite_outbox_event *,int64_t remote_sequence);
void atto_sqlite_free_outbox_event(atto_sqlite_outbox_event *);
atto_sqlite_status atto_sqlite_ack_outbox(atto_sqlite_store *,const char *,const uint8_t[32]);
/* Equal cursor accepts exact row-set replay without erasing inbox receipts.
 * Bounded variant limits input row count and total key + payload bytes;
 * limits exclude SQLite overhead and transport decode allocations. */
atto_sqlite_status atto_sqlite_install_snapshot(atto_sqlite_store *,int64_t,const atto_sqlite_snapshot_row *,size_t);
atto_sqlite_status atto_sqlite_install_snapshot_bounded(atto_sqlite_store *,int64_t,const atto_sqlite_snapshot_row *,size_t,size_t max_rows,size_t max_bytes);
atto_sqlite_status atto_sqlite_get_remote(atto_sqlite_store *,const char *,int64_t *,void **,size_t *);
atto_sqlite_status atto_sqlite_get_remote_cursor(atto_sqlite_store *,int64_t *);
atto_sqlite_result atto_sqlite_apply_remote(atto_sqlite_store *,int64_t,const char *,const uint8_t[32],const char *,int64_t,const void *,size_t);
#endif
