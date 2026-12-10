"""Trusted receiver reference: durable per-stream incarnation and exact receipts.
No network authentication, election, secret storage, or PostgreSQL implementation.
Caller supplies an authenticated principal and an independently provisioned key.
One dedicated database per stream; raw database access is trusted.
"""
import hashlib
import hmac
import sqlite3
import struct
from contextlib import contextmanager
from dataclasses import dataclass

MAX_I = (1 << 63) - 1
MAX_U = (1 << 64) - 1
MAX_PAYLOAD = 1 << 20
MAX_TEXT = 4096
MAX_KEY_GENERATIONS = 1024

def key_commitment(key):
    return hashlib.sha256(b"AttoSQLiteAuthorityKey/v1\0" + key).digest()

@dataclass(frozen=True)
class Owner:
    tenant: int
    actor: int
    epoch: int
    issuer: int
    gate: int
    def values(self):
        return self.tenant, self.actor, self.epoch, self.issuer, self.gate

@dataclass(frozen=True)
class Event:
    operation: bytes
    record: bytes
    version: int
    digest: bytes
    payload: bytes

@dataclass(frozen=True)
class Receipt:
    status: str
    sequence: int = 0
    tag: bytes = b''


def positive(x, maximum=MAX_I):
    return type(x) is int and 0 < x <= maximum


def text_ok(x):
    return type(x) is bytes and 0 < len(x) <= MAX_TEXT and b'\0' not in x


def event_ok(e):
    return (isinstance(e, Event) and text_ok(e.operation) and text_ok(e.record)
            and positive(e.version) and type(e.digest) is bytes and len(e.digest) == 32
            and type(e.payload) is bytes and len(e.payload) <= MAX_PAYLOAD)


def sign(key, stream, owner, serial, e, sequence):
    u = lambda x: struct.pack('>Q', x)
    b = lambda x: u(len(x)) + x
    wire = (b'AttoSQLiteReceipt/v1' + b(stream) + b''.join(map(u, owner.values())) + u(serial)
            + b(e.operation) + b(e.record) + u(e.version) + e.digest + b(e.payload) + u(sequence))
    return hmac.new(key, wire, hashlib.sha256).digest()


class Authority:
    def __init__(self, path, stream, key, max_operations=10000, max_bytes=64 << 20, *, key_generation=1):
        if not text_ok(stream) or type(key) is not bytes or len(key) != 32:
            raise ValueError('invalid trusted configuration')
        if not positive(max_operations) or not positive(max_bytes) or not positive(key_generation, MAX_KEY_GENERATIONS):
            raise ValueError('invalid retention budgets')
        self.path, self.stream, self.key = path, stream, key
        self.max_operations, self.max_bytes = max_operations, max_bytes
        self.key_generation = key_generation
        self.commitment = key_commitment(key)
        with self.transaction() as db:
            db.execute('CREATE TABLE IF NOT EXISTS config(id INTEGER PRIMARY KEY CHECK(id=1), stream BLOB NOT NULL, max_ops INTEGER NOT NULL, max_bytes INTEGER NOT NULL)')
            created = db.execute('INSERT OR IGNORE INTO config VALUES(1,?,?,?)', (stream,max_operations,max_bytes)).rowcount == 1
            if db.execute('SELECT stream,max_ops,max_bytes FROM config WHERE id=1').fetchone() != (stream,max_operations,max_bytes):
                raise ValueError('database configuration mismatch')
            db.execute('CREATE TABLE IF NOT EXISTS signing_keys(generation INTEGER PRIMARY KEY CHECK(generation BETWEEN 1 AND 1024), commitment BLOB NOT NULL UNIQUE CHECK(length(commitment)=32))')
            if created:
                if key_generation != 1:
                    raise ValueError('new authority must start at generation 1')
                db.execute('INSERT INTO signing_keys VALUES(?,?)', (key_generation,self.commitment))
            if not self.current_key(db):
                raise ValueError('signing key generation mismatch or unprovisioned legacy database')
            db.execute('CREATE TABLE IF NOT EXISTS fence(id INTEGER PRIMARY KEY CHECK(id=1), tenant INTEGER NOT NULL, actor INTEGER NOT NULL, epoch INTEGER NOT NULL, issuer INTEGER NOT NULL, gate INTEGER NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS records(k BLOB PRIMARY KEY, v INTEGER NOT NULL, b BLOB NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS operations(seq INTEGER PRIMARY KEY AUTOINCREMENT, op BLOB NOT NULL UNIQUE, k BLOB NOT NULL, v INTEGER NOT NULL, d BLOB NOT NULL, b BLOB NOT NULL)')

    @contextmanager
    def transaction(self):
        db = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        try:
            if db.execute('PRAGMA journal_mode=WAL').fetchone()[0].lower() != 'wal':
                raise RuntimeError('WAL required; volatile receiver forbidden')
            db.execute('PRAGMA synchronous=FULL')
            if db.execute('PRAGMA synchronous').fetchone() != (2,):
                raise RuntimeError('FULL synchronization required')
            db.execute('BEGIN IMMEDIATE')
            try:
                yield db
                db.execute('COMMIT')
            except BaseException:
                if db.in_transaction:
                    db.execute('ROLLBACK')
                raise
        finally:
            db.close()

    def current_key(self, db):
        row = db.execute('SELECT generation,commitment FROM signing_keys ORDER BY generation DESC LIMIT 1').fetchone()
        return (row is not None and row[0] == self.key_generation
                and hmac.compare_digest(row[1], self.commitment))

    def rotate_key(self, new_key, new_generation):
        """Trusted administrative operation, not an RPC. Reopen with the new key.
        No mutation of this instance. After a lost reply, reconcile by reopening
        with the proposed generation/key. Never re-enable a retired key.
        """
        if type(new_key) is not bytes or len(new_key) != 32 or not positive(new_generation, MAX_KEY_GENERATIONS):
            return 'invalid'
        if new_generation != self.key_generation + 1:
            return 'invalid'
        commitment = key_commitment(new_key)
        with self.transaction() as db:
            if not self.current_key(db):
                return 'key_fenced'
            if db.execute('SELECT 1 FROM signing_keys WHERE commitment=?', (commitment,)).fetchone():
                return 'key_reuse'
            db.execute('INSERT INTO signing_keys VALUES(?,?)', (new_generation,commitment))
        return 'ok'

    def claim(self, owner):
        if not isinstance(owner, Owner) or not all(map(positive, owner.values())):
            return 'invalid'
        with self.transaction() as db:
            if not self.current_key(db):
                return 'key_fenced'
            old = db.execute('SELECT tenant,actor,epoch,issuer,gate FROM fence WHERE id=1').fetchone()
            if old is not None:
                if old == owner.values():
                    return 'replayed'
                if old[:2] != owner.values()[:2] or owner.epoch <= old[2]:
                    return 'fenced'
            db.execute('INSERT INTO fence VALUES(1,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET epoch=excluded.epoch, issuer=excluded.issuer, gate=excluded.gate', owner.values())
        return 'ok'

    def apply(self, owner, serial, event):
        if not isinstance(owner, Owner) or not all(map(positive, owner.values())) or not positive(serial, MAX_U) or not event_ok(event):
            return Receipt('invalid')
        # SQLite errors escape: caller must treat outcome as UNKNOWN, never an ACK.
        with self.transaction() as db:
            if not self.current_key(db):
                return Receipt('key_fenced')
            fence = db.execute('SELECT tenant,actor,epoch,issuer,gate FROM fence WHERE id=1').fetchone()
            if fence != owner.values():
                return Receipt('fenced')
            old = db.execute('SELECT seq,k,v,d,b FROM operations WHERE op=?', (event.operation,)).fetchone()
            if old is not None:
                if old[1:] != (event.record,event.version,event.digest,event.payload):
                    return Receipt('collision')
                status, sequence = 'replayed', old[0]
            else:
                row = db.execute('SELECT v FROM records WHERE k=?', (event.record,)).fetchone()
                if (row[0] if row else 0) != event.version - 1:
                    return Receipt('conflict')
                n, size = db.execute('SELECT count(*), coalesce(sum(length(op)+length(k)+length(d)+length(b)),0) FROM operations').fetchone()
                if n >= self.max_operations or size + len(event.operation)+len(event.record)+32+len(event.payload) > self.max_bytes:
                    return Receipt('backpressure')
                cursor = db.execute('INSERT INTO operations(op,k,v,d,b) VALUES(?,?,?,?,?)', (event.operation,event.record,event.version,event.digest,event.payload))
                sequence = cursor.lastrowid
                db.execute('INSERT INTO records VALUES(?,?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v,b=excluded.b', (event.record,event.version,event.payload))
                status = 'ok'
        # No receipt leaves the method before COMMIT. A lost reply is retried
        # with the same operation and a fresh ticket, producing the old sequence.
        return Receipt(status, sequence, sign(self.key,self.stream,owner,serial,event,sequence))
