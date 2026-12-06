"""Fixed-width DTO slot-layout reference; deliberately not native ABI."""
from itertools import permutations, product
import unittest

MAX_FIELDS = 8
WIDTH = 8

def plan(source, target):
    # All entries are distinct stable nonnegative integer identities.
    for ids in (source, target):
        if (len(ids) > MAX_FIELDS or any(type(i) is not int or i < 0 for i in ids)
                or len(set(ids)) != len(ids)):
            raise ValueError("identity or layout limit")
    if not set(target) <= set(source):
        raise ValueError("missing source identity")
    return tuple(WIDTH * source.index(i) for i in target)

def project_into(source, target, offsets):
    # Separate exact-size byte buffers; not an overlapping memmove.
    if type(source) is not bytes or type(target) is not bytearray:
        raise ValueError("buffer profile")
    if (len(source) % WIDTH or len(source) > MAX_FIELDS*WIDTH
            or len(target) != WIDTH*len(offsets)
            or len(offsets) > MAX_FIELDS or len(set(offsets)) != len(offsets)
            or any(type(o) is not int or o % WIDTH or o < 0 or
                   o + WIDTH > len(source) for o in offsets)):
        raise ValueError("layout")
    # Validate entire mapping before writing; no partial outputs on denial.
    for slot, off in enumerate(offsets):
        for byte in range(WIDTH):
            target[slot*WIDTH+byte] = source[off+byte]

class FixedLayout(unittest.TestCase):
    def test_all_permutations(self):
        ids=(10,20,30,40)
        count=0
        for src in permutations(ids):
            for k in range(5):
                for dst in permutations(ids,k):
                    offsets=plan(src,dst)
                    source=b"".join(i.to_bytes(WIDTH,"little") for i in src)
                    out=bytearray(k*WIDTH)
                    project_into(source,out,offsets)
                    self.assertEqual(out,b"".join(i.to_bytes(WIDTH,"little") for i in dst))
                    self.assertEqual(len(set(offsets)),k)
                    count+=1
        self.assertEqual(count,1560)
    def test_denial_has_no_writes(self):
        source=bytes(16)
        for offsets in [(0,0),(0,16),(0,1),(0,-8),(0,True)]:
            out=bytearray(b"z"*16)
            with self.assertRaises(ValueError): project_into(source,out,offsets)
            self.assertEqual(out,b"z"*16)
        for a,b in [((1,1),(1,)),((1,),(2,)),(tuple(range(9)),()),((True,),())]:
            with self.assertRaises(ValueError): plan(a,b)
    def test_signed_boundary_bytes(self):
        vals=(-2**63,2**63-1,0)
        src=(1,2,3)
        data=b"".join(v.to_bytes(8,"little",signed=True) for v in vals)
        dst=bytearray(16)
        project_into(data,dst,plan(src,(2,1)))
        self.assertEqual(dst,data[8:16]+data[:8])

if __name__ == "__main__":
    unittest.main()
