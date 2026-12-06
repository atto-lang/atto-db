"""Stable-ID schema compatibility reference, not a wire decoder or ORM."""
from itertools import product, permutations
import unittest

ABSENT, NULL, INT, TEXT = range(4)
FORBIDDEN = frozenset({ABSENT})
DOMAINS = (frozenset({INT}), frozenset({ABSENT, INT}),
           frozenset({NULL, INT}), frozenset({ABSENT, TEXT}))


def checked(entries):
    # No last-wins map construction. Names are deliberately not wire names.
    fields = {}
    for identity, domain in entries:
        if type(identity) is not int or identity < 0 or identity in fields:
            return None
        if type(domain) is not frozenset or domain not in DOMAINS:
            return None
        fields[identity] = domain
    return fields


def compatible(old, new):
    a, b = checked(old), checked(new)
    if a is None or b is None:
        return False
    return all(a.get(i, FORBIDDEN) <= b.get(i, FORBIDDEN)
               for i in a.keys() | b.keys())


def accepted(schema, row):
    fields = checked(schema)
    if fields is None:
        return False
    return (all(type(i) is int and i in fields and type(v) is int
                and v != ABSENT and v in fields[i] for i, v in row.items())
            and all(row.get(i, ABSENT) in d for i, d in fields.items()))


class StableIdentityModel(unittest.TestCase):
    def test_exhaustive_distinct_field_sets(self):
        # 5 choices (missing or one of 4 domains) per stable identity.
        ids = (10, 20, 30)
        schemas = [tuple((i, d) for i, d in zip(ids, ds) if d is not None)
                   for ds in product((None,) + DOMAINS, repeat=3)]
        rows = [dict((i, v) for i, v in zip(ids, vs) if v != ABSENT)
                for vs in product(range(4), repeat=3)]
        languages = [frozenset(j for j, row in enumerate(rows) if accepted(s, row))
                     for s in schemas]
        count = 0
        for i, a in enumerate(schemas):
            for j, b in enumerate(schemas):
                self.assertEqual(languages[i] <= languages[j], compatible(a, b))
                count += 1
        self.assertEqual(count, 15625)

    def test_order_independent_and_duplicate_denied(self):
        schema = ((10, DOMAINS[0]), (20, DOMAINS[1]), (30, DOMAINS[2]))
        for p in permutations(schema):
            self.assertTrue(compatible(schema, p))
            self.assertTrue(compatible(p, schema))
        for d in DOMAINS:
            bad = schema + ((10, d),)
            self.assertIsNone(checked(bad))
            self.assertFalse(compatible(bad, schema))
            self.assertFalse(compatible(schema, bad))
        self.assertFalse(compatible(((True, DOMAINS[0]),), ()))

    def test_added_removed_required_and_optional(self):
        old = ((10, DOMAINS[0]),)
        self.assertTrue(compatible(old, old + ((20, DOMAINS[1]),)))
        self.assertFalse(compatible(old, old + ((20, DOMAINS[0]),)))
        self.assertFalse(compatible(old, ((20, DOMAINS[0]),)))
        self.assertFalse(compatible(old + ((20, DOMAINS[1]),), old))
        self.assertFalse(accepted(old, {10: INT, 20: NULL}))
        self.assertFalse(accepted(old, {10: True}))


if __name__ == "__main__":
    unittest.main()
