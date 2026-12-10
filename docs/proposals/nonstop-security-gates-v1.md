# Transaction safety

Normative proposed security gates; not implementation evidence.

Atomically compare fencing token and mutate within storage transaction; persist prepare and decision before acknowledgments. Never heuristically commit prepared transactions on timeout. Explicitly distinguish process crash from power loss and require configured fsync durability.

Acceptance: executable positive and negative controls, exact-head CI, no unsupported capability reported as pass.
