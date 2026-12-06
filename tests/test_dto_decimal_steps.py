"""Independent bounded decimal state machine for the DTO signed i64 profile."""
import unittest
from test_dto_wire_vectors import MIN, MAX

def parse_decimal(text):
    if type(text) is not str or not 1<=len(text)<=20:
        raise ValueError("length")
    neg=text[0]=="-"
    start=int(neg)
    if start==len(text) or (text[start]=="0" and (neg or len(text)>start+1)):
        raise ValueError("canonical zero")
    limit=2**63 if neg else MAX
    q,r=divmod(limit,10)
    acc=0
    for ch in text[start:]:
        d=ord(ch)-48
        if not 0<=d<=9 or acc>q or (acc==q and d>r):
            raise ValueError("digit/range")
        acc=10*acc+d
    return -acc if neg else acc

def format_decimal(n):
    if type(n) is not int or not MIN<=n<=MAX: raise ValueError("i64")
    if n==0:return "0"
    # Reference uses mathematical magnitude, not native signed abs.
    mag=-n if n<0 else n
    digits=[]
    while mag:
        mag,d=divmod(mag,10)
        digits.append(chr(48+d))
    return ("-" if n<0 else "")+"".join(reversed(digits))

class DecimalSteps(unittest.TestCase):
    def test_exhaustive_small_and_boundaries(self):
        values=set(range(-10000,10001))
        for power in range(19):
            for sign in (-1,1):
                values.update(sign*10**power+d for d in range(-2,3))
        values.update(MIN+d for d in range(16))
        values.update(MAX-d for d in range(16))
        for n in values:
            text=format_decimal(n)
            self.assertEqual(text,str(n))
            self.assertEqual(parse_decimal(text),n)
        print("DTO_DECIMAL_CASES",len(values))

    def test_denial(self):
        for s in ("","-","-0","00","01","-01","+1"," 1","1 ","1.0","1e1","١","１","9223372036854775808","-9223372036854775809","0"*100):
            with self.assertRaises(ValueError): parse_decimal(s)

if __name__=="__main__": unittest.main()
