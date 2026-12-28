"""Reference planner for fixed scalar DTO mapping by stable identity."""
from itertools import permutations, product
import unittest

def plan(source, target):
    def canonical(fields):
        result = {}
        for identity, kind in fields:
            if type(identity) is not int or identity < 0 or identity in result:
                raise ValueError("invalid or duplicate identity")
            if kind not in ("int", "bool"):
                raise ValueError("unsupported scalar")
            result[identity] = kind
        return result
    a, b = canonical(source), canonical(target)
    if any(a.get(i) != k for i, k in b.items()):
        raise ValueError("missing field or type mismatch")
    slots = {i: pos for pos, (i, _) in enumerate(source)}
    return tuple(slots[i] for i, _ in target)

def project(mapping, row):
    return tuple(row[i] for i in mapping)

class MappingPlan(unittest.TestCase):
    def test_reordered_source_and_target(self):
        fields = ((10,"int"),(20,"int"),(30,"int"))
        count = 0
        for src in permutations(fields):
            for dst in permutations(fields[:2]):
                m = plan(src, dst)
                for values in product((-1,0,1),repeat=3):
                    row = dict(zip((10,20,30),values))
                    source = tuple(row[i] for i,_ in src)
                    expected = tuple(row[i] for i,_ in dst)
                    self.assertEqual(project(m,source),expected)
                    count += 1
        self.assertEqual(count,324)

    def test_denials(self):
        for a,b in [
            (((1,"int"),(1,"int")),((1,"int"),)),
            (((1,"int"),),((1,"int"),(1,"int"))),
            (((1,"int"),),((2,"int"),)),
            (((1,"int"),),((1,"bool"),)),
            (((True,"int"),),()),
            (((1,"float"),),()),
        ]:
            with self.assertRaises(ValueError): plan(a,b)

if __name__ == "__main__":
    unittest.main()
