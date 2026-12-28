"""Process-crash and race tests of the local SQLite reference, not power-loss tests."""
import multiprocessing as mp
import os
import tempfile
import unittest
from pathlib import Path
from nonstop_fenced_store import apply, connect, promote


def worker(path, gate, results, operation, arg):
    db = connect(path)
    gate.wait(10)
    if operation == 'promote':
        result = promote(db, 'actor', 1, 'a', arg)
    elif operation == 'write':
        result = apply(db, 'actor', 1, 'a', 'x', arg)
    else:
        raise ValueError(operation)
    results.put(result)
    db.close()


def crash(path, before_commit):
    db = connect(path)
    if before_commit:
        def trace(sql):
            if sql.startswith('INSERT INTO outbox'):
                os._exit(71)
        db.set_trace_callback(trace)
    result = apply(db, 'actor', 1, 'a', 'x', 1)
    os._exit(72 if result == ('committed', 1, 1) else 73)


class ProcessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = str(Path(self.tmp.name) / 'actor.db')
        self.ctx = mp.get_context('spawn')
        self.reset()

    def reset(self):
        db = connect(self.path)
        db.executescript("DELETE FROM outbox; DELETE FROM receipt; DELETE FROM actor; INSERT INTO actor VALUES('actor',1,'a',0,0);")
        db.close()

    def join(self, p):
        p.join(15)
        if p.is_alive():
            p.kill()
            p.join()
            self.fail('worker timeout')

    def race(self, ops):
        gate = self.ctx.Event()
        results = self.ctx.Queue()
        ps = [self.ctx.Process(target=worker, args=(self.path, gate, results, op, arg)) for op, arg in ops]
        try:
            for p in ps:
                p.start()
            gate.set()
            for p in ps:
                self.join(p)
                self.assertEqual(p.exitcode, 0)
            return [results.get(timeout=3) for p in ps]
        finally:
            for p in ps:
                if p.is_alive():
                    p.kill(); p.join()
            results.close(); results.join_thread()

    def state(self):
        db = connect(self.path)
        try:
            return (db.execute('SELECT epoch,owner,version,value FROM actor').fetchone(),
                    db.execute('SELECT command,delta,version,value FROM receipt ORDER BY command').fetchall(),
                    db.execute('SELECT command FROM outbox ORDER BY command').fetchall())
        finally:
            db.close()

    def test_competing_promotions(self):
        for _ in range(12):
            self.reset()
            self.assertEqual(sorted(self.race([('promote','b'),('promote','c')])), [False,True])
            state, receipts, outbox = self.state()
            self.assertEqual(state[0], 2)
            self.assertIn(state[1], ('b','c'))
            db = connect(self.path)
            try:
                self.assertEqual(apply(db,'actor',1,'a','x',1), ('stale',))
            finally:
                db.close()
            self.assertEqual(self.state(), (state, receipts, outbox))

    def test_competing_payloads(self):
        for _ in range(12):
            self.reset()
            outcomes = self.race([('write',1),('write',-1)])
            self.assertEqual(sorted(x[0] for x in outcomes), ['committed','conflict'])
            state, receipts, outbox = self.state()
            self.assertEqual(state[2], 1)
            self.assertIn(state[3], (-1,1))
            self.assertEqual(receipts, [('x',state[3],1,state[3])])
            self.assertEqual(outbox, [('x',)])

    def test_crash_before_and_after_commit(self):
        for before in (True,False):
            self.reset()
            p = self.ctx.Process(target=crash, args=(self.path,before))
            p.start(); self.join(p)
            self.assertEqual(p.exitcode, 71 if before else 72)
            expected = ((1,'a',0,0),[],[]) if before else ((1,'a',1,1),[('x',1,1,1)],[('x',)])
            self.assertEqual(self.state(), expected)
            db = connect(self.path)
            try:
                self.assertTrue(promote(db,'actor',1,'a','b'))
                self.assertEqual(apply(db,'actor',2,'b','x',1), ('committed' if before else 'duplicate',1,1))
            finally:
                db.close()
            self.assertEqual(self.state(), ((2,'b',1,1),[('x',1,1,1)],[('x',)]))


if __name__ == '__main__':
    unittest.main(verbosity=2)
