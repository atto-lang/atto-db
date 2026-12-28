#ifndef ATTO_SQLITE_OWNED_GATE_H
#define ATTO_SQLITE_OWNED_GATE_H
#include "sqlite_local_store.h"
typedef struct atto_sqlite_gate atto_sqlite_gate;
/* Trusted runtime identities; positive signed-63 fields, unique issuer/gate_id. */
typedef struct { uint64_t tenant,actor,incarnation,issuer; } atto_sqlite_owner;
typedef struct { uint64_t gate_id,serial; } atto_sqlite_ticket;
typedef enum { GATE_OK,GATE_FOREIGN,GATE_RETIRED,GATE_BUSY,GATE_STALE,GATE_CANCELLED,GATE_EXHAUSTED,GATE_STORE,GATE_INVALID,GATE_IDLE,GATE_PRESSURE } atto_gate_status;
/* All calls serialized by the owning runtime, including close; no guest raw pointers.
 * The gate owns its store and claims a strictly newer persistent incarnation.
 * The runtime allocates gate_id and authenticates ownership; no election here. */
atto_gate_status atto_gate_open(atto_sqlite_owner,uint64_t,const char *,atto_sqlite_gate **);
atto_gate_status atto_gate_put(atto_sqlite_gate *,atto_sqlite_owner,const char *,const uint8_t[32],const char *,int64_t,const void *,size_t,int64_t,int64_t,atto_sqlite_result *);
atto_gate_status atto_gate_begin(atto_sqlite_gate *,atto_sqlite_owner,size_t,atto_sqlite_ticket *,atto_sqlite_outbox_event *);
atto_gate_status atto_gate_cancel(atto_sqlite_gate *,atto_sqlite_owner,atto_sqlite_ticket);
/* Only trusted transport retirement calls this. receipt is already authenticated;
 * compare its complete identity to the retained pending event. NULL means lost/invalid response. */
atto_gate_status atto_gate_finish(atto_sqlite_gate *,atto_sqlite_owner,atto_sqlite_ticket,const atto_sqlite_outbox_event *,int64_t,atto_sqlite_status *);
atto_gate_status atto_gate_retire(atto_sqlite_gate *,atto_sqlite_owner);
/* Cannot free while transport flight is outstanding; retire, drain, then destroy. */
atto_gate_status atto_gate_destroy(atto_sqlite_gate **,atto_sqlite_owner);
#endif
