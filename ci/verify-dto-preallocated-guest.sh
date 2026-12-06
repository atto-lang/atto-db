#!/bin/sh
# Actual pinned AttoLang JVM guests for the caller-owned buffer writer.
set -eu
export LC_ALL=C
: "${ORESLANG_BIN:?missing exact compiler path}"
: "${ORESLANG_COMPILER_SHA256:?missing compiler hash}"
: "${DB_EXPECTED_COMMIT:?missing DB commit}"
: "${DB_EXPECTED_TREE:?missing DB tree}"
case "$ORESLANG_BIN" in /*) ;; *) exit 2;; esac
test -x "$ORESLANG_BIN"
test "$(pwd -P)" = "$(git rev-parse --show-toplevel)"
test "$(git rev-parse HEAD)" = "$DB_EXPECTED_COMMIT"
test "$(git rev-parse 'HEAD^{tree}')" = "$DB_EXPECTED_TREE"
test -z "$(git status --porcelain)"
printf '%s  %s\n' "$ORESLANG_COMPILER_SHA256" "$ORESLANG_BIN" | sha256sum -c - >/dev/null
# Structural allocation guard: the encode_into body may index-store only.
python3 - <<'PY'
from pathlib import Path
s=Path("src/dto/messagepack.ores").read_text()
start=s.index("pub fnc encode_into(")
end=s.index("\n  }", start)
body=s[start:end]
for forbidden in ("new ", ".add(", "List<", "Array<", "return output"):
    if forbidden in body:
        raise SystemExit(f"allocation/growth token forbidden in encode_into: {forbidden}")
if "output.set(" not in body or "output.size" not in body:
    raise SystemExit("missing preflight or indexed stores")
print("DTO_PREALLOCATED_WRITER_SOURCE_GUARD PASS")
PY
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT HUP INT TERM
python3 reference/dto_wire_preallocated_guests.py fixtures/dto-wire-v1.tsv "$tmp/guests"
count=0
while IFS= read -r row; do
  name="${row%%	*}"
  file="tests/guest/positive/dto-buffer/$name"
  test -f "$file"
  timeout 30 "$ORESLANG_BIN" --check "$file"
  timeout 30 "$ORESLANG_BIN" "$file" > "$tmp/actual"
  expected="dto-buffer:${name%.ores}:ok"
  printf '%s' "$expected" > "$tmp/expected"
  cmp "$tmp/expected" "$tmp/actual"
  echo "DTO_PREALLOCATED_BUFFER_GUEST $name PASS"
  count=$((count+1))
done < "$tmp/guests/manifest.tsv"
test "$count" -eq 12
echo "DTO_PREALLOCATED_BUFFER_ALL_GUESTS_PASS cases=$count; JVM guest, allocation guarded by source shape, not runtime allocation instrumentation"
