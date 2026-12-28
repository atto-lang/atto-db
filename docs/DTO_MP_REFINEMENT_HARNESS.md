# Actual C DTO refinement harness

This harness links the real host reference writer and reader, with valid
non-overlapping input/output objects as premises. Concrete execution covers
all capacities 0..48 and six representative offsets, including SIZE_MAX,
on a signed boundary cross product; plus deterministic randomized full i64
pairs and arbitrary/mutated input lengths 0..39. It checks canonical extent,
admission, all untouched output bytes, roundtrip, rejected DTO preservation
and accepted byte-for-byte regeneration. Zero-length inputs use a one-byte
backing allocation. No concurrent publication, full guest or database claim.

Local GCC and Clang O0/O2 ASan+UBSan: 104966 writer and 20000 reader
harness invocations per configuration, all passed. Exact source Git blobs:
reader a3a55f39fd77ec168a019966fa329e10a4b428d4; writer
06c99b52cbaeb1a1c5121db72d5f6f613dbcc1bc; harness
d647a602a87c39bf5ae9836d164f46098184ed3f.

## Candidate bounded model-checking entry points

With a qualified CBMC installation, run separately from repository root:

```sh
for entry in prove_writer prove_reader; do
  cbmc -DDTO_CBMC --function "$entry" --unwind 50 --unwinding-assertions \
    --bounds-check --pointer-check --signed-overflow-check \
    reference/dto_mp_read.c reference/dto_mp_write.c tests/dto_mp_refinement_harness.c
done
```

The symbolic harness intentionally constrains allocated capacities to 48
and input lengths to 39, but not the writer's machine-size origin or either
i64 DTO field. Allocation success is a premise; failing allocators are
outside this host-only proof. Check proof reachability and all unwind
assertions; solver timeouts, missing toolchains, and skipped paths are not
passes. The symbolic entry points have NOT been executed with CBMC in this
revision; the sanitizer CI lane is concrete evidence only.
