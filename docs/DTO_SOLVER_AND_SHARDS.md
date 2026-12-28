# DTO solver and native sharding follow-up

Machine-check `formal/dto_projection.smt2` with Z3. Expected exact line sequence: four `unsat`, then two `sat`. Reject unknown, timeout, missing or extra results. The arbitrary-index array encoding proves sufficiency, both halves of a witness construction for necessity (assuming an admitted baseline row), and coordinatewise noninterference. The two satisfiable controls demonstrate why the nonempty-product and public-agreement premises matter. It does not establish production compiler, allocation, borrow, timing, or schema-registry correctness.

The existing 81-assertion monolithic scalar guest remains unchanged. Forge main rejected it with its per-callable AST budget (256); Cranelift main rejected it with E_PIPE_TOKEN_LIMIT. Do not remove bounds or mark these rejections as passes. Generate 21 positive shards (at most four assertions each) and 81 one-assertion mutants from the pinned fixture:

```sh
python3 reference/dto_scalar_shards.py tests/guest/positive/dto-projection-scalar.atto /tmp/dto-shards
```

Every assertion must be verified against an independent policy table before sharding. Native execution must check every manifest entry and retain the original monolithic result separately. A sharded pass proves scalar semantics within those resource limits only, not full DTO or ORM support.
