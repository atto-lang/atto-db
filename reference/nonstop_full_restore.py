"""Local full projection recovery reference; no consensus or effect dispatch."""
import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

MAX_BYTES = 32768
MAX_EPOCH = (1 << 63) - 1


def encode(obj):
    return json.dumps(obj, ensure_ascii=True, separators=(',', ':')).encode('ascii')


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def integer(x, lo, hi):
    return type(x) is int and lo <= x <= hi


def ident(x):
    return type(x) is str and 1 <= len(x) <= 128 and all(c.isascii() and (c.isalnum() or c in '_.:-') for c in x)


def decode(raw):
    if type(raw) is not bytes or len(raw) > MAX_BYTES:
        raise ValueError('size')
    obj = json.loads(raw.decode('ascii'))
    if type(obj) is not list or len(obj) != 6:
        raise ValueError('shape')
    actor, epoch, owner, value, receipts, outbox = obj
    if not ident(actor) or not ident(owner) or not integer(epoch, 1, MAX_EPOCH) or not integer(value, -64, 64):
        raise ValueError('identity')
    if type(receipts) is not list or type(outbox) is not list or len(receipts) > 64:
        raise ValueError('records')
    seen = set()
    total = 0
    for i, row in enumerate(receipts, 1):
        if type(row) is not list or len(row) != 4:
            raise ValueError('receipt shape')
        cmd, delta, version, result = row
        if not ident(cmd) or cmd in seen or not integer(delta, -1, 1) or delta == 0 or not integer(version, i, i):
            raise ValueError('receipt identity')
        seen.add(cmd)
        total += delta
        if not integer(result, total, total):
            raise ValueError('receipt result')
    # This reference models all committed intents, not provider settlement.
    if value != total or outbox != sorted(seen) or encode(obj) != raw:
        raise ValueError('conservation or canonical encoding')
    return actor, epoch, owner, value, receipts, outbox


def connect(path):
    db = sqlite3.connect(path, isolation_level=None, timeout=5)
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('PRAGMA synchronous=FULL')
    db.executescript('''CREATE TABLE IF NOT EXISTS authority(actor TEXT PRIMARY KEY, epoch INTEGER, owner TEXT, version INTEGER, digest TEXT);
    CREATE TABLE IF NOT EXISTS projection(actor TEXT PRIMARY KEY, epoch INTEGER, owner TEXT, version INTEGER, value INTEGER, digest TEXT);
    CREATE TABLE IF NOT EXISTS receipt(actor TEXT, command TEXT, delta INTEGER, version INTEGER, value INTEGER, PRIMARY KEY(actor,command));
    CREATE TABLE IF NOT EXISTS outbox(actor TEXT, command TEXT, PRIMARY KEY(actor,command));''')
    return db


def restore(db, raw, fault=None):
    try:
        actor, epoch, owner, value, receipts, outbox = decode(raw)
    except (ValueError, TypeError, RecursionError, OverflowError):
        return 'invalid'
    version, checksum = len(receipts), digest(raw)
    db.execute('BEGIN IMMEDIATE')
    try:
        authority = db.execute('SELECT epoch,owner,version,digest FROM authority WHERE actor=?', (actor,)).fetchone()
        prior = db.execute('SELECT epoch,owner,version,value,digest FROM projection WHERE actor=?', (actor,)).fetchone()
        if authority != (epoch, owner, version, checksum):
            result = 'stale'
        elif prior and (prior[0] > epoch or prior[2] > version or (prior[0] == epoch and prior[1] != owner)):
            result = 'rollback'
        else:
            old_rows = db.execute('SELECT command,delta,version,value FROM receipt WHERE actor=? ORDER BY version LIMIT 65', (actor,)).fetchall()
            old_outbox = db.execute('SELECT command FROM outbox WHERE actor=? ORDER BY command LIMIT 65', (actor,)).fetchall()
            # Committed history must remain a prefix even when authority advances.
            if not prior and (old_rows or old_outbox):
                result = 'conflict'
            elif prior and (len(old_rows) != prior[2] or prior[3] != sum(r[1] for r in old_rows) or old_outbox != sorted((r[0],) for r in old_rows) or old_rows != [tuple(r) for r in receipts[:prior[2]]] or digest(encode([actor, prior[0], prior[1], prior[3], old_rows, [r[0] for r in old_outbox]])) != prior[4]):
                result = 'conflict'
            elif prior and prior[:3] == (epoch, owner, version):
                result = 'duplicate' if prior[4] == checksum else 'conflict'
            else:
                db.execute('INSERT INTO projection VALUES(?,?,?,?,?,?) ON CONFLICT(actor) DO UPDATE SET epoch=excluded.epoch,owner=excluded.owner,version=excluded.version,value=excluded.value,digest=excluded.digest', (actor, epoch, owner, version, value, checksum))
                if fault == 'projection':
                    raise RuntimeError('injected')
                db.execute('DELETE FROM receipt WHERE actor=?', (actor,))
                db.executemany('INSERT INTO receipt VALUES(?,?,?,?,?)', [(actor, *r) for r in receipts])
                if fault == 'receipt':
                    raise RuntimeError('injected')
                db.execute('DELETE FROM outbox WHERE actor=?', (actor,))
                db.executemany('INSERT INTO outbox VALUES(?,?)', [(actor, c) for c in outbox])
                if fault == 'outbox':
                    raise RuntimeError('injected')
                result = 'installed'
        db.execute('COMMIT')
        return result
    except BaseException:
        if db.in_transaction:
            db.execute('ROLLBACK')
        raise


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'db'
        self.a, self.b = connect(self.path), connect(self.path)
        self.addCleanup(self.a.close)
        self.addCleanup(self.b.close)
        self.first = encode(['a', 1, 'p', 1, [['x', 1, 1, 1]], ['x']])
        self.second = encode(['a', 2, 'b', 0, [['x', 1, 1, 1], ['y', -1, 2, 0]], ['x', 'y']])
        self.authorize(self.first)

    def authorize(self, raw):
        a,e,o,v,r,_ = decode(raw)
        self.a.execute('INSERT OR REPLACE INTO authority VALUES(?,?,?,?,?)', (a,e,o,len(r),digest(raw)))

    def state(self):
        return tuple(self.b.execute('SELECT * FROM '+t+' ORDER BY actor'+(',command' if t != 'projection' else '')).fetchall() for t in ('projection','receipt','outbox'))

    def test_restore_and_retry(self):
        self.assertEqual(restore(self.a,self.first),'installed')
        old = self.state()
        self.assertEqual(restore(self.b,self.first),'duplicate')
        self.assertEqual(self.state(),old)
        self.authorize(self.second)
        self.assertEqual(restore(self.a,self.first),'stale')
        self.assertEqual(restore(self.b,self.second),'installed')
        self.assertEqual(tuple(map(len,self.state())),(1,2,2))

    def test_rollback_all_three_stages(self):
        self.assertEqual(restore(self.a,self.first),'installed')
        old = self.state()
        self.authorize(self.second)
        for stage in ('projection','receipt','outbox'):
            with self.assertRaises(RuntimeError):
                restore(self.a,self.second,stage)
            self.assertEqual(self.state(),old)
        self.assertEqual(restore(self.a,self.second),'installed')
        db = connect(self.path)
        try:
            self.assertEqual(restore(db,self.second),'duplicate')
        finally:
            db.close()

    def test_rewritten_history(self):
        self.assertEqual(restore(self.a,self.first),'installed')
        old = self.state()
        bad = encode(['a', 2, 'b', -1, [['x', -1, 1, -1]], ['x']])
        self.authorize(bad)
        self.assertEqual(restore(self.a,bad),'conflict')
        self.assertEqual(self.state(),old)

    def test_corrupt_local_duplicate(self):
        self.assertEqual(restore(self.a,self.first),'installed')
        self.a.execute("DELETE FROM outbox WHERE actor='a'")
        self.assertEqual(restore(self.b,self.first),'conflict')

    def test_orphaned_receipt_and_bad_prior_digest(self):
        self.a.execute("INSERT INTO receipt VALUES('a','x',1,1,1)")
        old = self.state()
        self.assertEqual(restore(self.b,self.first),'conflict')
        self.assertEqual(self.state(),old)
        self.a.execute("DELETE FROM receipt")
        self.assertEqual(restore(self.a,self.first),'installed')
        self.a.execute("UPDATE projection SET digest='wrong'")
        self.authorize(self.second)
        old = self.state()
        self.assertEqual(restore(self.b,self.second),'conflict')
        self.assertEqual(self.state(),old)

    def test_bad_image(self):
        for raw in (self.first+b' ', b'null', b'['*2000+b']'*2000, b'x'*(MAX_BYTES+1), encode(['a',True,'p',0,[],[]])):
            self.assertEqual(restore(self.a,raw),'invalid')
        self.assertEqual(self.state(),([],[],[]))


if __name__ == '__main__':
    unittest.main(verbosity=2)
