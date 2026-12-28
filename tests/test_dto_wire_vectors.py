"""Candidate DTO wire vectors: decimal strings in JSON, i64 in MessagePack."""
from pathlib import Path
import json
import re
import unittest

ROOT=Path(__file__).resolve().parents[1]
MIN,MAX=-(1<<63),(1<<63)-1

def integer(s):
    if type(s) is not str or not re.fullmatch(r"0|-?[1-9][0-9]{0,18}",s,re.ASCII):
        raise ValueError("canonical decimal i64 required")
    n=int(s)
    if not MIN <= n <= MAX: raise ValueError("i64 range")
    return n

def pairs(items):
    out={}
    for k,v in items:
        if k in out: raise ValueError("duplicate")
        out[k]=v
    return out

def json_decode(raw):
    if type(raw) is not bytes or len(raw)>128: raise ValueError("wire bound")
    v=json.loads(raw.decode("utf-8"),object_pairs_hook=pairs)
    if type(v) is not dict or set(v)!={"kind","variant","value"} or v["kind"]!="result" or v["variant"]!="ok":
        raise ValueError("shape")
    row=v["value"]
    if type(row) is not dict or set(row)!={"account_id","balance"}: raise ValueError("fields")
    result=integer(row["account_id"]),integer(row["balance"])
    if json_encode(*result)!=raw: raise ValueError("canonical bytes")
    return result

def json_encode(a,b):
    if any(type(n) is not int or not MIN<=n<=MAX for n in (a,b)): raise ValueError("i64")
    return json.dumps({"kind":"result","variant":"ok","value":{"account_id":str(a),"balance":str(b)}},sort_keys=True,separators=(",",":")).encode()

def mp_int(n):
    if type(n) is not int or not MIN<=n<=MAX: raise ValueError("i64")
    if -32<=n<=127: return bytes([n&255])
    options=((0xcc,1,False),(0xcd,2,False),(0xce,4,False),(0xcf,8,False)) if n>=0 else ((0xd0,1,True),(0xd1,2,True),(0xd2,4,True),(0xd3,8,True))
    for tag,width,signed in options:
        try: return bytes([tag])+n.to_bytes(width,"big",signed=signed)
        except OverflowError: pass
    raise ValueError("i64")

def mp_encode(a,b):
    return b"\x82\xaaaccount_id"+mp_int(a)+b"\xa7balance"+mp_int(b)

def mp_decode(raw):
    if type(raw) is not bytes or len(raw)>38: raise ValueError("wire bound")
    pos=0
    def take(expected):
        nonlocal pos
        if raw[pos:pos+len(expected)]!=expected: raise ValueError("shape")
        pos+=len(expected)
    def read():
        nonlocal pos
        if pos>=len(raw): raise ValueError("truncated")
        tag=raw[pos];pos+=1
        if tag<=127: return tag
        if tag>=224: return tag-256
        widths={0xcc:(1,False),0xcd:(2,False),0xce:(4,False),0xcf:(8,False),0xd0:(1,True),0xd1:(2,True),0xd2:(4,True),0xd3:(8,True)}
        if tag not in widths: raise ValueError("integer tag")
        width,signed=widths[tag]
        if pos+width>len(raw): raise ValueError("truncated")
        n=int.from_bytes(raw[pos:pos+width],"big",signed=signed);pos+=width
        return n
    take(b"\x82\xaaaccount_id");a=read()
    take(b"\xa7balance");b=read()
    if pos!=len(raw) or mp_encode(a,b)!=raw: raise ValueError("canonical bytes")
    return a,b

class WireVectors(unittest.TestCase):
    def test_golden_and_all_truncations(self):
        seen=set()
        for line in (ROOT/"fixtures/dto-wire-v1.tsv").read_text().splitlines():
            name,a,b,j,h=line.split("\t");self.assertNotIn(name,seen);seen.add(name)
            pair=(int(a),int(b));j=j.encode();m=bytes.fromhex(h)
            for encode,decode,raw in ((json_encode,json_decode,j),(mp_encode,mp_decode,m)):
                self.assertEqual(encode(*pair),raw)
                self.assertEqual(decode(raw),pair)
                for i in range(len(raw)):
                    with self.assertRaises(ValueError): decode(raw[:i])
                with self.assertRaises(ValueError): decode(raw+b" ")
        self.assertEqual(len(seen),12)

    def test_schema_denials(self):
        good=json_encode(4,2)
        for bad in (good.replace(b'"4"',b'4'),good.replace(b'"4"',b'"04"'),good.replace(b'"4"',b'"-0"'),good.replace(b'"4"',b'"9223372036854775808"'),good.replace(b'"balance":"2"',b'"balance":"2","balance":"2"'),good.replace(b'"balance":"2"',b'"internal_code":"2"')):
            with self.assertRaises(ValueError): json_decode(bad)
        m=mp_encode(4,2)
        with self.assertRaises(ValueError): mp_decode(m.replace(b'\x04',b'\xcc\x04'))
        with self.assertRaises(ValueError): mp_encode(True,2)

if __name__=="__main__": unittest.main()
