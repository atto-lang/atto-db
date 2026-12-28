"""Fixed three-voter durable ballot reference, not Raft or commit authority."""
import hashlib
import hmac
import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

MEMBERS = ('a', 'b', 'c')
MAX = (1 << 63) - 1
DOMAIN = b'atto/nonstop/vote/v1\x00'


def body(scope, epoch, candidate):
    if type(scope) is not str or not 1 <= len(scope) <= 128 or type(epoch) is not int or not 1 <= epoch <= MAX or candidate not in MEMBERS:
        raise ValueError('invalid ballot')
    return json.dumps([scope, epoch, candidate], separators=(',', ':'), ensure_ascii=True).encode('ascii')


def tag(key, voter, ballot):
    return hmac.new(key, DOMAIN + voter.encode('ascii') + b'\x00' + ballot, hashlib.sha256).hexdigest()


def connect(path, scope, voter):
    if voter not in MEMBERS:
        raise ValueError('member')
    db = sqlite3.connect(path, isolation_level=None, timeout=5)
    try:
        db.execute('PRAGMA journal_mode=WAL')
        db.execute('PRAGMA synchronous=FULL')
        db.execute('CREATE TABLE IF NOT EXISTS vote(singleton INTEGER PRIMARY KEY CHECK(singleton=1), scope TEXT NOT NULL, voter TEXT NOT NULL, epoch INTEGER NOT NULL, candidate TEXT NOT NULL)')
        db.execute('INSERT OR IGNORE INTO vote VALUES(1,?,?,0,?)', (scope, voter, ''))
        if db.execute('SELECT scope,voter FROM vote').fetchone() != (scope, voter):
            raise ValueError('store identity')
        return db
    except BaseException:
        db.close()
        raise


def vote(db, scope, voter, key, epoch, candidate, fault=False):
    ballot = body(scope, epoch, candidate)
    if voter not in MEMBERS or type(key) is not bytes or len(key) < 32:
        raise ValueError('voter or key')
    db.execute('BEGIN IMMEDIATE')
    try:
        row = db.execute('SELECT scope,voter,epoch,candidate FROM vote').fetchone()
        if row is None or row[:2] != (scope, voter) or epoch < row[2] or (epoch == row[2] and candidate != row[3]):
            db.execute('COMMIT')
            return None
        if epoch > row[2]:
            db.execute('UPDATE vote SET epoch=?,candidate=? WHERE singleton=1', (epoch, candidate))
        if fault:
            raise RuntimeError('injected before commit')
        db.execute('COMMIT')
        return (voter, tag(key, voter, ballot))
    except BaseException:
        if db.in_transaction:
            db.execute('ROLLBACK')
        raise


def certificate(keys, scope, epoch, candidate, votes):
    ballot = body(scope, epoch, candidate)
    if set(keys) != set(MEMBERS) or any(type(k) is not bytes or len(k) < 32 for k in keys.values()) or len(set(keys.values())) != 3:
        return False
    if type(votes) not in (list, tuple) or not 2 <= len(votes) <= 3:
        return False
    seen = set()
    for record in votes:
        if type(record) not in (list, tuple) or len(record) != 2:
            return False
        voter, signature = record
        if type(voter) is not str or voter not in MEMBERS or voter in seen or type(signature) is not str or len(signature) != 64 or not signature.isascii():
            return False
        if not hmac.compare_digest(signature, tag(keys[voter], voter, ballot)):
            return False
        seen.add(voter)
    return True


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.keys = {v: bytes([i + 1])*32 for i, v in enumerate(MEMBERS)}

    def ballot(self, voter, epoch, candidate, fault=False):
        db = connect(self.path/voter, 'scope', voter)
        try:
            return vote(db, 'scope', voter, self.keys[voter], epoch, candidate, fault)
        finally:
            db.close()

    def test_restart_and_stale(self):
        first = self.ballot('a', 1, 'a')
        self.assertEqual(self.ballot('a', 1, 'a'), first)
        self.assertIsNone(self.ballot('a', 1, 'b'))
        self.assertIsNotNone(self.ballot('a', 2, 'b'))
        self.assertIsNone(self.ballot('a', 1, 'a'))
        with self.assertRaises(ValueError):
            connect(self.path/'a', 'other', 'a')

    def test_certificate_controls(self):
        a, b = [self.ballot(v, 1, 'a') for v in ('a','b')]
        self.assertTrue(certificate(self.keys, 'scope', 1, 'a', [a,b]))
        for records in ([a], [a,a], [a,('z',b[1])], [a,('b','0'*64)]):
            self.assertFalse(certificate(self.keys, 'scope', 1, 'a', records))
        for scope, epoch, candidate in [('other',1,'a'),('scope',2,'a'),('scope',1,'b')]:
            self.assertFalse(certificate(self.keys, scope, epoch, candidate, [a,b]))
        self.assertFalse(certificate(dict.fromkeys(MEMBERS, self.keys['a']), 'scope', 1, 'a', [a,b]))

    def test_failure_atomicity(self):
        with self.assertRaises(RuntimeError):
            self.ballot('a', 1, 'a', True)
        self.assertIsNotNone(self.ballot('a', 1, 'b'))
        self.assertIsNone(self.ballot('a', 1, 'a'))

    def test_racing_candidates(self):
        self.assertIsNotNone(self.ballot('a', 1, 'c'))
        for epoch in range(2, 18):
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda c: self.ballot('a', epoch, c), ('a','b')))
            self.assertEqual(sum(x is not None for x in results), 1)


if __name__ == '__main__':
    unittest.main(verbosity=2)
