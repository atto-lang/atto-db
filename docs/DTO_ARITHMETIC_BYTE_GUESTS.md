# Canonical arithmetic byte guest lane

The 84 original integer-byte identities and expected bytes are retained.
The arithmetic generator uses the same tag/width helper and input values,
but replaces bit operations with named Integer.rem/mod and truncating
division, using 0..7 explicit quotient steps. A separate independent
Python encoder validates both field byte strings and the exact manifest.
CI compares the arithmetic manifest with the original bitwise manifest.

The proof composes the existing universally quantified one-step bitvector
result (encoded as UNSAT counterexample queries) across eight byte positions.
It does not establish compiler lowering correctness. Actual guest execution
on the same pinned LLVM, Forge and Cranelift revisions is mandatory.
The original bitwise diagnostics and qualification remain distinct.
No buffer writer, guest heap allocation, or database durability is certified.
