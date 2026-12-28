; DTO reference theorem obligations. Arbitrary finite arity and integer value
; domains; ABSENT is distinguished by a constant. Not a compiler proof.
(set-option :timeout 10000)
(set-logic AUFLIA)
(declare-const n Int)
(declare-fun old (Int Int) Bool)
(declare-fun new (Int Int) Bool)
(declare-const baseline (Array Int Int))
(declare-const row (Array Int Int))
(declare-const j Int)
(declare-const x Int)
(define-fun valid ((i Int)) Bool (and (<= 0 i) (< i n)))
(define-fun admitted-old ((r (Array Int Int))) Bool
  (forall ((i Int)) (=> (valid i) (old i (select r i)))))
(define-fun admitted-new ((r (Array Int Int))) Bool
  (forall ((i Int)) (=> (valid i) (new i (select r i)))))
(assert (>= n 0))
; Sufficiency: a row accepted by old cannot violate new when all fields include.
(push)
(assert (forall ((i Int) (v Int)) (=> (and (valid i) (old i v)) (new i v))))
(assert (admitted-old row))
(assert (not (admitted-new row)))
(check-sat)
(pop)
; Necessity: a baseline admitted row plus one incompatible value constructs
; an old-admitted counterexample to new admission. A baseline exists for
; finite products of nonempty sets (mathematical premise, not a solver claim).
(push)
(assert (admitted-old baseline))
(assert (valid j))
(assert (old j x))
(assert (not (new j x)))
(assert (not (admitted-old (store baseline j x))))
(check-sat)
(pop)
(push)
(assert (valid j))
(assert (not (new j x)))
(assert (admitted-new (store baseline j x)))
(check-sat)
(pop)
; Noninterference: for arbitrary same-shape rows agreeing at public IDs,
; no position in the projected tuple can differ. Validation/output functions
; depending exclusively on that tuple then agree by congruence.
(declare-const other (Array Int Int))
(declare-fun public (Int) Bool)
(declare-const absent Int)
(define-fun projection ((r (Array Int Int)) (i Int)) Int
  (ite (public i) (select r i) absent))
(push)
(assert (forall ((i Int)) (=> (and (valid i) (public i)) (= (select row i) (select other i)))))
(assert (valid j))
(assert (not (= (projection row j) (projection other j))))
(check-sat)
(pop)
; SAT control: old product impossible (field 1 empty), yet one field has an
; incompatible value. Product inclusion is vacuous: necessity needs existence.
(push)
(assert (= n 2))
(assert (old 0 7))
(assert (not (new 0 7)))
(assert (forall ((v Int)) (not (old 1 v))))
(assert (not (admitted-old baseline)))
(check-sat)
(pop)
; SAT control: omitting agreement at public fields permits different results.
(push)
(assert (= n 1))
(assert (public 0))
(assert (not (= (select row 0) (select other 0))))
(assert (not (= (projection row 0) (projection other 0))))
(check-sat)
(pop)
