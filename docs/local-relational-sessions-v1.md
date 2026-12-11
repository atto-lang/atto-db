# Local relational sessions and live cursors — candidate v1

Status: proposed API contract and executable SQLite host reference. Not normative Atto syntax, a production SQLite adapter, or compiled guest parity.

## Ownership and API

Prefer library types over new keywords. Candidate names (not compiler-supported signatures): DataSession, Table<T>, Cursor<T>, LiveCursor<T>, Transaction, and Change<T>. Sessions are actor-confined resource capabilities; tables are scoped handles, not global work areas. Transactions and borrowed row views cannot cross actor mailboxes or escape their owners. Owned typed records may be transferred under existing ownership rules. Closing or cancelling a cursor must release statements, read snapshots, and subscription capacity. Do not hold a write transaction across unrelated suspension or network I/O.

Reuse the schema and typed parameter/result rules from atto-source.java #2137; no separate SQL grammar or implicit DTO mapping. A cursor yields typed rows, deterministic ordering requires an explicit total ORDER BY (including a unique tie-breaker), and SQL NULL is distinct from missing data. Use prepared SQL and declared schema rather than concatenated values. A session binds one database identity, schema generation and owner; no ambient access to arbitrary paths or cross-tenant rows.

## Snapshot and changefeed

Initial query results and the committed high-water mark MUST be read from one consistent SQLite read transaction. A later pull begins strictly after that mark. A successful batch advances its cursor only after applying every accepted change; a gap invalidates the subscription and requires a new consistent snapshot. Filter membership changes must emit removal or insertion as appropriate. Re-evaluate the query when a change cannot be safely interpreted as a row delta (joins, aggregates, ordering or LIMIT). Multi-row transactions require grouped publication or an explicit transaction-consistent requery; do not expose a partial transaction as a committed query result.

The feed is distinct from a transport outbox (which may be acknowledged and pruned), and from a domain event journal. A production provider must implement retention floor, stream and schema generation, stable transaction identity, authenticated tenant scoping, bounded subscriber backlog/rows/bytes, and explicit resnapshot on expiration. Nonparticipating writers are not automatically covered. Use the same transaction for mutation and change recording; never publish rollback. Durable subscribers require atomic projection and cursor settlement, not merely an in-process iterator.

## Persistence policy

Reuse atto-db #45 and #49, including their bounded writer, snapshot driver, durable receipt and optional remote settlement boundaries. Ordinary in-memory commit is volatile. Memory plus disk snapshots permits loss after the last durable cut. Disk WAL commit has local durability under the admitted VFS/filesystem profile. Remote convergence is separate from local commit. A define durable actor must use runtime-managed durable storage as specified in atto-spec #63; user-provided load/save hooks belong to persistent actors. Actor state, relational updates and outbox must commit atomically when an application requests that guarantee; no claim that the existing independently owned stores already provide such an API.

## Executed narrow reference

Run:
    python -m unittest discover -s tests -p test_live_cursor_reference.py
    python -O -m unittest discover -s tests -p test_live_cursor_reference.py

The test uses a disposable SQLite WAL database with two connections and a fixed single-table integer predicate. A real commit is interleaved between reading rows and reading the watermark, verifying a consistent cut. It checks rollback, gap and page-limit rejection and exhausts 4096 histories of three single-row actions (12288 mutation/rollback steps, 24576 comparisons per run). It compares incremental reconstruction to a fresh SQL query and a fresh consistent cut. The reference deliberately has no compaction, schema change, multi-row transaction publication, production driver, crash recovery, ownership enforcement, remote synchronization, or actual compiler-generated code. It is not a general SQL incremental-view algorithm.

## Integration and acceptance

- Existing native sqlite_local_store and scheduled snapshot driver remain canonical; no alternate storage provider introduced.
- atto-poc/atto-durable-objects.atto #9 is the actor projection reference, not a replacement query/session API. Preserve its ownership and fencing rules.
- Existing legacy ODB1 WAL/shard proposals remain separate storage-engine work; reconcile if a future adapter shares those interfaces.
- Next: test transaction-group publication, retention and generation invalidation, bounded snapshot and delta resources; then wire the typed SQL checker into the parser/typechecker and execute guest programs against the canonical host on Java and Rust before expanding to LLVM, Forge, .NET, Cranelift and Wasm profiles. Every profile reports actual compiled guest evidence separately from host tests.

## Wave 2: grouped publication and cursor recovery

The additive `test_live_cursor_group_reference.py` uses a separate disposable database with explicit mutation groups, one monotonic sequence per committed group, and a projection plus sequence saved in the same SQLite transaction. It tests 1024 histories / 2048 two-row transactions / 10240 comparisons per execution, an injected exception between projection and cursor update with reopen, and rejection of retention, generation and missing-group mismatches. Group limits and two-key fixture domain are explicit. No production schema, authorization, sequence-exhaustion, malformed persisted payload, OS-process crash or power-loss claim. Test reset deliberately resets counters only between independent histories.

The separate abstract model `test_live_cursor_model.py` explores all 3555 states and 35550 transitions within a two-row, three-commit, two-generation bound. Projection/cursor split, ignored retention, and ignored generation mutant variants are detected. This is bounded exhaustive model checking, not a general theorem or a refinement proof of the full provider.

Run both modes for all three files:
    python -m unittest discover -s tests -p 'test_live_cursor*.py'
    python -O -m unittest discover -s tests -p 'test_live_cursor*.py'

Both executed locally on SQLite 3.46.1, eight tests per mode. Test blobs: grouped reference 290d7dd69b31436f283bb91abae2667914bab3f7, model 623070ad71ed4f9f15087e8e1ce0adc6ff59edc6. Actual compiler integration, durable actor state mutation in the same transaction, arbitrary query semantics, concurrent consumers and authenticated stream identities remain unqualified.
