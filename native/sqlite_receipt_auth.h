#ifndef ATTO_SQLITE_RECEIPT_AUTH_H
#define ATTO_SQLITE_RECEIPT_AUTH_H
#include "sqlite_owned_gate.h"
#define ATTO_RECEIPT_KEY_BYTES 32
#define ATTO_RECEIPT_TAG_BYTES 32
#define ATTO_RECEIPT_MAX_TEXT 4096
#define ATTO_RECEIPT_MAX_PAYLOAD (1u<<20)
/* Trusted server/host reference. Key and stream are provisioned by trusted
 * configuration, never from a guest or the received envelope. Key rotation,
 * authenticated transport, and remote incarnation admission are external. */
int atto_receipt_tag(const uint8_t key[32], const char *stream,
    atto_sqlite_owner owner, atto_sqlite_ticket ticket,
    const atto_sqlite_outbox_event *event, int64_t sequence, uint8_t tag[32]);
/* Only after transport retirement; invalid authentication drains the matching
 * ticket but never settles the store. Wrong/stale tickets never drain another. */
atto_gate_status atto_gate_finish_authenticated(atto_sqlite_gate *,atto_sqlite_owner,
    atto_sqlite_ticket,const char *stream,const uint8_t key[32],
    const atto_sqlite_outbox_event *,int64_t,const uint8_t tag[32],atto_sqlite_status *);
#endif
