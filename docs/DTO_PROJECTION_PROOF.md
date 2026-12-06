# DTO projection and compatibility: formal scope

Keep DB mapping outside core/alloc/std. This is a database-neutral reference contract, not a new keyword, schema registry, wire format or production validator.

## Arbitrary finite product theorem

Let the old and new schemas share a fixed finite ordered set I of stable field identities. For each i in I, the old and new admitted value sets A_i and B_i are nonempty. ABSENT and NULL are distinct. A closed, forbidden field admits only ABSENT. Rows have exactly one position per identity; no implicit field additions, defaults, renames, coercion, or cross-field constraints are modeled.

**Theorem:** the Cartesian product of the A_i is a subset of the Cartesian product of the B_i if and only if A_i is a subset of B_i for every i.

**Proof (sufficiency):** take an arbitrary row r admitted by the old schema. Each r_i lies in A_i and hence in B_i by the component inclusion premise. Thus r belongs to the new product. The empty identity set yields the singleton empty tuple and the conclusion also holds.

**Proof (necessity):** if some A_j is not a subset of B_j, choose a witness x in A_j minus B_j. For each other identity choose one element of its nonempty A_i. The resulting complete row is admitted by the old product but not by the new product, contradicting product inclusion. Nonemptiness matters: an impossible old product would make inclusion vacuous. Distinct identities and equal arity matter: truncating zip would otherwise hide required or unknown positions.

**Projection noninterference:** define P as the public identity set; project each public position from the source, replace every other position with ABSENT, validate the resulting closed shape, then emit only public non-ABSENT fields. For any two valid-shape inputs equal on P, their projected tuples are identical coordinate by coordinate; validation depends only on that tuple, so both refusal or success and emitted values agree. This is a value/result property for admitted inputs, not a timing, allocation or error-side-channel proof. Malformed source shapes are rejected before projection.

## Executable scope

The Python host model enumerates 343 schemas and 64 rows, 21,952 projection cases and 117,649 ordered compatibility pairs, plus malformed rows/schemas and focused witnesses. The candidate Atto scalar fixture independently encodes the seven policies and their truth table (28 projection cases, 49 compatibility cases, four malformed-policy/value checks); success exit 42, failure exit 1/2/3.

The proof is a mathematical argument under the premises above, not a machine-checked proof or compiler refinement. The guest fixture is source-only until actual compilers execute it. Per-backend evidence must record exact compiler SHA, source blob, compile command, actual process exit and negative checks. Do not count the scalar fixture as DTO metadata, actual serialization, borrowed-row, actor, AOT allocation or database parity. Future work: stable ID mapping across differing field sets, duplicate ID rejection, cross-field constraints, derived DTO mappings, exact wire encoding, and resource-lifetime proof.
