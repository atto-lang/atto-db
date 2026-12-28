# Read completion identity refinement

A loan identity is not a read-completion identity. A new operation on the same loan needs a fresh read serial scoped by generation (and owner in a real driver). A delayed or duplicate completion must never release a newer operation's pin. Completion only removes an exact live ticket. Cancellation revokes admission; storage reclamation requires drain with no live tickets.

The finite reference uses two abstract loan slots, two generations and three issued reads per generation. Slots abstract existing admitted loans; this model does not replace the separate loan admission model. Atomic transition, authentic completion provenance, nonwrapping counters, and a single owner per generation are premises. The SMT obligations establish set-update locality, idempotence, absent-ticket no-op and fresh serial separation, with a SAT collapsed-identity control. No driver implementation, liveness, allocator, physical memory ordering, or compiler proof is claimed.
