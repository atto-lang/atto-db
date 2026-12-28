# Stable field identity evolution

Reference only; no schema registry, reflection, wire-name alias or migration authority.

Canonicalize each schema by stable numeric identity, rejecting duplicates before map creation. Compare the union of identities, interpreting missing fields as accepting ABSENT only. A new required field is incompatible with an old writer that lacks it; optional additions are compatible in that direction, and removing a possibly emitted field is incompatible with a closed reader. Identity changes are not guessed from names. Wire-name renames, defaults, cross-field constraints, and data migrations need separate contracts.

The host test exhaustively compares 125 schemas (three identities, each absent or one of four domains), 64 sparse rows and 15,625 ordered schema pairs. SMT obligations use arbitrary integer-indexed maps, prove aligned inclusion/witness and distinct-ID insertion commutativity, and provide a duplicate-ID overwrite counterexample. Expected output: unsat, unsat, unsat, unsat, sat, unsat. The witness premise is an admitted baseline row; no solver claim of existence for arbitrary infinite domains. Both models are reference-level, not a compiler or database refinement.
