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
