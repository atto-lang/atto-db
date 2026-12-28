; PostgreSQL base-10000 grouping arithmetic, unbounded nonnegative coefficients.
; One-step lemmas only, not a proof of PostgreSQL or the reference implementation.
(set-logic QF_LIA)
(declare-const n Int)
(declare-const q Int)
(declare-const r Int)
(declare-const q2 Int)
(declare-const r2 Int)
(assert (and (>= n 0) (>= q 0) (>= r 0) (< r 10000) (= n (+ (* 10000 q) r))))
; Exact quotient and remainder; every step reconstructs the coefficient.
(push)(assert (or (distinct (div n 10000) q) (distinct (mod n 10000) r)))(check-sat)(pop)
; Canonical group decomposition is unique.
(push)(assert (and (>= q2 0) (>= r2 0) (< r2 10000) (= n (+ (* 10000 q2) r2))))(assert (or (distinct q q2) (distinct r r2)))(check-sat)(pop)
; Nonzero magnitude strictly decreases upon stripping one base-10000 group.
(push)(assert (> n 0))(assert (>= q n))(check-sat)(pop)
; For scale padding 1,2,3, the least significant group retains the pad.
(push)(assert (= (mod n 10) 0))(assert (distinct (mod r 10) 0))(check-sat)(pop)
(push)(assert (= (mod n 100) 0))(assert (distinct (mod r 100) 0))(check-sat)(pop)
(push)(assert (= (mod n 1000) 0))(assert (distinct (mod r 1000) 0))(check-sat)(pop)
; Trailing zero group removal is an exact radix shift.
(push)(assert (= r 0))(assert (distinct n (* 10000 q)))(check-sat)(pop)
; Missing digit bound allows an alternate decomposition.
(push)(assert (= n 10000))(assert (= q2 0))(assert (= r2 10000))(assert (= n (+ (* 10000 q2) r2)))(assert (distinct q q2))(check-sat)(pop)
; Dropping a nonzero group would lose information.
(push)(assert (> r 0))(assert (distinct n (* 10000 q)))(check-sat)(pop)
; Missing padding condition permits a nonzero residual decimal digit.
(push)(assert (= r 1))(assert (distinct (mod n 10) 0))(check-sat)(pop)
