"""Generate caller-owned fixed-capacity Array<int> MessagePack guests."""
from pathlib import Path
import sys

def main():
    vectors, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for line in vectors.read_text().splitlines():
        name, account, balance, _, wire_hex = line.split("\t")
        wire = bytes.fromhex(wire_hex)
        if len(wire) < 22 or wire[0] != 0x82 or wire[1:12] != b"\xaaaccount_id":
            raise ValueError(f"noncanonical DTO envelope: {name}")
        if len(wire) > 38:
            raise ValueError(f"DTO exceeds fixed frame bound: {name}")
        source = [
            '// Caller-owned output buffer; allocation occurs before encode_into.',
            'import module dto_messagepack from "../../../../src/dto/messagepack";',
            'pub routine main(): void {',
            '  let mut Array<int> output = new Array<int>();',
            f'  for (let i = 0; i < {len(wire)+4}; i++) {{ output.add(77); }}',
            f'  val int written = dto_messagepack.encode_into(borrow! mut output, 2, {account}, {balance});',
            f'  if written != {len(wire)}; then stdio.stdout.write("dto-buffer:FAILED"); return; fi',
            f'  if output.size != {len(wire)+4}; then stdio.stdout.write("dto-buffer:FAILED"); return; fi',
            '  val List<int> golden = new List<int>();',
        ]
        source.extend(f'  golden.add({byte});' for byte in wire)
        source.extend([
            f'  if output.get(0) != 77 || output.get(1) != 77 || output.get({len(wire)+2}) != 77 || output.get({len(wire)+3}) != 77; then stdio.stdout.write("dto-buffer:FAILED"); return; fi',
            f'  for (let i = 0; i < {len(wire)}; i++) {{',
            '    if output.get(i + 2) != golden.get(i); then stdio.stdout.write("dto-buffer:FAILED"); return; fi',
            '  }',
            '  // A short buffer must be rejected before the first indexed write.',
            '  let mut Array<int> short_buffer = new Array<int>();',
            f'  for (let i = 0; i < {len(wire)+1}; i++) {{ short_buffer.add(77); }}',
            f'  val int rejected = dto_messagepack.encode_into(borrow! mut short_buffer, 2, {account}, {balance});',
            '  if rejected != -1; then stdio.stdout.write("dto-buffer:FAILED"); return; fi',
            f'  if short_buffer.size != {len(wire)+1}; then stdio.stdout.write("dto-buffer:FAILED"); return; fi',
            f'  for (let i = 0; i < {len(wire)+1}; i++) {{ if short_buffer.get(i) != 77; then stdio.stdout.write("dto-buffer:FAILED"); return; fi }}',
            '  let mut Array<int> negative_start = new Array<int>();',
            f'  for (let i = 0; i < {len(wire)}; i++) {{ negative_start.add(77); }}',
            f'  if dto_messagepack.encode_into(borrow! mut negative_start, -1, {account}, {balance}) != -1; then stdio.stdout.write("dto-buffer:FAILED"); return; fi',
            f'  for (let i = 0; i < {len(wire)}; i++) {{ if negative_start.get(i) != 77; then stdio.stdout.write("dto-buffer:FAILED"); return; fi }}',
            '  let mut Array<int> overflow_start = new Array<int>();',
            f'  for (let i = 0; i < {len(wire)+4}; i++) {{ overflow_start.add(77); }}',
            f'  if dto_messagepack.encode_into(borrow! mut overflow_start, 5, {account}, {balance}) != -1; then stdio.stdout.write("dto-buffer:FAILED"); return; fi',
            f'  for (let i = 0; i < {len(wire)+4}; i++) {{ if overflow_start.get(i) != 77; then stdio.stdout.write("dto-buffer:FAILED"); return; fi }}',
            f'  stdio.stdout.write("dto-buffer:{name}:ok");',
            '  return;',
            '}',
            ''
        ])
        filename = f"{name}.ores"
        (out / filename).write_text("\n".join(source))
        rows.append((filename, len(wire)))
    if len(rows) != 12 or len({x[0] for x in rows}) != 12:
        raise ValueError("expected exactly twelve unique DTO guest cases")
    (out / "manifest.tsv").write_text("".join(f"{n}\t{size}\n" for n,size in rows))
    print("DTO_PREALLOCATED_GUEST_CASES", len(rows))

if __name__ == "__main__":
    main()
