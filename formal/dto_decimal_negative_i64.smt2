; Signed negative-domain decimal accumulation. An implementation keeps acc <= 0.
; Negative text permits INT64_MIN; positive text uses -INT64_MAX as its floor.
; This is machine-expression verification, not a production parser proof.
(set-logic QF_BV)
(declare-const acc (_ BitVec 64))
(declare-const d (_ BitVec 64))
(declare-const neg Bool)
(define-fun floor64 () (_ BitVec 64) (ite neg #x8000000000000000 #x8000000000000001))
(define-fun cutoff () (_ BitVec 64) #xf333333333333334)
(define-fun last () (_ BitVec 64) (ite neg (_ bv8 64) (_ bv7 64)))
(assert (and (bvsge acc floor64) (bvsle acc (_ bv0 64)) (bvule d (_ bv9 64))))
(define-fun admit () Bool (or (bvsgt acc cutoff) (and (= acc cutoff) (bvule d last))))
(define-fun product () (_ BitVec 128) (bvmul ((_ sign_extend 64) acc) (_ bv10 128)))
(define-fun exact () (_ BitVec 128) (bvsub product ((_ zero_extend 64) d)))
(define-fun machine () (_ BitVec 64) (bvsub (bvmul acc (_ bv10 64)) d))
(define-fun safe () Bool (and (bvsge exact ((_ sign_extend 64) floor64)) (bvsle exact (_ bv0 128))))
; Admission is equivalent to the mathematical signed-domain bound.
(push)
(assert (distinct admit safe))
(check-sat)
(pop)
; The multiplication intermediate itself is representable in signed i64.
(push)
(assert admit)
(assert (or (bvslt product ((_ sign_extend 64) #x8000000000000000)) (bvsgt product (_ bv0 128))))
(check-sat)
(pop)
; The machine result has precisely the widened mathematical meaning.
(push)
(assert admit)
(assert (distinct ((_ sign_extend 64) machine) exact))
(check-sat)
(pop)
; Positive finalization cannot negate INT64_MIN or produce a negative result.
(push)
(assert (and admit (not neg)))
(assert (or (= machine #x8000000000000000) (bvslt (bvneg machine) (_ bv0 64))))
(check-sat)
(pop)
; Negative minimum is reachable.
(push)
(assert (and neg admit (= machine #x8000000000000000)))
(check-sat)
(pop)
; Omitting the last-digit bound admits an invalid value.
(push)
(assert (and (bvsge acc cutoff) (not safe)))
(check-sat)
(pop)
; Strict quotient comparison rejects a valid endpoint.
(push)
(assert (and (= acc cutoff) (= d last) safe))
(check-sat)
(pop)
