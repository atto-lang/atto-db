# Quotient-only scalar byte alternative

This is a third candidate source implementation, not a substitution for the
original bitwise or named-arithmetic qualification. It preserves every one
of the 84 case identities, input values, classification/width helpers and
independent golden byte labels. The source performs all byte extraction;
the host only emits bounded source and checks the results. No per-backend
source variants. The quotient-only lane tests the newer merged LLVM and
Forge compiler heads and the current Cranelift main snapshot.

For truncating signed i64 division by 256, compute q=n/256 and r=n-q*256.
The exact model (blob 77d7b15751488047f84c99e39d1fd0333dc2d515) proves the
multiply and subtract fit i64 using widened 128-bit expressions, r is in
[-255,255], it agrees with signed remainder, correction cannot underflow,
and normalized quotient and byte equal arithmetic shift and low-byte
mask. Locally checked six UNSAT and two SAT controls. The prior eight-byte
composition theorem then applies. Compiler lowering, division semantics,
production memory layout and heap allocation remain independently tested
obligations. This lane must not be used to assert named-intrinsic parity.
