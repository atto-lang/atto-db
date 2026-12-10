; Candidate signed i64 coefficient, scale 0..18, exact numeric value.
; Canonical form removes trailing zeros while scale > 0. Zero becomes (0,0).
; Mathematical model, not a compiler refinement or ratified ABI.
(set-logic QF_LIA)
(declare-const x Int)
(declare-const y Int)
(declare-const sx Int)
(declare-const sy Int)
(define-fun bounded ((n Int)) Bool (and (<= (- 9223372036854775808) n) (<= n 9223372036854775807)))
(define-fun canonical ((n Int) (s Int)) Bool (and (bounded n) (<= 0 s) (<= s 18) (or (= s 0) (distinct (mod n 10) 0))))
; Each admitted normalization step has an exact and representable quotient.
(push)(assert (bounded x))(assert (= (mod x 10) 0))(assert (or (not (bounded (div x 10))) (distinct (* 10 (div x 10)) x)))(check-sat)(pop)
; The scale strictly decreases and remains within its domain.
(push)(assert (and (> sx 0) (<= sx 18)))(assert (or (< (- sx 1) 0) (>= (- sx 1) sx)))(check-sat)(pop)
; Canonical zero cannot have nonzero scale.
(push)(assert (canonical 0 sx))(assert (distinct sx 0))(check-sat)(pop)
; Same-scale equality implies identical coefficients.
(push)(assert (canonical x sx))(assert (canonical y sx))(assert (= x y))(assert (distinct x y))(check-sat)(pop)
; All unequal-scale cases are covered by swapping the operands if necessary.
; Gap 1: equality would force the higher-scale coefficient to end in zero.
(push)(assert (canonical x sx))(assert (canonical y sy))(assert (= sy (+ sx 1)))(assert (= y (* 10 x)))(check-sat)(pop)
; Gap 2: equality would force the higher-scale coefficient to end in zero.
(push)(assert (canonical x sx))(assert (canonical y sy))(assert (= sy (+ sx 2)))(assert (= y (* 100 x)))(check-sat)(pop)
; Gap 3: equality would force the higher-scale coefficient to end in zero.
(push)(assert (canonical x sx))(assert (canonical y sy))(assert (= sy (+ sx 3)))(assert (= y (* 1000 x)))(check-sat)(pop)
; Gap 4: equality would force the higher-scale coefficient to end in zero.
(push)(assert (canonical x sx))(assert (canonical y sy))(assert (= sy (+ sx 4)))(assert (= y (* 10000 x)))(check-sat)(pop)
; Gap 5: equality would force the higher-scale coefficient to end in zero.
(push)(assert (canonical x sx))(assert (canonical y sy))(assert (= sy (+ sx 5)))(assert (= y (* 100000 x)))(check-sat)(pop)
; Gap 6: equality would force the higher-scale coefficient to end in zero.
(push)(assert (canonical x sx))(assert (canonical y sy))(assert (= sy (+ sx 6)))(assert (= y (* 1000000 x)))(check-sat)(pop)
; Gap 7: equality would force the higher-scale coefficient to end in zero.
(push)(assert (canonical x sx))(assert (canonical y sy))(assert (= sy (+ sx 7)))(assert (= y (* 10000000 x)))(check-sat)(pop)
; Gap 8: equality would force the higher-scale coefficient to end in zero.
(push)(assert (canonical x sx))(assert (canonical y sy))(assert (= sy (+ sx 8)))(assert (= y (* 100000000 x)))(check-sat)(pop)
; Gap 9: equality would force the higher-scale coefficient to end in zero.
(push)(assert (canonical x sx))(assert (canonical y sy))(assert (= sy (+ sx 9)))(assert (= y (* 1000000000 x)))(check-sat)(pop)
; Gap 10: equality would force the higher-scale coefficient to end in zero.
(push)(assert (canonical x sx))(assert (canonical y sy))(assert (= sy (+ sx 10)))(assert (= y (* 10000000000 x)))(check-sat)(pop)
; Gap 11: equality would force the higher-scale coefficient to end in zero.
(push)(assert (canonical x sx))(assert (canonical y sy))(assert (= sy (+ sx 11)))(assert (= y (* 100000000000 x)))(check-sat)(pop)
; Gap 12: equality would force the higher-scale coefficient to end in zero.
(push)(assert (canonical x sx))(assert (canonical y sy))(assert (= sy (+ sx 12)))(assert (= y (* 1000000000000 x)))(check-sat)(pop)
; Gap 13: equality would force the higher-scale coefficient to end in zero.
(push)(assert (canonical x sx))(assert (canonical y sy))(assert (= sy (+ sx 13)))(assert (= y (* 10000000000000 x)))(check-sat)(pop)
; Gap 14: equality would force the higher-scale coefficient to end in zero.
(push)(assert (canonical x sx))(assert (canonical y sy))(assert (= sy (+ sx 14)))(assert (= y (* 100000000000000 x)))(check-sat)(pop)
; Gap 15: equality would force the higher-scale coefficient to end in zero.
(push)(assert (canonical x sx))(assert (canonical y sy))(assert (= sy (+ sx 15)))(assert (= y (* 1000000000000000 x)))(check-sat)(pop)
; Gap 16: equality would force the higher-scale coefficient to end in zero.
(push)(assert (canonical x sx))(assert (canonical y sy))(assert (= sy (+ sx 16)))(assert (= y (* 10000000000000000 x)))(check-sat)(pop)
; Gap 17: equality would force the higher-scale coefficient to end in zero.
(push)(assert (canonical x sx))(assert (canonical y sy))(assert (= sy (+ sx 17)))(assert (= y (* 100000000000000000 x)))(check-sat)(pop)
; Gap 18: equality would force the higher-scale coefficient to end in zero.
(push)(assert (canonical x sx))(assert (canonical y sy))(assert (= sy (+ sx 18)))(assert (= y (* 1000000000000000000 x)))(check-sat)(pop)
; Nonvacuity: minimum coefficient is canonical at scale 18.
(push)(assert (= x (- 9223372036854775808)))(assert (canonical x 18))(check-sat)(pop)
; Removing trailing-zero restriction admits two equal numeric encodings.
(push)(assert (= x 1))(assert (= y 10))(assert (= sx 0))(assert (= sy 1))(assert (= y (* 10 x)))(assert (canonical x sx))(assert (not (canonical y sy)))(check-sat)(pop)
; Removing divisibility guard allows information loss.
(push)(assert (= x (- 11)))(assert (distinct (* 10 (div x 10)) x))(check-sat)(pop)
