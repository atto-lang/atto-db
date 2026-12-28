"""Concurrent SQLite refinement of the bounded atomic actor fixture, not guest code."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from itertools import product
from pathlib import Path
from threading import Barrier
import tempfile
import unittest

from test_live_cursor_actor_atomicity import ACTIONS, INITIAL, SCHEMA, apply, connect, inspect, oracle


def execute(db, action):
    if action == 'rotate':
        db.execute('UPDATE actor SET epoch=2 WHERE singleton=1')
        return 'rotated'
    return apply(db, *action[:5], abort=action[5])


def legal_results(initial, left, right):
    outcomes = set()
    for order in ((0, 1), (1, 0)):
        state = initial
        results = [None, None]
        actions = (left, right)
        for slot in order:
            state, results[slot] = oracle(state, actions[slot])
        outcomes.add((tuple(results), state))
    return outcomes


class ConcurrentActorReference(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'race.sqlite'
        self.db = connect(self.path)
        self.addCleanup(self.db.close)
        self.assertEqual(self.db.execute('PRAGMA journal_mode=WAL').fetchone()[0], 'wal')
        self.db.executescript(SCHEMA)

    def reset(self, prefix):
        self.db.executescript('BEGIN IMMEDIATE; DELETE FROM receipts; DELETE FROM outbox; DELETE FROM orders; UPDATE actor SET epoch=1,version=0,total=0; COMMIT;')
        state = INITIAL
        for action in prefix:
            state, expected = oracle(state, action)
            self.assertEqual(execute(self.db, action), expected)
        self.assertEqual(inspect(self.db), state)
        return state

    def race(self, pool, actions):
        barrier = Barrier(2, timeout=10)
        def worker(action):
            with closing(connect(self.path)) as db:
                barrier.wait()
                return execute(db, action)
        futures = [pool.submit(worker, action) for action in actions]
        return tuple(f.result(timeout=15) for f in futures)

    def test_pairwise_linearizability(self):
        first = ACTIONS[0]
        prefixes = ((), (first,), ('rotate',), (first, 'rotate'))
        races = 0
        with ThreadPoolExecutor(max_workers=2) as pool:
            for prefix, left, right in product(prefixes, ACTIONS, ACTIONS):
                initial = self.reset(prefix)
                observed = self.race(pool, (left, right)), inspect(self.db)
                self.assertIn(observed, legal_results(initial, left, right), (prefix, left, right))
                races += 1
        self.assertEqual(races, 256)
        print(f'PASS {races} independent-connection races; both serial orders checked per race')

    def test_snapshot_during_commit_and_handoff(self):
        initial = self.reset((ACTIONS[0],))
        with closing(connect(self.path)) as reader, closing(connect(self.path)) as writer:
            reader.execute('BEGIN')
            self.assertEqual(inspect(reader), initial)
            expected, status = oracle(initial, ACTIONS[2])
            self.assertEqual(execute(writer, ACTIONS[2]), status)
            expected, status = oracle(expected, 'rotate')
            self.assertEqual(execute(writer, 'rotate'), status)
            self.assertEqual(inspect(reader), initial)
            reader.execute('ROLLBACK')
            self.assertEqual(inspect(reader), expected)
            self.assertEqual(execute(writer, ACTIONS[0]), 'fenced')
            self.assertEqual(inspect(reader), expected)

    def test_oracle_negative_controls(self):
        initial = self.reset(())
        outcomes = legal_results(initial, ACTIONS[0], ACTIONS[0])
        committed, _ = oracle(initial, ACTIONS[0])
        self.assertNotIn((('committed', 'committed'), committed), outcomes)
        self.assertNotIn((('committed', 'replayed'), INITIAL), outcomes)
        broken = committed[:3] + ((),)
        self.assertNotIn((('committed', 'replayed'), broken), outcomes)
        rotated, _ = oracle(initial, 'rotate')
        self.assertNotIn((('committed', 'rotated'), rotated), legal_results(initial, ACTIONS[0], 'rotate'))
        print('PASS four inconsistent outcome controls rejected')


if __name__ == '__main__':
    unittest.main()
