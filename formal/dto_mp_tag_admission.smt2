; Decoder tag/width/sign extension admission model. Payload is the folded
; big-endian unsigned value, restricted to the width indicated by the tag.
; This is expression-level verification, not a proof of C pointer access.
(set-logic QF_BV)
(declare-const tag (_ BitVec 8))
(declare-const raw (_ BitVec 64))
(assert (and (bvuge tag #xcc) (bvule tag #xd3)))
(define-fun kind () (_ BitVec 8) (bvand (bvsub tag #xcc) #x03))
(define-fun is_signed () Bool (bvuge tag #xd0))
(define-fun bounded () Bool
 (ite (= kind #x00) (bvule raw #x00000000000000ff)
 (ite (= kind #x01) (bvule raw #x000000000000ffff)
 (ite (= kind #x02) (bvule raw #x00000000ffffffff) true))))
(assert bounded)
(define-fun decoded () (_ BitVec 64)
 (ite is_signed
 (ite (= kind #x00) ((_ sign_extend 56) ((_ extract 7 0) raw))
 (ite (= kind #x01) ((_ sign_extend 48) ((_ extract 15 0) raw))
 (ite (= kind #x02) ((_ sign_extend 32) ((_ extract 31 0) raw)) raw))) raw))
(define-fun canonical ((n (_ BitVec 64))) (_ BitVec 8)
 (ite (and (bvsge n #xffffffffffffffe0) (bvsle n #x000000000000007f)) ((_ extract 7 0) n)
 (ite (bvsge n #x0000000000000000)
 (ite (bvule n #x00000000000000ff) #xcc (ite (bvule n #x000000000000ffff) #xcd (ite (bvule n #x00000000ffffffff) #xce #xcf)))
 (ite (bvsge n #xffffffffffffff80) #xd0 (ite (bvsge n #xffffffffffff8000) #xd1 (ite (bvsge n #xffffffff80000000) #xd2 #xd3))))))
(define-fun admitted () Bool
 (and (or is_signed (bvule raw #x7fffffffffffffff)) (= (canonical decoded) tag)))
; Independently state the exact raw unsigned payload intervals for each tag.
(define-fun oracle () Bool
 (or (and (= tag #xcc) (bvuge raw #x0000000000000080))
     (and (= tag #xcd) (bvuge raw #x0000000000000100))
     (and (= tag #xce) (bvuge raw #x0000000000010000))
     (and (= tag #xcf) (bvuge raw #x0000000100000000) (bvule raw #x7fffffffffffffff))
     (and (= tag #xd0) (bvuge raw #x0000000000000080) (bvule raw #x00000000000000df))
     (and (= tag #xd1) (bvuge raw #x0000000000008000) (bvule raw #x000000000000ff7f))
     (and (= tag #xd2) (bvuge raw #x0000000080000000) (bvule raw #x00000000ffff7fff))
     (and (= tag #xd3) (bvuge raw #x8000000000000000) (bvule raw #xffffffff7fffffff))))
; Completeness and soundness, all payload bit patterns of all eight tags.
(push)
(assert (distinct admitted oracle))
(check-sat)
(pop)
; Accepted unsigned encodings never represent negative values.
(push)
(assert admitted)
(assert (not is_signed))
(assert (bvslt decoded #x0000000000000000))
(check-sat)
(pop)
; Accepted signed encodings are necessarily negative.
(push)
(assert admitted)
(assert is_signed)
(assert (bvsge decoded #x0000000000000000))
(check-sat)
(pop)
; Removing the upper bound on uint64 admits a wrapped payload if checking
; only signed canonical tag shape is also replaced by a raw minimum check.
(push)
(assert (= tag #xcf))
(assert (bvuge raw #x0000000100000000))
(assert (not oracle))
(check-sat)
(pop)
; Removing canonical-width checking accepts a redundant signed encoding.
(push)
(assert (= tag #xd1))
(assert (bvslt decoded #x0000000000000000))
(assert (not oracle))
(check-sat)
(pop)
