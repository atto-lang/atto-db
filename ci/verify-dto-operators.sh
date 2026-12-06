#!/bin/bash
# Non-promoting diagnostic matrix: each case executes independently.
set -euo pipefail
backend="$1"
compiler="$2"
corpus="$3"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
cat > "$tmp/driver.c" <<'C'
#include <stdint.h>
#include <stdio.h>
struct outcome { int64_t value; uint64_t tag,effect; };
extern void oresforge_entry_effect(struct outcome *);
int main(void) {
    struct outcome o={-1,1,1};
    oresforge_entry_effect(&o);
    if(o.tag || o.effect) return 1;
    printf("%lld\n",(long long)o.value);
}
C
run_case() {
    local src="$1" actual status
    case "$backend" in
        llvm)
            "$compiler/build/oreslang-llvmc" "$src" > "$tmp/guest.ll" || return 1
            clang -O2 -Wno-override-module -x ir "$tmp/guest.ll" -o "$tmp/guest" || return 1
            python3 -c 'import subprocess,sys; r=subprocess.run([sys.argv[1]],capture_output=True,timeout=10); assert not r.stdout and not r.stderr and 0<=r.returncode<=255; print(r.returncode)' "$tmp/guest" || return 1
            ;;
        forge)
            "$compiler/build/oresforge" emit-call-asm x86_64 "$src" > "$tmp/guest.s" || return 1
            cc -c "$tmp/guest.s" -o "$tmp/guest.o" || return 1
            cc -std=c11 -O2 "$tmp/driver.c" "$tmp/guest.o" -o "$tmp/guest" || return 1
            timeout 10 "$tmp/guest" || return 1
            ;;
        cranelift)
            timeout 10 "$compiler/target/debug/orescranelift" run "$src" || return 1
            ;;
        *) return 1 ;;
    esac
}
count=0
failed=0
declare -A seen=()
while IFS=$'\t' read -r name expected; do
    [[ "$name" =~ ^[a-z-]+$ && "$expected" =~ ^[0-9]+$ ]] || exit 2
    [[ -z "${seen[$name]+present}" ]] || { echo "Duplicate fixture: $name" >&2; exit 2; }
    seen[$name]=1
    src="$corpus/$name.atto"
    [[ -f "$src" ]] || exit 2
    if actual="$(run_case "$src")" && [[ "$actual" == "$expected" ]]; then
        printf 'DTO_OPERATOR %s %s PASS %s\n' "$backend" "$name" "$actual"
    else
        printf 'DTO_OPERATOR %s %s FAIL expected=%s actual=%q\n' "$backend" "$name" "$expected" "${actual:-}"
        failed=$((failed+1))
    fi
    count=$((count+1))
done < "$corpus/manifest.tsv"
test "$count" -eq 15
for src in "$corpus"/*.atto; do
    name="${src##*/}"
    name="${name%.atto}"
    [[ -n "${seen[$name]+present}" ]] || { echo "Unlisted fixture: $name" >&2; exit 2; }
done
echo "DTO_OPERATOR_SUMMARY backend=$backend total=$count failed=$failed"
test "$failed" -eq 0
