"""Check deterministic generation, stable-ID rename and denial behavior."""
import sys
from pathlib import Path
from itertools import permutations
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "reference"))
from dto_mapping_generator import Field, mapping_expression

class MappingGenerator(unittest.TestCase):
    def test_all_orderings_and_renames(self):
        source=(Field(10,"account_id"),Field(20,"balance"),Field(30,"internal_code"))
        target=(Field(20,"amount"),Field(10,"id"))
        for s in permutations(source):
            for t in permutations(target):
                expected="AccountDto(" + ", ".join(
                    "row.get_balance()" if f.identity==20 else "row.get_account_id()"
                    for f in t) + ")"
                self.assertEqual(mapping_expression(s,t,"AccountDto","row"),expected)
                self.assertNotIn("internal_code",expected)

    def test_exact_guest_mapping(self):
        src=(Field(10,"account_id"),Field(20,"balance"),Field(30,"internal_code"))
        dst=(Field(20,"balance"),Field(10,"account_id"))
        guest=(Path(__file__).resolve().parents[1]/"tests/guest/positive/dto-nominal-accessors.atto").read_text()
        for var in ("row","other_row"):
            expression=mapping_expression(src,dst,"AccountDto",var)
            self.assertEqual(guest.count(expression),1)

    def test_denials(self):
        src=(Field(10,"account_id"),Field(20,"balance"))
        dst=(Field(20,"amount"),)
        for s,t,typ,var in [
            (src,(Field(99,"missing"),),"Dto","row"),
            (src,(Field(20,"amount"),Field(20,"other")),"Dto","row"),
            ((Field(10,"x"),Field(20,"x")),dst,"Dto","row"),
            ((Field(True,"x"),),dst,"Dto","row"),
            ((Field(20,"if"),),dst,"Dto","row"),
            ((Field(20,"x\n"),),dst,"Dto","row"),
            ((Field(20,"é"),),dst,"Dto","row"),
            (src,dst,"Dto()","row"),
            (src,dst,"Dto","self"),
            (src,dst,"Dto","row.x"),
            (src,(),"Dto","row"),
        ]:
            with self.assertRaises(ValueError):
                mapping_expression(s,t,typ,var)

if __name__=="__main__": unittest.main()
