#!/bin/sh
# Independently pinned real compiler. No host simulation or synthetic receipt.
set -eu
export LC_ALL=C
test -n "$ORESLANG_BIN"
test -n "$ORESLANG_COMPILER_SHA256"
test -n "$DB_EXPECTED_COMMIT"
test -n "$DB_EXPECTED_TREE"
case "$ORESLANG_BIN" in /*) ;; *) exit 2;; esac
test -x "$ORESLANG_BIN"
test "$(pwd -P)" = "$(git rev-parse --show-toplevel)"
test "$(git rev-parse HEAD)" = "$DB_EXPECTED_COMMIT"
test "$(git rev-parse 'HEAD^{tree}')" = "$DB_EXPECTED_TREE"
test -z "$(git status --porcelain)"
printf '%s  %s\n' "$ORESLANG_COMPILER_SHA256" "$ORESLANG_BIN" | sha256sum -c - >/dev/null
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT HUP INT TERM
# Independent inventory and byte-oracle binding; fail on missing/extra cases.
python3 - "$tmp/cases" <<'PY'
from pathlib import Path
import re,sys
root=Path("tests/guest/positive/dto-wire")
names=set()
for line in Path("fixtures/dto-wire-v1.tsv").read_text().splitlines():
    name,a,b,j,h=line.split("\t")
    assert re.fullmatch(r"[a-z0-9_]+",name) and name not in names
    names.add(name)
    text=(root/(name+".ores")).read_text()
    assert [int(x) for x in re.findall(r"golden\.add\((\d+)\);",text)]==list(bytes.fromhex(h))
    literal=lambda n: "(-9223372036854775807 - 1)" if n=="-9223372036854775808" else n
    assert f"dto_messagepack.encode({literal(a)}, {literal(b)})" in text
    assert f'stdio.stdout.write("dto:{name}:ok")' in text
assert len(names)==12 and {p.stem for p in root.glob("*.ores")}==names
Path(sys.argv[1]).write_text("".join(n+"\n" for n in sorted(names)))
PY
count=0
while IFS= read -r name; do
  file="tests/guest/positive/dto-wire/$name.ores"
  timeout 30 "$ORESLANG_BIN" --check "$file"
  timeout 30 "$ORESLANG_BIN" "$file" > "$tmp/actual"
  printf 'dto:%s:ok' "$name" > "$tmp/expected"
  cmp "$tmp/expected" "$tmp/actual"
  echo "DTO_OWNED_LIST_GUEST $name PASS"
  count=$((count+1))
done < "$tmp/cases"
test "$count" -eq 12
echo 'DTO_OWNED_LIST_ALL_GUESTS_PASS cases=12; JVM guest, not allocation-free or AOT'
