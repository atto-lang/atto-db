"""Generate main-only Cranelift guests for named Integer.mod/Integer.rem.

Unlike the 7-backend quotient suite, this intentionally targets the Cranelift
frontend's direct main-expression path. No private helper functions, branches,
bitwise operators, shifts, or host-computed byte results are emitted.
"""
from pathlib import Path
import sys

def scalar(data, pos):
    tag = data[pos]
    if tag <= 0x7f or tag >= 0xe0:
        return 1, tag, 1
    widths = {0xcc:1, 0xcd:2, 0xce:4, 0xcf:8,
              0xd0:1, 0xd1:2, 0xd2:4, 0xd3:8}
    if tag not in widths:
        raise ValueError(f"non-integer MessagePack marker: {tag:#x}")
    return widths[tag], tag, 0

def floor_quotient(value, steps):
    expr = str(value)
    for _ in range(steps):
        # Euclidean remainder makes the numerator exactly divisible by 256,
        # including INT64_MIN; no signed correction or MIN negation.
        expr = f"(({expr} - Integer.mod({expr}, 256)) / 256)"
    return expr

def main():
    source_tsv, output = Path(sys.argv[1]), Path(sys.argv[2])
    output.mkdir(parents=True, exist_ok=True)
    rows=[]
    for line in source_tsv.read_text().splitlines():
        name, a, b, _, hex_wire = line.split("\t")
        wire=bytes.fromhex(hex_wire)
        if wire[0] != 0x82 or wire[1:12] != b"\xaaaccount_id":
            raise ValueError("unexpected DTO envelope")
        pos=12
        for field, numeric in enumerate((int(a),int(b))):
            width, tag, immediate=scalar(wire,pos)
            scalar_len=1 if immediate else width+1
            segment=wire[pos:pos+scalar_len]
            if immediate:
                cases=[(0, f"Integer.mod({numeric}, 256)", segment[0])]
            else:
                cases=[(0, f"Integer.mod({tag}, 256)", tag)]
                for byte_index in range(width):
                    steps=width-byte_index-1
                    expr=f"Integer.mod({floor_quotient(numeric,steps)}, 256)"
                    cases.append((byte_index+1,expr,segment[byte_index+1]))
            for wire_index, expr, expected in cases:
                case=f"{name}-{field}-{wire_index}.atto"
                source=f"pub fnc main(): int {{ return {expr}; }}\n"
                (output/case).write_text(source)
                rows.append((case,expected))
            pos+=scalar_len
            if field==0:
                if wire[pos:pos+8] != b"\xa7balance":
                    raise ValueError("unexpected second DTO field")
                pos+=8
    if pos != len(wire):
        raise ValueError("unconsumed DTO bytes")
    if len(rows)!=84 or len({n for n,_ in rows})!=84:
        raise ValueError(f"expected 84 unique wire-byte guests, got {len(rows)}")
    (output/"manifest.tsv").write_text("".join(f"{n}\t{v}\n" for n,v in rows))
    # Explicit semantic boundary guests for signed rem/mod and divisor zero.
    specials={
      "rem-negative.atto":("Integer.rem(-257, 256)",-1),
      "mod-negative.atto":("Integer.mod(-257, 256)",255),
      "rem-min-minus-one.atto":("Integer.rem(-9223372036854775808, -1)",0),
      "mod-divisor-min.atto":("Integer.mod(-1, -9223372036854775808)",9223372036854775807),
    }
    for name,(expr,expected) in specials.items():
        (output/name).write_text(f"pub fnc main(): int {{ return {expr}; }}\n")
        with (output/"specials.tsv").open("a") as f:
            f.write(f"{name}\t{expected}\n")
    (output/"zero-divisor.atto").write_text("pub fnc main(): int { return Integer.mod(7, 0); }\n")
if __name__=="__main__":
    main()
