; Candidate signed-i64 coefficient rescaling with explicit round-half-even.
; Reduce scale in ONE division by 10^k (1 <= k <= 18), never repeated rounding.
; Mathematical model: magnitude in [0,2^63], quotient/remainder nonnegative.
; This proves arithmetic lemmas, not production lowering or a ratified ABI.
(set-logic QF_LIA)
(declare-const q Int)
(declare-const r Int)
(declare-const d Int)
(declare-const neg Bool)
(assert (and (<= 0 q) (<= q 922337203685477580) (<= 10 d) (<= d 1000000000000000000) (= (mod d 2) 0) (<= 0 r) (< r d)))
(define-fun up () Bool (or (> (* 2 r) d) (and (= (* 2 r) d) (= (mod q 2) 1))))
(define-fun rounded () Int (+ q (ite up 1 0)))
(define-fun signed-result () Int (ite neg (- rounded) rounded))
(define-fun error () Int (ite up (- d r) r))
; The selected neighbor is nearest and error is at most half the divisor.
(push)(assert (or (< error 0) (> (* 2 error) d) (> error r) (> error (- d r))))(check-sat)(pop)
; Exact inputs are unchanged in quotient space.
(push)(assert (= r 0))(assert (distinct rounded q))(check-sat)(pop)
; Halfway cases always choose an even coefficient.
(push)(assert (= (* 2 r) d))(assert (distinct (mod rounded 2) 0))(check-sat)(pop)
; Sign restoration and doubled remainder fit signed i64.
(push)(assert (or (< signed-result (- 9223372036854775808)) (> signed-result 9223372036854775807) (> (* 2 r) 9223372036854775807)))(check-sat)(pop)
; A non-tie below the midpoint never rounds up.
(push)(assert (< (* 2 r) d))(assert up)(check-sat)(pop)
; A non-tie above the midpoint never rounds down.
(push)(assert (> (* 2 r) d))(assert (not up))(check-sat)(pop)
; Negative controls: always rounding up at ties violates evenness.
(push)(assert (= (* 2 r) d))(assert (= (mod (+ q 1) 2) 1))(check-sat)(pop)
; Truncation is strictly worse above the midpoint.
(push)(assert (> (* 2 r) d))(assert (> r error))(check-sat)(pop)
; Both tie directions are reachable (including negative sign restoration).
(push)(assert (and neg (= (* 2 r) d) (= (mod q 2) 1) up))(check-sat)(pop)
(push)(assert (and (not neg) (= (* 2 r) d) (= (mod q 2) 0) (not up)))(check-sat)(pop)
