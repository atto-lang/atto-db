"""Three-actor SQLite transaction witness, not a production provider or guest."""
import itertools
import os
import signal
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier

SCHEMA = '''
CREATE TABLE actor(id INTEGER PRIMARY KEY, epoch INTEGER NOT NULL, rev INTEGER NOT NULL, balance INTEGER NOT NULL CHECK(balance>=0)) STRICT;
INSERT INTO actor VALUES(1,1,0,100),(2,1,0,0),(3,1,0,0);
CREATE TABLE decision(tx TEXT PRIMARY KEY, amount INTEGER NOT NULL, expected INTEGER NOT NULL, outcome TEXT NOT NULL CHECK(outcome IN ('commit','abort'))) STRICT;
CREATE TABLE event(tx TEXT NOT NULL REFERENCES decision(tx), actor_id INTEGER NOT NULL REFERENCES actor(id), delta INTEGER NOT NULL, PRIMARY KEY(tx,actor_id)) STRICT;
CREATE TABLE outbox(tx TEXT PRIMARY KEY REFERENCES decision(tx)) STRICT;
CREATE TABLE inbox(tx TEXT PRIMARY KEY REFERENCES outbox(tx)) STRICT;
CREATE TABLE projection(singleton INTEGER PRIMARY KEY CHECK(singleton=1), total INTEGER NOT NULL) STRICT;
INSERT INTO projection VALUES(1,0);
'''


def connect(path):
    db = sqlite3.connect(path, isolation_level=None, timeout=10)
    db.execute('PRAGMA foreign_keys=ON')
    db.execute('PRAGMA synchronous=FULL')
    return db


def transfer(db, tx, amount, expected, epoch=1, boundary=lambda _: None):
    if tx not in ('a','b','c') or amount not in (40,60,80) or expected not in range(4) or epoch not in (1,2):
        raise ValueError('outside fixture domain')
    db.execute('BEGIN IMMEDIATE')
    try:
        actors = list(db.execute('SELECT epoch,rev,balance FROM actor ORDER BY id'))
        if any(a[0] != epoch for a in actors):
            return 'fenced'
        old = db.execute('SELECT amount,expected,outcome FROM decision WHERE tx=?',(tx,)).fetchone()
        if old is not None:
            return old[2] if old[:2] == (amount,expected) else 'collision'
        ok = all(a[1] == expected for a in actors) and actors[0][2] >= amount
        outcome = 'commit' if ok else 'abort'
        db.execute('INSERT INTO decision VALUES(?,?,?,?)',(tx,amount,expected,outcome))
        if ok:
            for actor, delta in enumerate((-amount,amount-10,10),1):
                db.execute('UPDATE actor SET rev=rev+1,balance=balance+? WHERE id=?',(delta,actor))
                db.execute('INSERT INTO event VALUES(?,?,?)',(tx,actor,delta))
            db.execute('INSERT INTO outbox VALUES(?)',(tx,))
        boundary('before')
        db.execute('COMMIT')
        boundary('after')
        return outcome
    finally:
        if db.in_transaction:
            db.execute('ROLLBACK')


def consume(db, tx, boundary=lambda _: None):
    db.execute('BEGIN IMMEDIATE')
    try:
        row = db.execute('SELECT d.amount FROM outbox o JOIN decision d USING(tx) WHERE o.tx=? AND d.outcome=\'commit\'',(tx,)).fetchone()
        if row is None:
            return 'missing'
        if db.execute('INSERT OR IGNORE INTO inbox VALUES(?)',(tx,)).rowcount == 0:
            return 'duplicate'
        db.execute('UPDATE projection SET total=total+?',row)
        boundary('before')
        db.execute('COMMIT')
        boundary('after')
        return 'applied'
    finally:
        if db.in_transaction:
            db.execute('ROLLBACK')


def inspect(db):
    return tuple(tuple(db.execute('SELECT * FROM '+t+' ORDER BY '+order)) for t,order in
                 [('actor','id'),('decision','tx'),('event','tx,actor_id'),('outbox','tx'),('inbox','tx'),('projection','singleton')])


def oracle(state, command):
    actors, decisions, events, outbox, inbox, projection = state
    tx, amount, expected = command
    old = {d[0]:d[1:] for d in decisions}.get(tx)
    if old:
        return state, old[2] if old[:2] == (amount,expected) else 'collision'
    ok = all(a[2] == expected for a in actors) and actors[0][3] >= amount
    outcome = 'commit' if ok else 'abort'
    decisions = tuple(sorted(decisions+((tx,amount,expected,outcome),)))
    if ok:
        deltas = (-amount,amount-10,10)
        actors = tuple((i,e,r+1,b+d) for (i,e,r,b),d in zip(actors,deltas))
        events = tuple(sorted(events+tuple((tx,i,d) for i,d in enumerate(deltas,1))))
        outbox = tuple(sorted(outbox+((tx,),)))
    return (actors,decisions,events,outbox,inbox,projection),outcome


class TheatreTransaction(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'db'
        self.db = connect(self.path)
        self.addCleanup(self.db.close)
        self.assertEqual(self.db.execute('PRAGMA journal_mode=WAL').fetchone()[0],'wal')
        self.db.executescript(SCHEMA)
        self.initial = inspect(self.db)

    def reset(self):
        self.db.executescript('BEGIN IMMEDIATE; DELETE FROM inbox; DELETE FROM outbox; DELETE FROM event; DELETE FROM decision; UPDATE actor SET epoch=1,rev=0,balance=CASE id WHEN 1 THEN 100 ELSE 0 END; UPDATE projection SET total=0; COMMIT;')

    def invariant(self):
        a,d,e,o,i,p = inspect(self.db)
        self.assertEqual(sum(x[3] for x in a),100)
        commits = {x[0]:x[1] for x in d if x[3]=='commit'}
        self.assertEqual({x[0] for x in o},set(commits))
        self.assertEqual(e,tuple(sorted((tx,j,delta) for tx,amount in commits.items() for j,delta in enumerate((-amount,amount-10,10),1))))
        self.assertEqual(p,((1,sum(commits[x[0]] for x in i)),))
        self.assertEqual(self.db.execute('PRAGMA integrity_check').fetchone(),('ok',))

    def test_histories_and_races(self):
        actions = [('a',60,0),('a',80,0),('b',60,0),('b',40,1),('c',80,1),('c',40,0)]
        for history in itertools.product(actions,repeat=3):
            self.reset(); state = self.initial
            for action in history:
                state,want = oracle(state,action)
                self.assertEqual(transfer(self.db,*action),want)
                self.assertEqual(inspect(self.db),state)
            self.invariant()
        with ThreadPoolExecutor(max_workers=2) as pool:
            for pair in itertools.product(actions,repeat=2):
                self.reset(); gate = Barrier(2,timeout=10)
                def worker(command):
                    with closing(connect(self.path)) as db:
                        gate.wait(); return transfer(db,*command)
                futures = [pool.submit(worker,a) for a in pair]
                got = tuple(f.result(timeout=20) for f in futures),inspect(self.db)
                legal = []
                for order in ((0,1),(1,0)):
                    state = self.initial; results = [None,None]
                    for j in order:
                        state,results[j] = oracle(state,pair[j])
                    legal.append((tuple(results),state))
                self.assertIn(got,legal); self.invariant()
        print('216 three-command histories; 36 two-writer races; 72 serial orders')

    def test_snapshot_and_fencing(self):
        with closing(connect(self.path)) as reader:
            reader.execute('BEGIN'); self.assertEqual(inspect(reader),self.initial)
            self.assertEqual(transfer(self.db,'a',60,0),'commit')
            self.assertEqual(inspect(reader),self.initial); reader.execute('ROLLBACK')
            self.assertNotEqual(inspect(reader),self.initial)
        self.assertEqual(transfer(self.db,'b',80,1),'abort')
        self.assertEqual(consume(self.db,'b'),'missing')
        self.db.execute('UPDATE actor SET epoch=2')
        self.assertEqual(transfer(self.db,'a',60,0),'fenced')
        self.assertEqual(transfer(self.db,'a',60,0,2),'commit')
        self.assertEqual(transfer(self.db,'a',80,0,2),'collision')
        self.assertEqual(consume(self.db,'a'),'applied')
        self.assertEqual(consume(self.db,'a'),'duplicate'); self.invariant()

    @unittest.skipUnless(os.name=='posix','POSIX kill required')
    def test_crash_cuts(self):
        for operation,phase in itertools.product(('transfer','consume'),('before','after')):
            self.reset()
            if operation=='consume':
                self.assertEqual(transfer(self.db,'a',60,0),'commit')
            before=inspect(self.db)
            proc=subprocess.run([sys.executable,__file__,'crash',str(self.path),operation,phase],timeout=20)
            self.assertEqual(proc.returncode,-signal.SIGKILL)
            with closing(connect(self.path)) as reopened:
                if phase=='before': self.assertEqual(inspect(reopened),before)
                if operation=='transfer':
                    expected,_=oracle(self.initial,('a',60,0))
                    if phase=='after': self.assertEqual(inspect(reopened),expected)
                    self.assertEqual(transfer(reopened,'a',60,0),'commit')
                    self.assertEqual(inspect(reopened),expected)
                else:
                    if phase=='after': self.assertEqual(inspect(reopened)[-2:],((('a',),),((1,60),)))
                    self.assertEqual(consume(reopened,'a'),'duplicate' if phase=='after' else 'applied')
                self.invariant()
        print('4 real SIGKILL boundaries; committed receipts and subscriber dedup recovery')


if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='crash':
        _,_,path,op,phase=sys.argv
        def cut(where):
            if where==phase: os.kill(os.getpid(),signal.SIGKILL)
        with closing(connect(path)) as db:
            if op=='transfer': transfer(db,'a',60,0,boundary=cut)
            else: consume(db,'a',boundary=cut)
        raise RuntimeError('crash boundary not reached')
    unittest.main()
