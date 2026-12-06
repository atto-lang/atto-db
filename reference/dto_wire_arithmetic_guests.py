"""Canonical arithmetic-only alternative; original bitwise corpus is unchanged."""
from pathlib import Path
import sys
from dto_wire_byte_guests import generate

# No source shifts, masks, floating-point conversion, negation of MIN or loops.
# The bounded selection explicitly applies the proven quotient step 0..7 times.
STEP = """fnc floor_byte_div(int n): int {
  if Integer.rem(n, 256) < 0 then return (n / 256) - 1; fi
  return n / 256;
}
fnc payload_byte(int n, int k): int {
"""
def helper():
    lines = [STEP]
    expr = "n"
    for k in range(8):
        lines.append(f"  if k eq {k} then return Integer.mod({expr}, 256); fi\n")
        expr = f"floor_byte_div({expr})"
    lines.append("  return -1;\n}\n")
    lines.append("""fnc encoded_byte(int n, int i): int {
  if i < 0 then return -1; fi
  if i >= width(tag(n)) then return -1; fi
  if tag(n) eq -1 then return Integer.mod(n, 256); fi
  if i eq 0 then return tag(n); fi
  return payload_byte(n, width(tag(n)) - i - 1);
}
""")
    return "".join(lines)

def run(vectors, out, byte_helper=None):
    generate(vectors, out, byte_helper=helper() if byte_helper is None else byte_helper)
    # Independently derive all byte labels from the numeric columns.
    rows = []
    def canonical(n):
        if -32 <= n <= 127:
            return bytes([n % 256])
        for k, w in enumerate((1, 2, 4, 8)):
            if n >= 0 and n < 256**w:
                return bytes([0xcc+k]) + n.to_bytes(w, "big")
            if -(1 << (8*w-1)) <= n < 0:
                return bytes([0xd0+k]) + n.to_bytes(w, "big", signed=True)
        raise ValueError("outside signed i64")
    for line in vectors.read_text().splitlines():
        name, a, b, _, raw = line.split("\t")
        a, b = canonical(int(a)), canonical(int(b))
        if bytes.fromhex(raw) != b"\x82\xaaaccount_id"+a+b"\xa7balance"+b:
            raise ValueError("golden DTO bytes disagree with numeric columns")
        for field, data in enumerate((a,b)):
            for i, value in enumerate(data):
                rows.append(f"{name}-{field}-{i}.atto\t{value}\n")
    if len(rows) != 84 or len(set(rows)) != 84:
        raise ValueError("independent case inventory mismatch")
    if (out/"manifest.tsv").read_text() != "".join(rows):
        raise ValueError("independent manifest mismatch")

if __name__ == "__main__":
    run(Path(sys.argv[1]),Path(sys.argv[2]))
