# DTO operator diagnostic suite

Ten isolated positive scalar guests separate baseline, conditional forms, helper
calls, mask, logical shift and combined shift/mask. They retain the original
84-case byte extraction corpus unchanged. All ten cases must run and match
their expected values; failures are diagnostic and do not certify a backend.
The compiler pins match the previous executed native byte matrix.

The separate bitvector SMT model proves the low-byte equivalence of logical
and arithmetic right shift for all i64 bit patterns and shifts 0..56, including
all byte-aligned shifts in that interval. SAT controls show the equivalence
fails at shift 57 or when the mask is omitted. This establishes a candidate
lowering identity, not a claim about actual AttoLang syntax or backend codegen.
No parser or compiler behavior is changed here.
