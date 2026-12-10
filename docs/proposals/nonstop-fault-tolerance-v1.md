# Transactional actor persistence

Status: proposed; not implemented or qualified.

## Scope

Define local ACID adapter, durable inbox/outbox, optimistic version checks and recovery. Distributed commit requires durable coordinator decision and participant prepare records; unresolved participants may block. Saga compensation is not ACID. SQLite local adapter must distinguish in-memory from durable acknowledgments.

## Acceptance criteria

Test disk full, torn writes, coordinator crash, duplicate commit, rollback and stale fencing token.

## Integration

Coordinate with atto-spec, atto-common-source, atto-durable-objects.atto, atto-db, atto-deploy-stack.rs, atto-formal-verification and atto-compilers-parity-testing. Preserve bounded memory, cancellation cleanup and zero-GC-capable AOT where applicable. No production guarantee until implementation and exact-head qualification.
