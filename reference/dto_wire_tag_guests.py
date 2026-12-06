"""Generate scalar MessagePack integer tag/width guest cases from golden wire bytes.
This is a scalar guest test, not production serialization or a byte-buffer codec.
"""
from pathlib import Path
import sys

# Tag is represented as -1 for fixints (the data byte is the tag).
HELPERS = """fnc tag(int n): int {
  if (n >= -32) && (n <= 127) then return -1; fi
  if n >= 0 then
    if n <= 255 then return 204; fi
    if n <= 65535 then return 205; fi
    if n <= 4294967295 then return 206; fi
    return 207;
  fi
  if n >= -128 then return 208; fi
  if n >= -32768 then return 209; fi
  if n >= -2147483648 then return 210; fi
  return 211;
}
fnc width(int t): int {
  if t eq -1 then return 1; fi
  if (t eq 204) || (t eq 208) then return 2; fi
  if (t eq 205) || (t eq 209) then return 3; fi
  if (t eq 206) || (t eq 210) then return 5; fi
  if (t eq 207) || (t eq 211) then return 9; fi
  return 0;
}
"""

def read_int(raw, pos):
    t=raw[pos]
    if t<=127 or t>=224: return -1,1
    widths={204:2,205:3,206:5,207:9,208:2,209:3,210:5,211:9}
    w=widths[t]
    if pos+w>len(raw): raise ValueError("truncated vector")
    return t,w

def literal(n):
    # Portable spelling avoids an out-of-range positive literal.
    return "(-9223372036854775807 - 1)" if n==-(1<<63) else str(n)

def generate(vectors, out):
    out.mkdir()
    rows=[]
    for line in vectors.read_text().splitlines():
        name,a,b,j,h=line.split("\t")
        if not name.replace("_","").isalnum() or not name.isascii(): raise ValueError("name")
        raw=bytes.fromhex(h)
        prefix=b"\x82\xaaaccount_id"; middle=b"\xa7balance"
        assert raw.startswith(prefix)
        t1,w1=read_int(raw,len(prefix))
        p=len(prefix)+w1
        assert raw[p:p+len(middle)]==middle
        t2,w2=read_int(raw,p+len(middle))
        assert p+len(middle)+w2==len(raw)
        for ix,(n,t,w) in enumerate(((int(a),t1,w1),(int(b),t2,w2))):
            args=literal(n)
            conditions=(f"tag({args}) eq {t}",f"width(tag({args})) eq {w}")
            for k in (-1,0,1):
                parts=list(conditions)
                if k>=0: parts[k]=parts[k].replace(" eq "," != ",1)
                filename=f"{name}-{ix}-{'ok' if k<0 else 'mut'+str(k)}.atto"
                source=HELPERS+"pub fnc main(): int {\n"
                for ci,part in enumerate(parts):
                    source+=f"  if ({part}) eq false then return {ci+1}; fi\n"
                source+="  return 42;\n}\n"
                (out/filename).write_text(source)
                rows.append((filename,42 if k<0 else k+1))
    assert len(rows)==72 and len({r[0] for r in rows})==72
    (out/"manifest.tsv").write_text("".join(f"{n}\t{v}\n" for n,v in rows))
    print("DTO_TAG_GUEST_CASES",len(rows))

if __name__=="__main__":
    generate(Path(sys.argv[1]),Path(sys.argv[2]))
