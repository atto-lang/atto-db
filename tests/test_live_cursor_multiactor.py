"""Three-client, two-tenant finite SQLite settlement witness (not guest code)."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from itertools import permutations, product
from pathlib import Path
from threading import Barrier
import sqlite3
import tempfile
import unittest

SCHEMA = '''
CREATE TABLE actors(t INTEGER, a INTEGER, epoch INTEGER, rev INTEGER, total INTEGER, PRIMARY KEY(t,a));
CREATE TABLE rows(t INTEGER, a INTEGER, k INTEGER, amount INTEGER, PRIMARY KEY(t,a,k));
CREATE TABLE receipts(t INTEGER, a INTEGER, op TEXT, expected INTEGER, k INTEGER, amount INTEGER, rev INTEGER, PRIMARY KEY(t,a,op));
CREATE TABLE outbox(t INTEGER, a INTEGER, rev INTEGER, op TEXT, PRIMARY KEY(t,a,rev));
INSERT INTO actors VALUES(1,7,1,0,0),(2,7,1,0,0);
'''
# Actions use the same actor id, key and operation id across two tenant scopes.
# Rotation is a compare-and-set, not an unconditional epoch assignment.
ACTIONS = ((1,1,'x',0,1,5), (1,1,'x',0,1,9), (1,1,'y',1,1,9),
           (2,1,'x',0,1,9), (2,1,'y',1,1,5), (1,1,'rotate',0,0,0),
           (1,2,'x',0,1,5), (2,1,'rotate',0,0,0))


def connect(path):
    db = sqlite3.connect(path, isolation_level=None, timeout=10)
    db.execute('PRAGMA synchronous=FULL')
    return db


def apply(db, action):
    t, epoch, op, expected, k, amount = action
    scope = (t, 7)
    db.execute('BEGIN IMMEDIATE')
    try:
        current, rev, total = db.execute('SELECT epoch,rev,total FROM actors WHERE t=? AND a=?', scope).fetchone()
        if current != epoch:
            return 'fenced'
        if op == 'rotate':
            db.execute('UPDATE actors SET epoch=epoch+1 WHERE t=? AND a=? AND epoch=?', (*scope, epoch))
            db.execute('COMMIT')
            return 'rotated'
        prior = db.execute('SELECT expected,k,amount FROM receipts WHERE t=? AND a=? AND op=?', (*scope,op)).fetchone()
        if prior is not None:
            return 'replayed' if prior == (expected,k,amount) else 'collision'
        if rev != expected:
            return 'conflict'
        old = db.execute('SELECT amount FROM rows WHERE t=? AND a=? AND k=?', (*scope,k)).fetchone()
        db.execute('INSERT INTO rows VALUES(?,?,?,?) ON CONFLICT(t,a,k) DO UPDATE SET amount=excluded.amount', (*scope,k,amount))
        db.execute('UPDATE actors SET rev=?,total=? WHERE t=? AND a=?', (rev+1,total-(old[0] if old else 0)+amount,*scope))
        db.execute('INSERT INTO receipts VALUES(?,?,?,?,?,?,?)', (*scope,op,expected,k,amount,rev+1))
        db.execute('INSERT INTO outbox VALUES(?,?,?,?)', (*scope,rev+1,op))
        db.execute('COMMIT')
        return 'committed'
    finally:
        if db.in_transaction:
            db.execute('ROLLBACK')


def snapshot(db):
    return tuple(tuple(db.execute(sql)) for sql in (
        'SELECT * FROM actors ORDER BY t,a', 'SELECT * FROM rows ORDER BY t,a,k',
        'SELECT * FROM receipts ORDER BY t,a,op', 'SELECT * FROM outbox ORDER BY t,a,rev'))


def model(actions):
    epochs = {1:1,2:1}
    rows, receipts, outbox = {}, {}, {}
    results = []
    for t,epoch,op,expected,k,amount in actions:
        rev = sum(tenant==t for tenant,_ in outbox)
        if epoch != epochs[t]: status = 'fenced'
        elif op == 'rotate':
            epochs[t] += 1
            status = 'rotated'
        elif (t,op) in receipts:
            status = 'replayed' if receipts[t,op][:3] == (expected,k,amount) else 'collision'
        elif expected != rev: status = 'conflict'
        else:
            rows[t,k] = amount
            receipts[t,op] = (expected,k,amount,rev+1)
            outbox[t,rev+1] = op
            status = 'committed'
        results.append(status)
    state = (tuple((t,7,epochs[t],sum(x==t for x,_ in outbox),sum(v for (x,_),v in rows.items() if x==t)) for t in (1,2)),
             tuple(sorted((t,7,k,v) for (t,k),v in rows.items())),
             tuple(sorted((t,7,op,*v) for (t,op),v in receipts.items())),
             tuple(sorted((t,7,rev,op) for (t,rev),op in outbox.items())))
    return tuple(results),state


def legal(actions):
    result = set()
    for order in permutations(range(3)):
        statuses,state = model([actions[i] for i in order])
        result.add((tuple(statuses[order.index(i)] for i in range(3)),state))
    return result


class MultiActor(unittest.TestCase):
    def test_all_triples(self):
        with tempfile.TemporaryDirectory() as tmp, closing(connect(Path(tmp)/'state.db')) as db, ThreadPoolExecutor(max_workers=3) as pool:
            path = Path(tmp)/'state.db'
            self.assertEqual(db.execute('PRAGMA journal_mode=WAL').fetchone()[0], 'wal')
            db.executescript(SCHEMA)
            count = 0
            for actions in product(ACTIONS, repeat=3):
                db.executescript('BEGIN IMMEDIATE; DELETE FROM rows; DELETE FROM receipts; DELETE FROM outbox; UPDATE actors SET epoch=1,rev=0,total=0; COMMIT;')
                barrier = Barrier(3, timeout=10)
                def worker(action):
                    with closing(connect(path)) as writer:
                        barrier.wait()
                        return apply(writer,action)
                futures = [pool.submit(worker,a) for a in actions]
                observed = tuple(f.result(timeout=15) for f in futures),snapshot(db)
                self.assertIn(observed,legal(actions),actions)
                count += 1
            self.assertEqual(count,512)
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone(),('ok',))
            print('PASS 512 three-client races; 3072 serial permutations per mode')

    def test_negative_controls(self):
        triple = (ACTIONS[0],ACTIONS[3],ACTIONS[0])
        statuses,state = model(triple)
        admissible = legal(triple)
        self.assertIn((statuses,state),admissible)
        self.assertNotIn((('committed','committed','committed'),state),admissible)
        self.assertNotIn((statuses,(state[0],state[1][:-1],state[2],state[3])),admissible)
        self.assertNotIn((statuses,(state[0],state[1],state[2],state[3][:-1])),admissible)
        self.assertNotIn((statuses,(state[0],state[1],state[2][:-1],state[3])),admissible)
        print('PASS four inconsistent outcome controls rejected')


if __name__ == '__main__':
    unittest.main()
