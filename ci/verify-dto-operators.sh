#!/bin/bash
# Non-promoting diagnostic matrix: each case executes independently.
set -euo pipefail
backend="$1"
compiler="$2"
corpus="$3"
mode="${4:-diagnostic}"
case "$mode" in
    diagnostic) required=15; label=DTO_OPERATOR;;
    arithmetic) required=84; label=DTO_ARITHMETIC_BYTE;;
    *) exit 2;;
esac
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
    [[ "$expected" =~ ^(0|[1-9][0-9]{0,2})$ ]] && (( expected <= 255 )) || exit 2
    if [[ "$mode" == diagnostic ]]; then
        [[ "$name" =~ ^[a-z-]+$ ]] || exit 2
        name="$name.atto"
    else
        [[ "$name" =~ ^[a-z0-9_]+-[01]-[0-8]\.atto$ ]] || exit 2
    fi
    [[ -z "${seen[$name]+present}" ]] || { echo "Duplicate fixture: $name" >&2; exit 2; }
    seen[$name]=1
    src="$corpus/$name"
    [[ -f "$src" ]] || exit 2
    deny_helper=0
    if [[ "$backend" == cranelift && "$mode" == diagnostic ]]; then
        case "$name" in
            arithmetic-byte.atto|arithmetic-next-byte.atto|named-rem.atto|named-mod.atto) deny_helper=1 ;;
        esac
    fi
    if [[ "$deny_helper" -eq 1 ]]; then
        # These helper-call arithmetic forms are outside Cranelift's restricted
        # helper frontend. The same arithmetic primitives are separately
        # qualified with main-only 84-case guests; keep this lane fail-closed.
        if "$compiler/target/debug/orescranelift" run "$src" > "$tmp/rejected-out" 2> "$tmp/rejected-err"; then
            echo "$label $backend $name FAIL unexpected admission"
            failed=$((failed+1))
        elif [[ ! -s "$tmp/rejected-out" ]] && grep -Eq 'unexpected token|E_UNIT_PROFILE' "$tmp/rejected-err"; then
            printf '%s %s %s DENY_PASS (restricted helper grammar)\n' "$label" "$backend" "$name"
        else
            printf '%s %s %s FAIL malformed rejection\n' "$label" "$backend" "$name"
            failed=$((failed+1))
        fi
    elif actual="$(run_case "$src")" && [[ "$actual" == "$expected" ]]; then
        printf '%s %s %s PASS %s\n' "$label" "$backend" "$name" "$actual"
    else
        printf '%s %s %s FAIL expected=%s actual=%q\n' "$label" "$backend" "$name" "$expected" "${actual:-}"
        failed=$((failed+1))
    fi
    count=$((count+1))
done < "$corpus/manifest.tsv"
test "$count" -eq "$required"
for src in "$corpus"/*.atto; do
    name="${src##*/}"
    [[ -n "${seen[$name]+present}" ]] || { echo "Unlisted fixture: $name" >&2; exit 2; }
done
echo "${label}_SUMMARY backend=$backend total=$count failed=$failed"
test "$failed" -eq 0
