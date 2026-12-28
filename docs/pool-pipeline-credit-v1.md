# Bounded async database admission and pipeline credit (draft)

Extend [PostgreSQL pool admission #7](https://github.com/atto-lang/atto-db/issues/7) rather than introduce another pool. Portable abstractions remain here; PostgreSQL wire implementation and ORM are separate layers. Inspiration: [Vert.x SQL client](https://vertx.io/docs/vertx-pg-client/java/).

Use independent connection, waiter, command and retained-byte budgets. Suspended acquisition does not occupy an OS carrier; failure returns owned input under current semantics. A transaction leases one connection exclusively until commit/rollback and protocol quiescence. Pipelining is opt-in for compatible commands, bounded by credits, and responses are correlated in protocol order. A logical timeout cannot make a connection reusable until the driver proves protocol resynchronization or closes it. Do not retry non-idempotent commands silently.

Acceptance: real PostgreSQL, pool size 1, concurrent waiters with cancellation; transaction rollback and tenant/session state reset; pipelined error followed by valid query; disconnect and timeout reclaim all credits; unrelated actor progresses. Compare single vs multiple queries and Fortunes-style workload with actual database, parameter binding, proper escaping and same output. Measure queue delay separately from DB time. No database support claim.
