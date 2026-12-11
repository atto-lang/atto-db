"""Bounded transaction-group and durable cursor oracle; not production or guest code."""
import itertools
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

SCHEMA = '''
CREATE TABLE orders(id INTEGER PRIMARY KEY, amount INTEGER NOT NULL);
CREATE TABLE meta(singleton INTEGER PRIMARY KEY CHECK(singleton=1), generation INTEGER NOT NULL, head INTEGER NOT NULL, floor INTEGER NOT NULL);
INSERT INTO meta VALUES(1,1,0,0);
CREATE TABLE groups(seq INTEGER PRIMARY KEY, payload TEXT NOT NULL);
CREATE TABLE subscriber(singleton INTEGER PRIMARY KEY CHECK(singleton=1), generation INTEGER NOT NULL, seq INTEGER NOT NULL, rows TEXT NOT NULL);
'''


def encode(rows):
    return json.dumps(sorted(rows.items()), separators=(',', ':'))


def decode(payload):
    return dict(json.loads(payload))


def metadata(db):
    return db.execute('SELECT generation,head,floor FROM meta').fetchone()


def view(db):
    return dict(db.execute('SELECT id,amount FROM orders WHERE amount>=10 ORDER BY id'))


def write(db, changes, commit=True):
    if not 1 <= len(changes) <= 4:
        raise ValueError('group bound')
    if any(key not in (1, 2) or amount not in (None, 5, 10, 20) for key, amount in changes):
        raise ValueError('fixture domain')
    db.execute('BEGIN IMMEDIATE')
    try:
        for key, amount in changes:
            if amount is None:
                db.execute('DELETE FROM orders WHERE id=?', (key,))
            else:
                db.execute('INSERT INTO orders VALUES(?,?) ON CONFLICT(id) DO UPDATE SET amount=excluded.amount', (key, amount))
        db.execute('UPDATE meta SET head=head+1')
        head = metadata(db)[1]
        db.execute('INSERT INTO groups VALUES(?,?)', (head, json.dumps(changes)))
        db.execute('COMMIT' if commit else 'ROLLBACK')
    except BaseException:
        if db.in_transaction:
            db.execute('ROLLBACK')
        raise


def resnapshot(db):
    db.execute('BEGIN IMMEDIATE')
    try:
        generation, head, _ = metadata(db)
        rows = encode(view(db))
        db.execute('INSERT OR REPLACE INTO subscriber VALUES(1,?,?,?)', (generation, head, rows))
        db.execute('COMMIT')
    finally:
        if db.in_transaction:
            db.execute('ROLLBACK')


def saved(db):
    generation, seq, rows = db.execute('SELECT generation,seq,rows FROM subscriber').fetchone()
    return generation, seq, decode(rows)


def consume(db, fault=False):
    db.execute('BEGIN IMMEDIATE')
    try:
        generation, head, floor = metadata(db)
        old_generation, seq, rows = saved(db)
        if generation != old_generation or not floor <= seq <= head:
            raise ValueError('resnapshot required')
        if seq == head:
            return False
        entry = db.execute('SELECT payload FROM groups WHERE seq=?', (seq+1,)).fetchone()
        if entry is None:
            raise ValueError('resnapshot required')
        changes = json.loads(entry[0])
        if not 1 <= len(changes) <= 4:
            raise ValueError('invalid group')
        for key, amount in changes:
            if amount is None or amount < 10:
                rows.pop(key, None)
            else:
                rows[key] = amount
        db.execute('UPDATE subscriber SET rows=?', (encode(rows),))
        if fault:
            raise RuntimeError('injected interruption')
        db.execute('UPDATE subscriber SET seq=?', (seq+1,))
        db.execute('COMMIT')
        return True
    finally:
        if db.in_transaction:
            db.execute('ROLLBACK')


class GroupReference(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'db.sqlite'
        self.db = self.connect()
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.executescript(SCHEMA)
        resnapshot(self.db)

    def connect(self):
        db = sqlite3.connect(self.path, isolation_level=None)
        self.addCleanup(db.close)
        return db

    def test_histories(self):
        choices = tuple(itertools.product((None, 5, 10, 20), repeat=2))
        actions = tuple(([(1, a), (2, b)], commit) for a, b in choices for commit in (False, True))
        histories = 0
        for first, second in itertools.product(actions, repeat=2):
            self.db.executescript('DELETE FROM orders; DELETE FROM groups; UPDATE meta SET head=0,floor=0;')
            resnapshot(self.db)
            expected = {}
            seq = 0
            for group, commit in (first, second):
                before = saved(self.db)
                write(self.db, group, commit)
                self.assertEqual(saved(self.db), before)
                if commit:
                    seq += 1
                    for key, amount in group:
                        if amount is None or amount < 10:
                            expected.pop(key, None)
                        else:
                            expected[key] = amount
                self.assertEqual(consume(self.db), commit)
                self.assertEqual(saved(self.db), (1, seq, expected))
                self.assertEqual(view(self.db), expected)
                self.assertFalse(consume(self.db))
            histories += 1
        self.assertEqual(histories, 1024)
        print('PASS 1024 histories, 2048 two-row transactions, 10240 checks')

    def test_reopen_and_interruption(self):
        write(self.db, [(1, 10), (2, 20)])
        with self.assertRaises(RuntimeError):
            consume(self.db, fault=True)
        with self.connect() as reopened:
            self.assertEqual(saved(reopened), (1, 0, {}))
            self.assertTrue(consume(reopened))
            self.assertEqual(saved(reopened), (1, 1, {1: 10, 2: 20}))
        self.assertFalse(consume(self.db))

    def test_retention_generation_gap_and_bounds(self):
        write(self.db, [(1, 10), (2, 20)])
        self.db.executescript('BEGIN; DELETE FROM groups; UPDATE meta SET floor=head; COMMIT;')
        with self.assertRaisesRegex(ValueError, 'resnapshot'):
            consume(self.db)
        resnapshot(self.db)
        self.db.execute('UPDATE meta SET generation=2')
        with self.assertRaisesRegex(ValueError, 'resnapshot'):
            consume(self.db)
        resnapshot(self.db)
        write(self.db, [(1, 5)])
        self.db.execute('DELETE FROM groups WHERE seq=2')
        with self.assertRaisesRegex(ValueError, 'resnapshot'):
            consume(self.db)
        self.assertEqual(saved(self.db), (2, 1, {1: 10, 2: 20}))
        for changes in ([], [(1, 10)]*5, [(3, 10)]):
            with self.assertRaises(ValueError):
                write(self.db, changes)
        self.assertEqual(metadata(self.db), (2, 2, 1))


if __name__ == '__main__':
    unittest.main()
