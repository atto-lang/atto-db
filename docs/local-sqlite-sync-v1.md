# Local SQLite and asynchronous replication v1 — candidate contract

**Status: PROPOSED / host-reference and bounded-model evidence only.** This PR advances the existing local SQLite transaction settlement work. It does not introduce a production SQLite driver, AttoLang guest API, remote service, offline-sync guarantee, or backend-parity claim. The custom ODB1 engine (#21), PostgreSQL pool/pipeline work (#43/#44), and durable-actor projection work in atto-durable-objects.atto#9 remain separate workstreams. Coordinate changefeed identity, schema/generation fences, and checkpoint ownership before sharing implementation.

## Product contract

The default local-first path is:

1. Commit application data and a durable outbox/change record in one local SQLite transaction.
2. Return local commit status to the application without waiting for the network.
3. Have an explicitly hosted synchronizer push bounded batches in the background.
4. Receive remote acknowledgements and persist them locally.
5. Pull remote changes and atomically apply data, deduplication identity, and the remote cursor.
6. Expose synchronization/conflict status separately from local transaction success.

A successful local write means **durable locally under the configured SQLite/filesystem profile**, not “replicated remotely.” A local-first application remains useful offline, but globally coordinated operations may be unavailable or provisional until the server validates them.

## Responsibilities and Mini boundary

- `atto-db` owns portable database, transaction, outbox, changefeed, and replication protocol contracts plus engine adapters.
- Compiler backends own host I/O/SQLite bindings and must expose explicit filesystem/network capabilities. No implicit filesystem path or network permission is granted.
- Actor-enabled Atto runtimes may host a bounded `sync_actor` and connection actors. Network waits suspend work; they must not pin scheduler carriers or hold SQLite write transactions.
- `atto-source.mini` is actor-free and has no mandatory scheduler, event loop, or worker threads. It may use local SQLite and an explicit caller-driven `sync_once()` / blocking or async host API if admitted by its profile; it must not acquire a hidden background actor runtime. Any optional future background executor is a separately specified capability.
- SQLite connection/statement/transaction handles and borrowed row buffers are confined capabilities, not ordinary transferable actor DATA. One bounded writer gateway per database instance is the default; readers use scoped snapshots.

## Local atomic settlement

A single SQLite transaction persists the business mutation, immutable operation receipt (operation ID, canonical request identity and result), ordered local change record, and outbox entry. Their all-or-nothing relation is the core safety invariant.

- Operation IDs are scoped by tenant/database and operation namespace. The same ID plus the same canonical request returns the stored result; the same ID with a different request is an identity collision.
- Publish only after COMMIT. A rolled-back transaction publishes nothing.
- Cancellation before commit may roll back. If commit outcome is uncertain, report `Unknown` and reconcile the durable receipt after reopening; never report rollback or repeat a non-idempotent effect automatically.
- Receipts live at least as long as the advertised retry horizon. External effects require a transactional outbox and an idempotent receiver; SQLite cannot atomically commit an unrelated remote side effect.
- Use prepared statements, typed parameters, strict codecs, exact decimal representations, permission-scoped paths, explicit close/finalize, and deterministic cleanup.
- WAL mode is a local-process concurrency mechanism, not a multi-machine shared database protocol. Do not copy or sync live `.db`, `-wal`, or `-shm` files between hosts.
- Require a maintained SQLite build, verified WAL mode, `synchronous=FULL`, and foreign keys on each connection where applicable. Qualify supported filesystems/VFS; durability still assumes truthful storage flushes. Do not describe process-kill tests as power-loss tests.

## Remote push protocol

Each outbox operation carries a stable `operation_id`, tenant/database namespace, schema version, canonical request digest, base revision (or expected row version), operation kind, and payload.

The remote receiver must atomically persist, in one remote transaction:

1. the authorized business mutation (or a durable conflict result),
2. the idempotency receipt bound to the exact request digest, and
3. an ordered remote changefeed event for accepted mutations.

The response includes the immutable receipt/result and resulting remote revision. If the response is lost after commit, the client retries the same operation ID and digest; the receiver returns the prior result without applying a second effect. A different digest under the same ID is a conflict, never a new operation.

Default concurrency is optimistic compare-and-swap on an expected row/entity version. Stale writes return a typed conflict; they are not silently overwritten. Last-write-wins is an explicit opt-in policy only for fields where wall-clock ordering and data loss are acceptable. CRDTs are type-specific opt-ins, not the default database semantics. Deletes use tombstones until every relevant replication cursor has advanced beyond the retention horizon.

The first protocol version should prefer per-operation receipts inside bounded batches. A batch may return accepted, conflict, rejected, or unknown per operation; it must not imply all-or-nothing batch atomicity unless the remote adapter actually guarantees it. Every retry is idempotent. Unknown outcomes are reconciled by querying/replaying the same operation ID, not by minting a new one.

## Remote pull protocol and checkpoints

- A snapshot and its committed high-water mark (HWM) are captured in the **same consistent read transaction**.
- The client installs that snapshot and cursor atomically. It then requests change entries strictly after the HWM.
- Each change has a stable event/operation identity, monotonic sequence within its declared stream, schema version, and payload/tombstone.
- Applying remote data, recording event deduplication, and advancing the durable cursor happen in one local transaction. Cursor advancement before data application is forbidden.
- Delivery is at least once. Replaying an already-applied event is harmless; never claim exactly-once network delivery.
- A cursor older than the server's retention watermark returns `ResnapshotRequired`; the client must install a new consistent snapshot. It must never silently skip a gap.
- Checkpoints are monotonic and scoped to a stable stream/tenant/schema generation. A reset, schema incompatibility, or ownership-epoch change requires an explicit resnapshot/reconciliation path.
- Nonparticipating external SQLite writers do not automatically enter the changefeed. Triggers or protocol-participating writers are required for complete row-level coverage.
- No cross-database atomic transaction or global ordering is promised.

## Conflict and schema policy

Conflict results preserve the local pending operation and enough server state to resolve it. Supported resolution choices must be explicit: retry after user/domain merge using a new operation ID, accept remote state, or a declared deterministic merge function. Never rewrite the original request digest or reuse its operation ID for a different payload.

Schema changes use versioned, monotonic migration identifiers and checksums. The client pauses incompatible push/pull, runs a local migration transaction, and resumes only after the server declares a compatible schema window. Unknown fields and incompatible major schema versions fail closed; do not silently coerce or drop data. Schema rollout and rollback are separate from ordinary row conflict resolution.

## Resource, security, and scheduling rules

- Outbox, in-flight batch, response bytes, changefeed page, and per-subscriber backlog all have independent hard limits.
- Full queues apply backpressure; they do not allocate without bound or discard unacknowledged operations.
- Retry uses bounded exponential backoff with jitter, cancellation, and an overall retry budget. Offline state is not a fatal local-database error.
- A network timeout does not prove the server rolled back. Reconcile by operation ID.
- The sync engine uses explicit network and database capabilities, authenticated tenant/replica identity, transport security, and least privilege. Never put credentials or privileged connection handles in ordinary actor messages or logs.
- Do not hold a SQLite write transaction while awaiting the network. Do not block actor scheduler carriers on network I/O. Database writer contention must not starve unrelated actors or reads.
- A local device/replica identity is stable and unique; restore/clone workflows must rotate or explicitly rebind it to avoid two devices sharing a checkpoint identity.

## Candidate Atto-facing surface (not yet implemented)

The API should distinguish local completion from remote convergence. Names below are illustrative pending the normative `atto-spec` and actual backend admission:

```atto
let db = await LocalDatabase.open(path = "./data/app.sqlite")
let tx_result = await db.transaction(|tx| {
    tx.documents.put(document)
})

let sync = await SyncEngine.open(db, remote = remote_endpoint)
let status = await sync.status()
let requested = await sync.sync_once()
let settled = await sync.await_synced(tx_result.operation_id)
```

Possible status values: `Offline`, `Idle`, `Pushing`, `Pulling`, `Conflict(count)`, `Backpressured`, `NeedsResnapshot`, and `Failed(retryable, error)`. `await_synced` waits for one operation's remote receipt; it is never implied by a successful local transaction. Actor-enabled profiles may provide background lifecycle management. Mini must remain explicit/caller-driven unless its capability profile is separately changed.

## Conformance and evidence targets

### Local SQLite

DB-01 commit/reopen; DB-02 precommit process kill; DB-03 postcommit lost response; DB-04 duplicate matching request; DB-05 same ID/different digest; DB-06 reader snapshot; DB-07 rollback never publishes; DB-08 unknown commit reconciliation; DB-09 disk-full/I/O fault; DB-10 backup/restore/integrity; DB-11 cursor/statement lifetime rejection; DB-12 permission denial; DB-13 WAL/VFS/profile admission; DB-14 bounded writer/read progress.

### Replication

SYNC-01 local commit succeeds offline; SYNC-02 outbox mutation atomic with data; SYNC-03 lost remote ACK and idempotent replay; SYNC-04 operation-ID payload collision; SYNC-05 stale-version conflict; SYNC-06 snapshot/HWM race; SYNC-07 apply+dedupe+cursor atomicity; SYNC-08 duplicate event delivery; SYNC-09 retention gap requires resnapshot; SYNC-10 schema-version incompatibility; SYNC-11 bounded queue/backpressure; SYNC-12 retry cancellation and budget; SYNC-13 tenant/replica isolation; SYNC-14 restore/clone identity rotation; SYNC-15 no network wait inside local transaction; SYNC-16 scheduler fairness under busy writer; SYNC-17 tombstone retention; SYNC-18 server result reconciliation after unknown outcome.

Every applicable backend is independently gated. Java, LLVM, .NET, Forge, Cranelift, Rust, Wasmtime, WASM and JS require exact compiler tree/toolchain/runtime receipts and actual guest execution. Browser, Mini, embedded and HDL profiles need explicit storage/network capability admission; unsupported profiles report `unsupported`, not emulation. Host models and C harnesses are not Atto guest evidence.

## Bounded formal/reference model

Run:

```sh
node reference/sqlite-settlement-model.mjs
node reference/sqlite-replication-model.mjs
```

The settlement model abstracts two operation IDs, two positive payload choices, one pending writer, atomic commit, crash/restart and one subscriber checkpoint. The replication model exercises local outbox admission, remote idempotency, lost-ACK retry, request-digest collision, optimistic concurrency conflict, snapshot/HWM consistency, event application/cursor ordering, retention gaps and bounded admission. Five deliberately unsafe mutations are required to be rejected: duplicate remote effect, stale overwrite, cursor-before-apply, silent retention gap, and operation-ID payload collision.

These are finite reference models, not SQLite, OS, transport, compiler, or remote-server implementations. They do not prove unbounded correctness, liveness/fairness, hardware power-loss durability, Byzantine server behavior, arbitrary payload correctness, or physical backend refinement. The native C host smoke harness separately tests selected SQLite process-crash/reopen behavior; it is not an actual `.atto` guest test or physical power-loss test.

## Next implementation gates

1. Pin and qualify the SQLite library/VFS profile and create the production local adapter with transactional outbox/changefeed.
2. Define the versioned wire envelope and remote receiver transaction/idempotency contract, with a PostgreSQL adapter first.
3. Implement a standalone pull/push client with durable cursor and explicit `sync_once()`; add hosted actor lifecycle only in actor-enabled profiles.
4. Integrate real local SQLite + remote PostgreSQL multi-process tests, lost-response injection, stale-write conflicts, cursor restart, compaction/resnapshot, schema migration and tenant isolation.
5. Add a shared conformance corpus and independently execute guest tests on each backend before claiming parity or promoting this contract.


## Executable host adapter slice (current PR branch)

The branch now includes a C/SQLite host-reference adapter under `native/sqlite_local_store.{h,c}`. It opens a local SQLite database with verified WAL mode, `synchronous=FULL`, and foreign keys; performs optimistic-version key/value writes in one `BEGIN IMMEDIATE` transaction with operation digest receipt, ordered change entry, and pending outbox row; exposes local reads; exposes the oldest unacknowledged outbox item; persists acknowledgements; and applies remote events with digest deduplication and cursor advancement in one transaction. Ambiguous COMMIT errors return `ATTO_SQLITE_UNKNOWN` for caller reconciliation. The matching C host test covers local commit, same-operation replay, digest collision, stale revision, local read, outbox read/ack, cursor gap, remote duplicate/collision and close/reopen persistence.

The branch also includes `native/postgres/001-local-first-replication.sql`, a PostgreSQL 17 receiver reference. It serializes each tenant's sequence allocation, performs expected-revision checks, atomically writes the record, idempotency receipt and ordered change event, returns the original result on same-digest retry, rejects ID/digest collisions, and exposes ordered change reads. Its disposable integration SQL tests first apply, lost-response replay, operation-ID collision, stale revision and changefeed read. This is a reference host-side receiver, not yet a hardened multi-tenant production service: authentication/authorization, row-level security policy, schema-version negotiation, consumer checkpoint/retention, rate limits, audit logging, and network transport remain outside this migration.

CI now compiles the SQLite adapter with GCC warnings-as-errors and ASan/UBSan, then starts disposable PostgreSQL 17 and executes the receiver migration and SQL assertions. The PR must remain Draft until those exact-head jobs actually execute and pass. No Atto guest bindings, automatic background sync client, remote transport, or cross-backend guest conformance is implemented by this host slice. The remote-view snapshot installation API is not a durable backup of the local store.

### Volatile memory mode and receipt hardening

`atto_sqlite_open_memory` explicitly opens a private in-memory SQLite database using MEMORY journal mode. Its successful transactions are atomic in the lifetime of the connection, not durable across close or crash. The disk API retains mandatory WAL and FULL synchronous admission. The host reference assumes a single owner serializes all API calls; FULLMUTEX alone does not serialize multi-statement transactions. No actor-owner enforcement, periodic backup scheduler, bounded sync driver, or compiler-owned guest bridge is claimed. Local duplicate receipts compare the original key, expected version and exact payload as well as digest and return the original sequence. Remote duplicate checks additionally verify key and version; the supplied digest must still be authenticated and bind the full remote payload. Empty blobs are represented as zero-length BLOB rather than SQL NULL. Sequence exhaustion fails closed. On ambiguous COMMIT error, attempt to roll back an active transaction and return UNKNOWN; durable callers must close/reopen and reconcile. Test-only reference, not a general SQL or production synchronization API.

### Explicit bounded durable snapshot (host reference)

`atto_sqlite_snapshot_to_disk(memory, disk, max_pages)` replaces a designated disk snapshot store using SQLite's online backup transaction. It requires exclusive caller ownership of both handles, a volatile source and WAL/FULL disk destination. A single copy attempt is bounded by page count; incomplete attempts finish/rollback and return backpressure, preserving the previous snapshot. This limit is not a wall-clock deadline. The snapshot includes local records, receipts, outbox, remote view and cursor; it is not a multi-machine replication operation. Destination must be a dedicated snapshot, never a live writable database. Successful memory commits after the snapshot are not durable until a later successful snapshot. The caller must provide an authorized path and durable filesystem; file creation/directory durability, power-loss behavior, multi-process exclusion, scheduled backup and runtime cancellation are not certified. On UNKNOWN close/reopen the snapshot and reconcile before use. CI explicitly checks the actual checkout SHA. Host tests cover initial snapshot, mutation after snapshot, one-page budget abort preserving the old durable image, outbox/cursor recovery and later successful replacement.

### Bounded outbox admission

`atto_sqlite_put_bounded(..., max_pending)` checks the number of unacknowledged operations inside the same BEGIN IMMEDIATE transaction as the mutation. Duplicate replay is checked before admission, and a full queue returns BACKPRESSURE without modifying business state or receipts. Acknowledgements release capacity. This is an opt-in count bound, not a byte or disk-space bound: unbounded `put` is retained for compatibility, and all participating writers must use the same configured cap for a store-wide guarantee. Receipt retention, payload limits, actor parking and remote acknowledgement authentication remain open.

### Restore, byte admission and replay identity

`atto_sqlite_restore_memory` publishes a fresh volatile handle only after a complete page-bounded copy from a dedicated trusted disk snapshot. Failure returns a null handle; subsequent in-memory writes do not change the disk source. `atto_sqlite_put_limited` applies pending operation count and aggregate pending payload-byte limits atomically; replay remains available at capacity, and acknowledgement releases payload budget. These opt-in limits exclude metadata, retained history, SQLite overhead and nonparticipating writers. Incoming SQLite replay now retains exact payload evidence with the inbox, cascading deletion on snapshot installation. Legacy inbox entries without payload evidence fail closed on replay. PostgreSQL independently retains key and SHA-256 payload fingerprint with its operation receipt, even after changefeed compaction; changed key, expected revision or payload is not a replay even with identical caller digest. Legacy PostgreSQL receipts lacking independent identity evidence fail closed and require explicit reconciliation. Neither mechanism authenticates the caller or authorizes the tenant. No network adapter, actor ownership enforcement or compiler guest qualification is claimed.

### Native ABI refinement gate (host only)

`reference/sqlite-abi-refinement.py` independently explores small abstract record/receipt/outbox states and compares every outgoing transition with the real C/SQLite adapter through its shared-library ABI. Count-only pressure, byte-only pressure, combined budgets, zero-byte payloads, matching and changed replay, acknowledgements, readback and oldest pending event ordering are checked. Backend implementers should execute equivalent cases through compiler-owned, capability-scoped guest bindings; the ctypes gate is not evidence of any Atto compiler backend or unbounded refinement.

### One-operation asynchronous push reference

`reference/sqlite-sync-pump.mjs` admits one active push per pump, with an explicit payload-byte ceiling, copies payload ownership before suspension, and never intentionally holds a store transaction across the transport await. It handles lost responses as UNKNOWN, checks owner incarnation again after suspension, and accepts only matching authenticated applied/duplicate receipts. Its trusted host store interface must expose a **durable** pending head (never a volatile-only operation), atomically compare owner incarnation and identity while persisting the ACK, and enforce all limits before allocating or decoding network data. The injected transport and verifier are test seams, not an implemented authenticated network service; the fake store is not a SQLite binding. Tests exercise cancellation, stale owner, forged/mismatched receipt, conflict, lost response, busy admission, payload ceiling and mutable request isolation. This is host reference behavior, not actual guest execution or production authentication.

### Durable push store seam

`atto_sqlite_next_durable_outbox` rejects volatile handles and checks payload size before allocating the caller-owned event. `atto_sqlite_ack_durable_head` atomically verifies exact operation identity (id, digest, key, version, payload), oldest pending local sequence, and strictly increasing remote sequence for one dedicated remote stream, writes a durable receipt and settles the outbox. Duplicate matching ACK is idempotent after reopen; a legacy ACK without sequence evidence fails closed. Trusted runtime must authenticate complete receipt, stream and owner incarnation before calling; these are not cryptographic or actor authorization checks. The legacy acknowledgement API must not be mixed with the new path. Do not overwrite a live synchronization database with a stale snapshot; memory-to-disk snapshot replacement is a distinct operation. No network driver or guest binding is claimed.

The native ACK failure test injects a SQLite trigger abort on the second statement after receipt insertion; verifies both receipt and outbox settlement rolled back; then forks a real worker, kills it after successful durable ACK commit but before the response, reopens and verifies exactly one receipt and an idempotent replay. Strict GCC and ASan/UBSan executed locally on the verified blobs. This is process-death and statement-failure evidence, not power-loss or actual network crash testing.

### Native owner gate (serialized trusted host only)

The disk-only gate owns a real SQLite store, checks tenant/actor/incarnation/issuer, retains a private pending event and hands the transport a separate copy, binds one outstanding ticket to the runtime-unique gate ID, and prevents cancellation or retirement from freeing the gate before the transport drains. An authenticated matching receipt invokes the atomic durable ACK implementation. This assumes a trusted serialized runtime, unique nonreused issuer/gate IDs, exclusive path ownership, valid caller buffers, and trusted authentication/transport retirement. It does not enforce global fencing between concurrently opened gates, network authentication, a total allocation bound, or thread safety. The receipt argument is a host-normalized identity reconstructed from a verified receipt, not raw network input. The caller must release copied events. The gate status and SQLite operation status are separate. Strict native and sanitizer test execution verified foreign/stale denial, cancellation, mutated payload isolation, retire/drain, reopening and durable ACK. No guest binding or production provider claim.
