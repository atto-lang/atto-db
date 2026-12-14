"""Bounded SQLite actor/relational/outbox fixture; not an Atto guest or production provider."""
import itertools
import os
import signal
import sqlite3
import subprocess
import sys
from contextlib import closing
import tempfile
import unittest
from pathlib import Path

SCHEMA = '''
CREATE TABLE actor(singleton INTEGER PRIMARY KEY CHECK(singleton=1), epoch INTEGER NOT NULL, version INTEGER NOT NULL, total INTEGER NOT NULL);
INSERT INTO actor VALUES(1,1,0,0);
CREATE TABLE orders(id INTEGER PRIMARY KEY, amount INTEGER NOT NULL);
CREATE TABLE receipts(op TEXT PRIMARY KEY, expected INTEGER NOT NULL, id INTEGER NOT NULL, amount INTEGER NOT NULL, version INTEGER NOT NULL);
CREATE TABLE outbox(version INTEGER PRIMARY KEY, op TEXT NOT NULL UNIQUE);
'''


def connect(path):
    db = sqlite3.connect(path, isolation_level=None)
    db.execute('PRAGMA synchronous=FULL')
    return db


def apply(db, epoch, op, expected, key, amount, *, abort=False, boundary=lambda _: None):
    if key not in (1, 2) or amount not in (0, 5, 10) or epoch not in (1, 2) or expected not in range(5):
        raise ValueError('outside bounded fixture domain')
    db.execute('BEGIN IMMEDIATE')
    try:
        current, version, total = db.execute('SELECT epoch,version,total FROM actor').fetchone()
        if epoch != current:
            return 'fenced'
        prior = db.execute('SELECT expected,id,amount,version FROM receipts WHERE op=?', (op,)).fetchone()
        if prior is not None:
            return 'replayed' if prior[:3] == (expected, key, amount) else 'collision'
        if expected != version:
            return 'conflict'
        old = db.execute('SELECT amount FROM orders WHERE id=?', (key,)).fetchone()
        db.execute('INSERT INTO orders VALUES(?,?) ON CONFLICT(id) DO UPDATE SET amount=excluded.amount', (key, amount))
        db.execute('UPDATE actor SET version=?,total=? WHERE singleton=1', (version+1, total-(old[0] if old else 0)+amount))
        db.execute('INSERT INTO receipts VALUES(?,?,?,?,?)', (op, expected, key, amount, version+1))
        db.execute('INSERT INTO outbox VALUES(?,?)', (version+1, op))
        if abort:
            return 'aborted'
        boundary('before')
        db.execute('COMMIT')
        boundary('after')
        return 'committed'
    finally:
        if db.in_transaction:
            db.execute('ROLLBACK')


def inspect(db):
    return (db.execute('SELECT epoch,version,total FROM actor').fetchone(),
            tuple(db.execute('SELECT id,amount FROM orders ORDER BY id')),
            tuple(db.execute('SELECT op,expected,id,amount,version FROM receipts ORDER BY op')),
            tuple(db.execute('SELECT version,op FROM outbox ORDER BY version')))


INITIAL = ((1, 0, 0), (), (), ())


def oracle(state, action):
    (epoch, version, total), rows, receipts, outbox = state
    if action == 'rotate':
        return ((2, version, total), rows, receipts, outbox), 'rotated'
    e, op, expected, key, amount, abort = action
    if e != epoch:
        return state, 'fenced'
    prior = {r[0]: r[1:] for r in receipts}.get(op)
    if prior is not None:
        return state, 'replayed' if prior[:3] == (expected, key, amount) else 'collision'
    if version != expected:
        return state, 'conflict'
    if abort:
        return state, 'aborted'
    new_rows = dict(rows)
    new_rows[key] = amount
    return ((epoch, version+1, sum(new_rows.values())), tuple(sorted(new_rows.items())),
            tuple(sorted(receipts+((op, expected, key, amount, version+1),))),
            outbox+((version+1, op),)), 'committed'


ACTIONS = ((1,'a',0,1,5,False), (1,'a',0,1,10,False), (1,'b',1,2,10,False),
           (1,'b',1,2,10,True), (2,'a',0,1,5,False), (2,'b',1,2,0,False),
           (2,'c',2,1,0,False), 'rotate')


class AtomicActorReference(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'fixture.sqlite'
        self.db = connect(self.path)
        self.addCleanup(self.db.close)
        self.assertEqual(self.db.execute('PRAGMA journal_mode=WAL').fetchone()[0], 'wal')
        self.db.executescript(SCHEMA)

    def test_finite_refinement(self):
        count = 0
        statuses = set()
        for history in itertools.product(ACTIONS, repeat=3):
            self.db.executescript('DELETE FROM receipts; DELETE FROM outbox; DELETE FROM orders; UPDATE actor SET epoch=1,version=0,total=0;')
            state = INITIAL
            for action in history:
                state, want = oracle(state, action)
                if action == 'rotate':
                    self.db.execute('UPDATE actor SET epoch=2')
                    got = 'rotated'
                else:
                    got = apply(self.db, *action[:5], abort=action[5])
                self.assertEqual(got, want, history)
                self.assertEqual(inspect(self.db), state, history)
                statuses.add(got)
                count += 1
        self.assertEqual(count, 1536)
        self.assertEqual(statuses, {'committed','fenced','replayed','collision','conflict','aborted','rotated'})
        print('PASS 512 histories, 1536 actions, 3072 model/SQLite comparisons')

    @unittest.skipUnless(os.name == 'posix', 'POSIX SIGKILL required')
    def test_process_kill(self):
        for phase, op, expected, key, amount in [('before','a',0,1,5), ('after','b',0,2,10)]:
            child = subprocess.run([sys.executable, __file__, 'crash', str(self.path), phase, op,
                                    str(expected), str(key), str(amount)], timeout=20)
            self.assertEqual(child.returncode, -signal.SIGKILL)
            with closing(connect(self.path)) as reopened:
                want = INITIAL if phase == 'before' else oracle(INITIAL, (1,op,expected,key,amount,False))[0]
                self.assertEqual(inspect(reopened), want)
                self.assertEqual(reopened.execute('PRAGMA integrity_check').fetchone(), ('ok',))
                if phase == 'after':
                    self.assertEqual(apply(reopened, 1, op, expected, key, amount), 'replayed')
                    reopened.execute('UPDATE actor SET epoch=2')
                    self.assertEqual(apply(reopened, 1, op, expected, key, amount), 'fenced')
                    self.assertEqual(inspect(reopened), oracle(want, 'rotate')[0])
        print('PASS actual SIGKILL before/after commit, reopen, replay and stale epoch rejection')


if __name__ == '__main__':
    if len(sys.argv) == 8 and sys.argv[1] == 'crash':
        _, _, path, phase, op, expected, key, amount = sys.argv
        def boundary(p):
            if p == phase:
                os.kill(os.getpid(), signal.SIGKILL)
        with closing(connect(path)) as db:
            apply(db, 1, op, int(expected), int(key), int(amount), boundary=boundary)
        sys.exit(99)
    unittest.main()
