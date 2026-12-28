"""Strict, deterministic sharding of the reviewed scalar DTO oracle.

Each original assertion appears in exactly one positive shard and one
individually mutated guest. Helpers are copied verbatim. No compiler limits
are changed; sharded passes never imply monolithic acceptance.
"""
from pathlib import Path
import argparse
import hashlib

PIN = "7b185cddb6879346fa55cf5bdfbe190ff8dbb6dd"
POLICIES = ({0}, {0, 2}, {2}, {0, 1, 2}, {1, 2}, {0, 3}, {3})
HEADER = "pub fnc main(): int {\n"
TAIL = "  return 42;\n}\n"


def git_blob(data):
    return hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()


def expected_lines():
    for p, policy in enumerate(POLICIES):
        for v in range(4):
            result = 0 if p == 0 else v if v in policy else -1
            yield (f"  if (project({p}, {v}) eq {result}) eq false then return 1; fi",
                   f"  if (project({p}, {v}) eq {result + 1}) eq false then return 1; fi", 1)
    for p, a in enumerate(POLICIES):
        for q, b in enumerate(POLICIES):
            result = str(a <= b).lower()
            wrong = str(not (a <= b)).lower()
            yield (f"  if (compatible({p}, {q}) eq {result}) eq false then return 2; fi",
                   f"  if (compatible({p}, {q}) eq {wrong}) eq false then return 2; fi", 2)
    for normal, mutant in (
        ("project(0, 4) eq -1", "project(0, 4) eq 0"),
        ("project(7, 2) eq -1", "project(7, 2) eq 0"),
    ):
        yield (f"  if ({normal}) eq false then return 3; fi",
               f"  if ({mutant}) eq false then return 3; fi", 3)
    for expr in ("compatible(-1, 0)", "compatible(0, 7)"):
        yield (f"  if {expr} then return 3; fi",
               f"  if ({expr} eq false) then return 3; fi", 3)


def generate(source, output):
    raw = source.read_bytes()
    if git_blob(raw) != PIN:
        raise ValueError("fixture identity mismatch")
    text = raw.decode("utf-8")
    prefix, sep, body = text.partition(HEADER)
    if not sep or not body.endswith(TAIL):
        raise ValueError("unexpected main structure")
    cases = tuple(expected_lines())
    actual = body[:-len(TAIL)].splitlines()
    if len(cases) != 81 or actual != [c[0] for c in cases] or len(set(actual)) != 81:
        raise ValueError("missing, duplicate or noncanonical assertion")
    output.mkdir(parents=True, exist_ok=False)
    manifest = []
    def write(name, lines, result):
        (output / name).write_text(prefix + HEADER + "\n".join(lines) + "\n" + TAIL,
                                   encoding="utf-8", newline="\n")
        manifest.append(f"{name}\t{result}")
    for start in range(0, len(cases), 4):
        write(f"positive-{start // 4:02}.atto", actual[start:start + 4], 42)
    for i, (_, mutated, result) in enumerate(cases):
        write(f"mutant-{i:02}.atto", [mutated], result)
    if len(manifest) != 102:
        raise AssertionError("wrong shard inventory")
    (output / "manifest.tsv").write_text("\n".join(manifest) + "\n", encoding="utf-8")
    print("DTO_SHARDS positives=21 mutations=81 assertions=81")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    generate(args.source, args.output)
