#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
for mode in strict san; do
  flags=(-O2)
  if [[ $mode == san ]]; then flags=(-O1 -fsanitize=address,undefined -fno-omit-frame-pointer); fi
  cc -std=c11 -Wall -Wextra -Werror "${flags[@]}" -Inative -c native/sqlite_local_store.c -o "$d/store.o"
  cc -std=c11 -Wall -Wextra -Werror "${flags[@]}" -Inative -c native/sqlite_owned_gate.c -o "$d/gate.o"
  for test in sqlite_owned_gate_test sqlite_owner_fence_test sqlite_snapshot_identity_test; do
    cc -std=c11 -Wall -Wextra -Werror "${flags[@]}" -pthread -Inative "native/$test.c" "$d/store.o" "$d/gate.o" -lsqlite3 -o "$d/test"
    ASAN_OPTIONS=detect_leaks=1 "$d/test"
  done
  c++ -std=c++20 -Wall -Wextra -Werror "${flags[@]}" -Inative native/cpp/sqlite_owned_host_test.cpp "$d/store.o" "$d/gate.o" -lsqlite3 -o "$d/cpp"
  ASAN_OPTIONS=detect_leaks=1 "$d/cpp"
done
cc -std=c11 -Wall -Wextra -Werror -O2 -fPIC -shared -Inative native/sqlite_local_store.c native/sqlite_owned_gate.c -lsqlite3 -o "$d/libgate.so"
python3 reference/sqlite-owned-gate-refinement.py "$d/libgate.so"
python3 reference/sqlite-owner-fence-model.py
python3 reference/sqlite-snapshot-refinement.py "$d/libgate.so"
# Linux JDK host profile. Missing JDK is a failed qualification, not a skip.
# Pin the declared JDK 21 test profile; newer JDK restricted JNI diagnostics
# require a separate qualification rather than suppressing warnings.
if [[ -n ${JAVA_HOME_21_X64:-} ]]; then
  export JAVA_HOME="$JAVA_HOME_21_X64"
  export PATH="$JAVA_HOME/bin:$PATH"
fi
javac -version 2>&1 | grep -E '^javac 21([.]|$)'
java -version
java_home=$(dirname "$(dirname "$(readlink -f "$(command -v javac)")")")
mkdir -p "$d/java"
javac -Xlint:all -Werror -h "$d/java" -d "$d/java" native/java/SqliteFencedHostV1.java native/java/SqliteFencedHostV1Check.java
cc -std=c11 -Wall -Wextra -Werror -O2 -fPIC -shared -I"$java_home/include" -I"$java_home/include/linux" -I"$d/java" -include dev_oreslang_runtime_SqliteFencedHostV1.h -Inative native/sqlite_local_store.c native/sqlite_owned_gate.c native/java/sqlite_fenced_jni.c -lsqlite3 -o "$d/libatto_sqlite_fenced_jni.so"
java -Xcheck:jni -Djava.library.path="$d" -cp "$d/java" dev.oreslang.runtime.SqliteFencedHostV1Check
# OpenSSL 3 trusted receipt envelope and independent Python/JVM wire oracle.
for mode in strict san; do
  flags=(-O2)
  if [[ $mode == san ]]; then flags=(-O1 -fsanitize=address,undefined -fno-omit-frame-pointer); fi
  cc -std=c11 -Wall -Wextra -Werror "${flags[@]}" -Inative native/sqlite_local_store.c native/sqlite_owned_gate.c native/sqlite_receipt_auth.c native/sqlite_receipt_auth_test.c -lsqlite3 -lcrypto -o "$d/receipt"
  ASAN_OPTIONS=detect_leaks=1 "$d/receipt"
done
cc -std=c11 -Wall -Wextra -Werror -O2 -fPIC -shared -Inative native/sqlite_local_store.c native/sqlite_owned_gate.c native/sqlite_receipt_auth.c -lsqlite3 -lcrypto -o "$d/libreceipt.so"
python3 reference/sqlite-receipt-differential.py "$d/libreceipt.so" "$d/receipt-vectors.tsv"
javac -Xlint:all -Werror -d "$d/java" native/java/SqliteReceiptV1.java native/java/SqliteReceiptV1Check.java
java -cp "$d/java" dev.oreslang.runtime.SqliteReceiptV1Check < "$d/receipt-vectors.tsv"
# Real durable receiver/client round-trip and independent Node wire codec.
python3 reference/sqlite-receipt-authority-test.py "$d/libreceipt.so"
python3 reference/sqlite-receipt-authority-model.py
node reference/sqlite-receipt-v1.test.mjs "$d/receipt-vectors.tsv"
# Receiver key generation fencing, native key switch and finite safety model.
python3 reference/sqlite-receipt-key-rotation-test.py
python3 reference/sqlite-receipt-key-rotation-model.py
python3 reference/sqlite-key-commitment-vectors.py > "$d/key-vectors.txt"
javac -Xlint:all -Werror -d "$d/java" native/java/SqliteReceiptV1.java native/java/SqliteKeyCommitmentV1Check.java
java -cp "$d/java" dev.oreslang.runtime.SqliteKeyCommitmentV1Check < "$d/key-vectors.txt"
node reference/sqlite-key-commitment-v1.test.mjs "$d/key-vectors.txt"
