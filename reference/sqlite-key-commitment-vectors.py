"""Deterministic test-only keys. Never write production keys into test vectors."""
import hashlib
for i in range(256):
    key=hashlib.sha256(b'public test fixture '+i.to_bytes(2,'big')).digest()
    print(key.hex(),hashlib.sha256(b'AttoSQLiteAuthorityKey/v1\0'+key).hexdigest())
