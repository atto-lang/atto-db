# Cranelift direct named arithmetic guests

This suite intentionally puts all expressions in the public `main` body.
It avoids private helper functions and therefore the separate
`parse_plain_helpers` frontend path that rejected the prior named-arithmetic
source. Each output is calculated by the guest with `Integer.mod`; wider
payload bytes use recursively composed exact quotient:
`(x - Integer.mod(x,256))/256`.

The 84 golden bytes include immediate values, MessagePack tag bytes and
payload bytes. Four extra tests cover negative remainder, negative modulus,
the signed MIN / -1 remainder boundary, and a MIN divisor. A zero divisor
must fail with no guest output. The compiler is pinned to Cranelift
692070f5b2d46bfce68d3493b45c2ec735a20a52 / tree
0749359df2311b42ea0dc8f1a3e3aa4dca81c0ed. This is a targeted feature
qualification, not a full source-parser grammar fix or general cross-backend
named-intrinsic parity claim.
