#!/usr/bin/env bash
set -euo pipefail
compiler="$1"
corpus="$2"
count=0
declare -A seen=()
while IFS=$'\t' read -r name expected; do
  [[ "$name" =~ ^[a-z0-9_-]+\.atto$ ]] || exit 2
  [[ "$expected" =~ ^(0|[1-9][0-9]{0,18})$ ]] || exit 2
  [[ -f "$corpus/$name" ]] || exit 2
  [[ -z "${seen[$name]+x}" ]] || exit 2
  seen[$name]=1
  source="$corpus/$name"
  output="$(timeout 10 "$compiler" run "$source")"
  test "$output" = "$expected"
  echo "CRANELIFT_NAMED_MOD $name $expected"
  count=$((count+1))
done < "$corpus/manifest.tsv"
test "$count" -eq 84
while IFS=$'\t' read -r name expected; do
  output="$(timeout 10 "$compiler" run "$corpus/$name")"
  test "$output" = "$expected"
  echo "CRANELIFT_NAMED_INTRINSIC $name $expected"
done < "$corpus/specials.tsv"
if timeout 10 "$compiler" run "$corpus/zero-divisor.atto" > /tmp/named-out 2>/tmp/named-err; then exit 1; fi
test ! -s /tmp/named-out
grep -Eiq 'divisor|division' /tmp/named-err
