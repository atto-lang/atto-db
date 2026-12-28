# Fixed-width scalar mapping layout

A separate immutable byte source and exact-size writable destination, at most eight distinct scalar identities, eight bytes per slot. Validate all source offsets and the complete destination size before any store; copy each selected slot in target declaration order. This reference uses canonical little-endian i64 bytes, not an in-memory compiler ABI or a JSON/MessagePack encoding. The byte-copy loop uses existing caller-provided storage, but Python allocations and native backend allocation behavior are not proven absent.

The exhaustive reference covers 1,560 source and destination permutations (including empty destination) and signed boundary bytes. SMT checks bounds, disjoint slots and the 63-byte maximum index; a deliberately wrong stride is a SAT control. The distinct-buffer condition and validated offsets are premises. The separate accessor-based nominal guest is a compatibility probe, not a replacement for the direct field-projection failure.
