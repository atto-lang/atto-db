"""Emit individual MessagePack integer bytes through actual scalar guests.
Each guest returns one byte; a harness reconstructs each integer byte sequence.
This is a random-access byte emitter, not a buffer writer or production codec.
"""
from pathlib import Path
import sys
from dto_wire_tag_guests import HELPERS, read_int, literal

BYTE_HELPER = """fnc encoded_byte(int n, int i): int {
  if (i < 0) || (i >= width(tag(n))) then return -1; fi
  if tag(n) eq -1 then return n & 255; fi
  if i eq 0 then return tag(n); fi
  return (n >>> ((width(tag(n)) - i - 1) * 8)) & 255;
}
"""

def generate(vectors, out, byte_helper=BYTE_HELPER):
    out.mkdir()
    rows=[]
    for line in vectors.read_text().splitlines():
        name,a,b,j,h=line.split("\t")
        if not name.isascii() or not name.replace("_","").isalnum():
            raise ValueError("bad fixture name")
        raw=bytes.fromhex(h)
        prefix=b"\x82\xaaaccount_id"; middle=b"\xa7balance"
        if not raw.startswith(prefix): raise ValueError("prefix")
        _,w1=read_int(raw,len(prefix))
        p=len(prefix)+w1
        if raw[p:p+len(middle)]!=middle: raise ValueError("key")
        q=p+len(middle)
        _,w2=read_int(raw,q)
        if q+w2!=len(raw): raise ValueError("length")
        for field,(n,data) in enumerate(((int(a),raw[len(prefix):p]),(int(b),raw[q:]))):
            for index,expected in enumerate(data):
                filename=f"{name}-{field}-{index}.atto"
                expression=f"encoded_byte({literal(n)}, {index})"
                source=HELPERS+byte_helper+"pub fnc main(): int { return "+expression+"; }\n"
                (out/filename).write_text(source)
                rows.append((filename,expected))
    if len(rows)!=84 or len({r[0] for r in rows})!=len(rows): raise ValueError("case inventory")
    (out/"manifest.tsv").write_text("".join(f"{n}\t{v}\n" for n,v in rows))
    print("DTO_BYTE_GUEST_CASES",len(rows))

if __name__=="__main__":
    generate(Path(sys.argv[1]),Path(sys.argv[2]))
