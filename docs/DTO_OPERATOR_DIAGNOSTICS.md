# DTO operator diagnostic suite

Twelve isolated positive scalar guests separate baseline, conditional forms, helper
calls, mask, logical shift and combined shift/mask. They retain the original
84-case byte extraction corpus unchanged. All twelve cases must run and match
their expected values; failures are diagnostic and do not certify a backend.
The compiler pins match the previous executed native byte matrix.

The separate bitvector SMT model proves the low-byte equivalence of logical
and arithmetic right shift for all i64 bit patterns and shifts 0..56, including
all byte-aligned shifts in that interval. SAT controls show the equivalence
fails at shift 57 or when the mask is omitted. This establishes a candidate
lowering identity, not a claim about actual AttoLang syntax or backend codegen.
No parser or compiler behavior is changed here.

## Arithmetic-only candidate

Two additional fixtures exercise truncating signed division and remainder, with normalization for negative non-multiples of 256. They supplement rather than replace the original operator fixtures. The manifest gate rejects duplicate and unlisted fixture names. The separate `dto_byte_arithmetic.smt2` proves that one normalized division/remainder step equals arithmetic right shift by eight and low-byte masking for every i64 bit pattern, that the byte is in 0..255 and the quotient correction cannot underflow. Two SAT controls demonstrate the need for normalization. Repeating the step is a candidate byte extraction strategy; actual compiler integer division/remainder semantics must be qualified independently. No claim of production buffer lowering or compiler parity is made.

## Canonical operator correction (2026-12-06)

Historical 12-case results are retained at run 47670575437 (Forge 7/12,
LLVM 6/12, Cranelift 4/12). That corpus used the legacy signed `>>` and
percent remainder spelling, neither of which is a portable positive fixture.
See atto-spec language/bitwise-and-stream-operators-v1.md (blob
1cd08cbae07da5788735b50d3f1f790ad04a9c48), language/numeric-semantics-v1.md
(blob e119e569d1414dec5c08ab55b9a23d3d71feb69c), and
spec/22-canonical-removed-operators.md (blob 887b050891b6cb26f98e879fccb10f75e936cd11).
The signed shift is now `ashr`; both shift/mask cases exercise distance 8,
not the identity shift. Named `Integer.rem` and `Integer.mod` and independent
sign-filling shift each get an isolated positive guest. The arithmetic path
requires the target truncating integer quotient semantics, which remain
unqualified on these backends. All 15 diagnostics remain required; no failures
are relabeled as successes. Compiler revisions remain pinned to isolate
fixture changes; the full original 84-case byte corpus remains unchanged.
LLVM #1331 and Rust #1024/#1028 are overlapping compiler work; no duplicate
implementation is introduced here.
