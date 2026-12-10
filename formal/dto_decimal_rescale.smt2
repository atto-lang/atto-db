; Machine-width exact one-step rescale: bounded scale loop composes these steps.
; Not an implementation refinement proof. No rounding, signed i64 coefficient.
(set-logic QF_BV)
(declare-const x (_ BitVec 64))
(declare-const y (_ BitVec 64))
(define-fun min64 () (_ BitVec 64) #x8000000000000000)
(define-fun max64 () (_ BitVec 64) #x7fffffffffffffff)
(define-fun ten () (_ BitVec 64) (_ bv10 64))
(define-fun admit () Bool (and (bvsge x (bvsdiv min64 ten)) (bvsle x (bvsdiv max64 ten))))
(define-fun exact () (_ BitVec 128) (bvmul ((_ sign_extend 64) x) (_ bv10 128)))
(define-fun fit () Bool (and (bvsge exact ((_ sign_extend 64) min64)) (bvsle exact ((_ sign_extend 64) max64))))
(define-fun up () (_ BitVec 64) (bvmul x ten))
(define-fun down () (_ BitVec 64) (bvsdiv x ten))
; Admission iff exact scaled coefficient fits.
(push)(assert (distinct admit fit))(check-sat)(pop)
; Admitted multiplication matches widened exact product.
(push)(assert admit)(assert (distinct ((_ sign_extend 64) up) exact))(check-sat)(pop)
; Exact scaled product has a unique signed-i64 preimage. Together with
; exact down/up below, this establishes the inverse for divisible inputs.
(push)(assert (= (bvmul ((_ sign_extend 64) y) (_ bv10 128)) exact))(assert (distinct x y))(check-sat)(pop)
; Exact down then up recovers the original coefficient, with no wrap.
(push)(assert (= (bvsrem x ten) (_ bv0 64)))(assert (distinct (bvmul ((_ sign_extend 64) down) (_ bv10 128)) ((_ sign_extend 64) x)))(check-sat)(pop)
; Zero is admitted and stable.
(push)(assert (= x (_ bv0 64)))(assert admit)(assert (= up x))(check-sat)(pop)
; Missing divisibility guard loses information.
(push)(assert (= x (_ bv11 64)))(assert (distinct (bvmul down ten) x))(check-sat)(pop)
; Missing multiplication guard permits overflow.
(push)(assert (= x max64))(assert (not fit))(check-sat)(pop)
