"""Finite host oracle, not an Atto guest, ORM, codec or production validator.

Three stable field IDs; ABSENT and NULL are distinct. No automatic copying of
unlisted fields. Strict closed schemas: compatibility is old-writer to
new-reader, not a promise of bidirectional or deployed database compatibility.
Run: python3 -m unittest discover -s tests -p test_dto_projection_model.py -v
"""
from itertools import product
import unittest

ABSENT, NULL, INT, TEXT = range(4)
FORBIDDEN = frozenset({ABSENT})
POLICIES = (
    FORBIDDEN,
    frozenset({ABSENT, INT}), frozenset({INT}),
    frozenset({ABSENT, NULL, INT}), frozenset({NULL, INT}),
    frozenset({ABSENT, TEXT}), frozenset({TEXT}),
)
ROWS = tuple(product(range(4), repeat=3))
SCHEMAS = tuple(product(POLICIES, repeat=3))


def valid_schema(schema):
    return len(schema) == 3 and all(p in POLICIES for p in schema)


def valid_row(row):
    return len(row) == 3 and all(type(v) is int and v in range(4) for v in row)


def accepts(schema, row):
    if not valid_schema(schema) or not valid_row(row):
        return False
    return all(value in policy for policy, value in zip(schema, row))


def project(schema, row):
    """Return only explicit public field identities; never a whole source row."""
    if not valid_schema(schema) or not valid_row(row):
        return None
    output = tuple(ABSENT if policy == FORBIDDEN else value
                   for policy, value in zip(schema, row))
    if not accepts(schema, output):
        return None
    return tuple((field_id, value) for field_id, value in enumerate(output)
                 if value != ABSENT)


def compatible(old, new):
    if not valid_schema(old) or not valid_schema(new):
        return False
    return all(a <= b for a, b in zip(old, new))


class DtoProjectionModel(unittest.TestCase):
    def test_exhaustive_projection_and_hidden_field_noninterference(self):
        # Group by public input only: changing any unlisted field must not
        # affect success, failure or emitted values. Compare to an independent
        # explicit field-selection oracle rather than a second project call.
        count = 0
        for schema in SCHEMAS:
            public = tuple(i for i, p in enumerate(schema) if p != FORBIDDEN)
            seen = {}
            for row in ROWS:
                expected = None
                if all(row[i] in schema[i] for i in public):
                    expected = tuple((i, row[i]) for i in public
                                     if row[i] != ABSENT)
                actual = project(schema, row)
                self.assertEqual(expected, actual)
                key = tuple(row[i] for i in public)
                self.assertEqual(seen.setdefault(key, actual), actual)
                count += 1
        self.assertEqual(21952, count)

    def test_exhaustive_directional_schema_compatibility(self):
        # Independently enumerate the complete bounded language of each schema.
        admitted = {s: frozenset(r for r in ROWS if accepts(s, r))
                    for s in SCHEMAS}
        count = 0
        for old in SCHEMAS:
            for new in SCHEMAS:
                self.assertEqual(admitted[old] <= admitted[new],
                                 compatible(old, new))
                count += 1
        self.assertEqual(117649, count)

    def test_absent_null_required_and_closed_shape(self):
        old = (POLICIES[2], FORBIDDEN, FORBIDDEN)
        optional = (POLICIES[2], POLICIES[1], FORBIDDEN)
        required = (POLICIES[2], POLICIES[2], FORBIDDEN)
        nullable_required = (POLICIES[4], FORBIDDEN, FORBIDDEN)
        self.assertTrue(compatible(old, optional))
        self.assertFalse(compatible(optional, old))
        self.assertFalse(compatible(old, required))
        self.assertTrue(compatible(old, nullable_required))
        self.assertFalse(compatible(nullable_required, old))
        self.assertIsNone(project(required, (INT, ABSENT, TEXT)))
        self.assertIsNone(project(old, (NULL, INT, TEXT)))
        self.assertEqual(((0, NULL),), project(nullable_required, (NULL, INT, TEXT)))
        self.assertFalse(accepts(old, (INT, TEXT, ABSENT)))

    def test_malformed_shapes_fail_closed(self):
        schema = (POLICIES[2], FORBIDDEN, FORBIDDEN)
        row = (INT, ABSENT, ABSENT)
        for bad in ((), (INT,), row + (TEXT,), (INT, 99, ABSENT),
                    (INT, True, ABSENT)):
            self.assertFalse(accepts(schema, bad))
            self.assertIsNone(project(schema, bad))
        for bad in ((), schema[:1], schema + (FORBIDDEN,),
                    (frozenset(), FORBIDDEN, FORBIDDEN)):
            self.assertFalse(accepts(bad, row))
            self.assertIsNone(project(bad, row))
            self.assertFalse(compatible(bad, schema))
            self.assertFalse(compatible(schema, bad))

    def test_mutation_witnesses(self):
        # These counterexamples distinguish unsafe policy alternatives.
        old = (POLICIES[2], FORBIDDEN, FORBIDDEN)
        new = (POLICIES[2], POLICIES[2], FORBIDDEN)
        row = (INT, TEXT, NULL)
        copy_all = tuple((i, v) for i, v in enumerate(row) if v != ABSENT)
        self.assertNotEqual(copy_all, project(old, row))
        self.assertTrue(accepts(old, (INT, ABSENT, ABSENT)))
        self.assertFalse(accepts(new, (INT, ABSENT, ABSENT)))
        self.assertFalse(compatible(old, new))


if __name__ == '__main__':
    unittest.main()
