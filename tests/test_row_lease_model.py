"""Bounded reference for row leases: not a driver or compiler borrow checker."""
from collections import deque
from dataclasses import dataclass, replace
import unittest

LIMIT = 3  # exhausted generation retires rather than wraps
OWNERS = (0, 1)


@dataclass(frozen=True)
class State:
    generation: int = 0
    owner: int = 0
    open: bool = False
    live: tuple = ()
    stale: tuple = ()


def actions(s):
    # Each view is a (generation, owner) pair. One live lease per identity
    # suffices for this abstract state machine. No allocation/timing claims.
    if not s.open and s.generation < LIMIT:
        for actor in OWNERS:
            yield "open", replace(s, generation=s.generation + 1,
                                  owner=actor, open=True)
    if s.open:
        token = (s.generation, s.owner)
        if token not in s.live:
            yield "borrow", replace(s, live=s.live + (token,))
        # Release invalidates lease before buffer reuse.
        yield "close", replace(s, open=False, live=(),
                              stale=tuple(sorted(set(s.stale + s.live))))
        if not s.live:
            for actor in OWNERS:
                if actor != s.owner and s.generation < LIMIT:
                    yield "handoff", replace(s, generation=s.generation + 1,
                                             owner=actor)
    for token in s.live:
        yield "release", replace(s, live=tuple(x for x in s.live if x != token),
                                stale=tuple(sorted(set(s.stale + (token,)))))
    # Tokens for repeated borrows require a separate lease incarnation;
    # this abstraction conservatively never reissues a released identity.


def can_read(s, token, actor):
    return (s.open and token in s.live and token == (s.generation, s.owner)
            and actor == s.owner)


def successors(s):
    for action, t in actions(s):
        if action == "borrow" and t.live[0] in s.stale:
            continue
        yield action, t


class RowLeaseModel(unittest.TestCase):
    def test_reachable_states(self):
        initial = State()
        queue, seen = deque([initial]), {initial}
        edges = 0
        while queue:
            s = queue.popleft()
            self.assertFalse(set(s.live) & set(s.stale))
            for gen in range(LIMIT + 1):
                for owner in OWNERS:
                    for actor in OWNERS:
                        token = (gen, owner)
                        expected = (s.open and gen == s.generation and
                                    owner == s.owner == actor and token in s.live)
                        self.assertEqual(can_read(s, token, actor), expected)
                        if token in s.stale:
                            self.assertFalse(can_read(s, token, actor))
            if not s.open:
                self.assertFalse(s.live)
            for action, t in successors(s):
                edges += 1
                self.assertGreaterEqual(t.generation, s.generation)
                self.assertLessEqual(t.generation, LIMIT)
                if action == "handoff":
                    self.assertFalse(s.live)
                if action == "close":
                    self.assertFalse(t.live)
                if t not in seen:
                    seen.add(t)
                    queue.append(t)
        self.assertGreater(len(seen), 50)
        self.assertGreater(edges, 50)
        print(f"ROW_LEASE_MODEL states={len(seen)} edges={edges}")

    def test_negative_controls(self):
        s = State(2, 1, True, ((2, 1),), ((1, 0),))
        self.assertTrue(can_read(s, (2, 1), 1))
        self.assertFalse(can_read(s, (2, 1), 0))
        self.assertFalse(can_read(s, (1, 0), 0))
        self.assertFalse(can_read(s, (1, 0), 1))
        closed = replace(s, open=False, live=(), stale=((1, 0), (2, 1)))
        self.assertFalse(can_read(closed, (2, 1), 1))
        exhausted = State(LIMIT, 0, False)
        self.assertEqual(list(successors(exhausted)), [])


if __name__ == "__main__":
    unittest.main()
