# Durable receipt authority and Node wire-format candidate

This is a runnable **trusted-host reference**, not a PostgreSQL implementation, network server, deployed identity authority, or generated Atto guest. It extends the local fencing/snapshot/JNI/receipt candidate based on atto-db #45 at `520596f4e6178c845223d0789bc53251955c8386`. The receiver requires an externally authenticated principal, independently authorized monotonic incarnation claims, an externally provisioned 32-byte shared HMAC key and a dedicated trusted filesystem database. Never populate the principal from unauthenticated request fields. No election, key rotation, key secrecy against the host, revocation, or protection against restoring an obsolete database is implemented. Configuration (stream and retention caps) is pinned at open; trusted operators must not replace or modify the file behind the reference.

## Protocol

1. Claim a stream for a tenant/actor and current epoch/issuer/gate under `BEGIN IMMEDIATE`. The exact claim can replay; a different claimant requires the same tenant/actor and a strictly larger epoch.
2. Validate input sizes and the exact current fence inside the same transaction as receiver apply. Replay is checked by complete operation identity (id, record, version, digest, payload); original sequence is retained. New operations require expected version = requested version minus one. Insert operation and record atomically. Retained operation count and identity bytes are capped (not total storage, SQLite metadata, transport allocations or CPU time). No eviction is implemented; reaching the cap prevents new operations until an independently designed safe retention policy exists.
3. Sign only after successful COMMIT, with the original sequence and the current admitted owner's ticket. A signing or ambiguous commit failure is an unknown result, never an ACK. An identical retry obtains the original sequence, including after takeover. A previously admitted transaction can produce its reply after a later claim; the receiving client must still reject stale tickets/owners and enforce its local persistent fence. This is transaction linearization, not wall-clock suppression of delayed packets.
4. The native client verifies HMAC, expected stream and ticket, complete retained operation identity, and local persistent owner before durable ACK. There is no direct network transport. The legacy trusted-host completion API is still available and must not be exposed to guest code or unauthenticated inputs.

## Local evidence

- Real C/SQLite client linked with OpenSSL 3 and Python/SQLite receiver: lost reply, new incarnation, exact replay, authenticated settlement, collision, conflict, retention pressure, stream mismatch.
- 64 concurrent claim/apply histories per execution, both orderings observed. 128 seeded histories, 3,072 transitions, 13,856 assertions against an independent bounded receiver oracle and actual SQLite tables.
- Injected trigger failure after operation insertion, real post-commit SIGKILL in a separate process, reopen and original-sequence replay. Exact byte cap and post-commit signer failure recovery.
- Six-state bounded abstract model, nine transitions, five deliberate mutants rejected. Not an unbounded proof or a concurrency refinement theorem.
- Node 22 trusted-host codec uses BigInt (no unsafe numeric coercion), bounded binary buffers and timingSafeEqual. 2,048 shared independent Python/C vectors, 8,192 Node assertions plus count check. No browser/WASM, compiler import, or runtime scheduling claim.

PostgreSQL transaction port, authenticated request transport, provisioning/rotation, durable retention policy, guest integration, and hosted qualification remain open. No remote commit or PR merge is claimed for this local patch.
