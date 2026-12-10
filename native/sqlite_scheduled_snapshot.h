#ifndef ATTO_SQLITE_SCHEDULED_SNAPSHOT_H
#define ATTO_SQLITE_SCHEDULED_SNAPSHOT_H
#include "sqlite_local_store.h"
/* Trusted, serialized caller only. The disk path is an exclusive disposable
 * snapshot, never a live sync store. No background thread or guest binding. */
typedef struct atto_sqlite_snapshot_driver atto_sqlite_snapshot_driver;
typedef struct atto_snapshot_budget atto_snapshot_budget;
typedef struct {
 uint64_t interval, threshold, retry_base, retry_cap;
 int max_pages;
 uint64_t max_bytes;
} atto_sqlite_snapshot_policy;
typedef enum {
 SNAP_CLEAN=0,SNAP_NOT_DUE,SNAP_BACKOFF,SNAP_PUBLISHED,SNAP_RETRY,
 SNAP_UNKNOWN,SNAP_INVALID,SNAP_EXHAUSTED,SNAP_ERROR,SNAP_COPYING
} atto_snapshot_tick;
typedef struct {
 uint64_t committed,durable,now,retry_at;
 int uncertain;
} atto_snapshot_progress;
atto_sqlite_status atto_snapshot_driver_open(const char *,atto_sqlite_snapshot_policy,uint64_t,atto_sqlite_snapshot_driver **);
/* Linux opt-in: advisory directory-inode ownership, absolute path under a
 * private directory owned by euid. One cooperating driver per directory.
 * No nonparticipating writers, path replacement, or fork with live handles. */
atto_sqlite_status atto_snapshot_driver_open_exclusive(const char *,atto_sqlite_snapshot_policy,uint64_t,atto_sqlite_snapshot_driver **);
/* Shared process-local main-image admission. Thread-safe reserve/release
 * across distinct drivers; driver calls remain serialized. Pool lifetime
 * must outlive all users, including in-flight opens. Destroy only quiescent.
 * Not RSS, allocator, journal, temp or page-cache accounting. */
atto_sqlite_status atto_snapshot_budget_create(uint64_t,atto_snapshot_budget **);
/* Opt-in permanent reservation ceiling = limit - headroom. Fixed live +
 * capture reservations count as permanent. Dynamic capture may use the
 * full pool. Headroom is shared, not a per-actor guarantee or FIFO queue.
 * Pool must outlive all in-flight operations; usage is total charged bytes. */
atto_sqlite_status atto_snapshot_budget_create_headroom(uint64_t limit,uint64_t headroom,atto_snapshot_budget **);
atto_sqlite_status atto_snapshot_budget_usage(const atto_snapshot_budget *,uint64_t *);
atto_sqlite_status atto_snapshot_budget_destroy(atto_snapshot_budget **);
atto_sqlite_status atto_snapshot_driver_open_budgeted(const char *,atto_sqlite_snapshot_policy,uint64_t,atto_snapshot_budget *,uint64_t capture_bytes,atto_sqlite_snapshot_driver **);
/* Dynamic mode reserves only live capacity at open. Each isolated capture
 * reserves extra_bytes until completion, cancellation, or teardown.
 * Retry on pool contention; the active capture budget cannot change. */
atto_sqlite_status atto_snapshot_driver_open_dynamic(const char *,atto_sqlite_snapshot_policy,uint64_t,atto_snapshot_budget *,uint64_t capture_limit,atto_sqlite_snapshot_driver **);
atto_sqlite_result atto_snapshot_driver_put(atto_sqlite_snapshot_driver *,uint64_t,const char *,const uint8_t[32],const char *,int64_t,const void *,size_t);
atto_snapshot_tick atto_snapshot_driver_tick(atto_sqlite_snapshot_driver *,uint64_t,int,int);
/* One bounded page batch per invocation; source writes are backpressured
 * while a copy is live. Caller yields between batches. Not a wall-time bound. */
atto_snapshot_tick atto_snapshot_driver_tick_incremental(atto_sqlite_snapshot_driver *,uint64_t,int,int);
/* Opt-in private capture; extra_bytes caps the additional main database,
 * not total RAM. Synchronous capture, writes allowed BETWEEN disk batches.
 * A live copy must continue in its original mode. */
atto_snapshot_tick atto_snapshot_driver_tick_isolated(atto_sqlite_snapshot_driver *,uint64_t,int,int,uint64_t extra_bytes);
/* Dynamic drivers only: fall back to frozen page batches when clone
 * admission fails, or when starting a new drain copy. Continue the actual
 * active mode; retry and uncertainty rules are unchanged. No RSS guarantee. */
atto_snapshot_tick atto_snapshot_driver_tick_adaptive(atto_sqlite_snapshot_driver *,uint64_t,int,int,uint64_t);
/* Cancel an incomplete copy and roll back its destination; schedule retry. */
atto_snapshot_tick atto_snapshot_driver_cancel_copy(atto_sqlite_snapshot_driver *,uint64_t);
atto_sqlite_status atto_snapshot_driver_progress(const atto_sqlite_snapshot_driver *,atto_snapshot_progress *);
/* Absolute deadline in caller clock units. NOT_FOUND means disarm;
 * BACKPRESSURE means deadline unrepresentable, not a successful flush. */
atto_sqlite_status atto_snapshot_driver_deadline(const atto_sqlite_snapshot_driver *,uint64_t *);
 /* Shutdown fences new puts; dirty work must drain via tick, respecting backoff.
  * Finish closes and nulls the handle only when all admitted work is durable. */
atto_sqlite_status atto_snapshot_driver_begin_shutdown(atto_sqlite_snapshot_driver *,uint64_t);
atto_sqlite_status atto_snapshot_driver_finish_shutdown(atto_sqlite_snapshot_driver **);
 /* Explicit close discards any volatile unpersisted writes; no implicit flush. */
void atto_snapshot_driver_close(atto_sqlite_snapshot_driver *);
/* Serialized supervisor-owned reference. IDs are scoped to one scheduler
 * lifetime, never reused. Attach transfers ownership only on success.
 * A successful turn services at most one eligible driver, one page batch.
 * No runtime timer registration or wall-time guarantee. */
typedef struct atto_snapshot_scheduler atto_snapshot_scheduler;
typedef struct { uint64_t id; atto_snapshot_tick tick; } atto_snapshot_turn;
atto_sqlite_status atto_snapshot_scheduler_create(size_t capacity,int pages,uint64_t now,atto_snapshot_scheduler **);
atto_sqlite_status atto_snapshot_scheduler_attach(atto_snapshot_scheduler *,atto_sqlite_snapshot_driver **,uint64_t *id);
atto_sqlite_result atto_snapshot_scheduler_put(atto_snapshot_scheduler *,uint64_t id,uint64_t now,const char *,const uint8_t[32],const char *,int64_t,const void *,size_t);
atto_sqlite_status atto_snapshot_scheduler_turn(atto_snapshot_scheduler *,uint64_t now,atto_snapshot_turn *);
atto_sqlite_status atto_snapshot_scheduler_deadline(const atto_snapshot_scheduler *,uint64_t *);
atto_snapshot_tick atto_snapshot_scheduler_cancel(atto_snapshot_scheduler *,uint64_t id,uint64_t now);
atto_sqlite_status atto_snapshot_scheduler_drain(atto_snapshot_scheduler *,uint64_t id,uint64_t now);
atto_sqlite_status atto_snapshot_scheduler_finish(atto_snapshot_scheduler *,uint64_t id);
/* Explicit loss of volatile writes, including on destroy. */
atto_sqlite_status atto_snapshot_scheduler_abort(atto_snapshot_scheduler *,uint64_t id);
void atto_snapshot_scheduler_destroy(atto_snapshot_scheduler *);
/* Legacy create retains one ticket per slot. Opt-in constructor allows
 * 1..8 per slot; fixed bounded storage, no per-ticket allocation. */
#define ATTO_SNAPSHOT_MAX_TICKETS 8
atto_sqlite_status atto_snapshot_scheduler_create_with_tickets(size_t capacity,size_t tickets_per_slot,int pages,uint64_t now,atto_snapshot_scheduler **);
/* Each retained durability ticket captures current
 * committed watermark, expiry is exclusive in caller-clock units. Pending
 * tickets force early service but respect retry. Cancellation/expiry do not
 * roll back writes or cancel a copy. Terminal result is retained until release;
 * graceful finish requires release, abort/destroy invalidates tickets.
 * Time is observed at serialized calls, not actual elapsed disk time. */
typedef enum { SNAP_WAIT_PENDING=0,SNAP_WAIT_DURABLE,SNAP_WAIT_EXPIRED,SNAP_WAIT_CANCELLED,SNAP_WAIT_UNKNOWN,SNAP_WAIT_FAILED } atto_snapshot_wait;
atto_sqlite_status atto_snapshot_scheduler_request(atto_snapshot_scheduler *,uint64_t id,uint64_t now,uint64_t expires,uint64_t *ticket);
atto_sqlite_status atto_snapshot_scheduler_wait(atto_snapshot_scheduler *,uint64_t id,uint64_t ticket,uint64_t now,atto_snapshot_wait *);
atto_sqlite_status atto_snapshot_scheduler_cancel_wait(atto_snapshot_scheduler *,uint64_t id,uint64_t ticket,uint64_t now);
atto_sqlite_status atto_snapshot_scheduler_release_wait(atto_snapshot_scheduler *,uint64_t id,uint64_t ticket);
/* Serialized, caller-owned output array. Terminal receipts are copied,
 * not consumed; release_wait acknowledges delivery. Repeated collection
 * may redeliver unacknowledged receipts. Scope is one scheduler lifetime;
 * abort/destroy loses receipts. No callbacks, persistence or mailbox claim.
 * At most 64 receipts per call and one bounded scan of the slot table. */
#define ATTO_SNAPSHOT_MAX_RECEIPT_BATCH 64
typedef struct { uint64_t id,ticket,target; atto_snapshot_wait outcome; } atto_snapshot_receipt;
atto_sqlite_status atto_snapshot_scheduler_collect(atto_snapshot_scheduler *,uint64_t now,atto_snapshot_receipt *,size_t capacity,size_t *count);
#endif
