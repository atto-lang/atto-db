"""Exercise width boundaries and bounded reference decoder roundtrip."""
from itertools import product
import random
import unittest
from test_dto_wire_vectors import mp_int,mp_encode,mp_decode,json_encode,json_decode,MIN,MAX

class WireRoundtrip(unittest.TestCase):
    def test_boundary_neighborhoods(self):
        cuts=(MIN,-2**31,-2**15,-128,-32,0,128,256,2**16,2**32,MAX)
        values=sorted({x+d for x in cuts for d in range(-2,3) if MIN<=x+d<=MAX})
        for a,b in product(values,repeat=2):
            self.assertEqual(mp_decode(mp_encode(a,b)),(a,b))
            self.assertEqual(json_decode(json_encode(a,b)),(a,b))
        print(f"DTO_WIRE_BOUNDARY_PAIRS {len(values)**2}")

    def test_seeded_signed_domain(self):
        rng=random.Random(0x4154544f)
        for _ in range(4096):
            a,b=(rng.randrange(MIN,MAX+1) for _ in range(2))
            self.assertEqual(mp_decode(mp_encode(a,b)),(a,b))
            self.assertEqual(json_decode(json_encode(a,b)),(a,b))
        self.assertEqual(mp_int(128),bytes.fromhex("cc80"))
        self.assertEqual(mp_int(-33),bytes.fromhex("d0df"))

if __name__=="__main__": unittest.main()
