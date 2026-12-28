"""Finite reference for revocation/drain and multiple immutable row loans."""
from collections import deque
from dataclasses import dataclass, replace
import unittest

FREE, OPEN, DRAIN = range(3)
MAX_GEN, MAX_SERIAL = 2, 3
ACTORS = (0, 1)


@dataclass(frozen=True)
class State:
    phase: int = FREE
    generation: int = 0
    owner: int = 0
    serial: int = 0
    held: frozenset = frozenset()
    pins: frozenset = frozenset()


def can_start(s, token, actor):
    return (s.phase == OPEN and actor == s.owner and token in s.held
            and token not in s.pins and token[:2] == (s.generation, s.owner))


def successors(s):
    if s.phase == FREE and s.generation < MAX_GEN:
        for owner in ACTORS:
            yield "open", State(OPEN, s.generation + 1, owner)
    if s.phase == OPEN:
        if s.serial < MAX_SERIAL:
            token = (s.generation, s.owner, s.serial + 1)
            yield "borrow", replace(s, serial=s.serial + 1, held=s.held | {token})
        for token in s.held:
            if can_start(s, token, s.owner):
                yield "start", replace(s, pins=s.pins | {token})
            yield "release", replace(s, held=s.held - {token})
        # Cancellation revokes new access; previously started reads retain pins.
        yield "cancel", replace(s, phase=DRAIN, held=frozenset())
    for token in s.pins:
        yield "finish", replace(s, pins=s.pins - {token})
    if s.phase == DRAIN and not s.pins:
        yield "reclaim", replace(s, phase=FREE)


class MultiLoanModel(unittest.TestCase):
    def test_reachable_states(self):
        initial = State()
        queue, seen = deque([initial]), {initial}
        edges, denied, max_pins = 0, 0, 0
        while queue:
            s = queue.popleft()
            max_pins = max(max_pins, len(s.pins))
            if s.phase != OPEN:
                self.assertFalse(s.held)
            if s.phase == FREE:
                self.assertFalse(s.pins)
            for token in s.held | s.pins:
                self.assertEqual(token[:2], (s.generation, s.owner))
                self.assertTrue(1 <= token[2] <= s.serial)
            for gen in range(MAX_GEN + 1):
                for owner in ACTORS:
                    for serial in range(1, MAX_SERIAL + 1):
                        token = (gen, owner, serial)
                        for actor in ACTORS:
                            expected = (s.phase == OPEN and gen == s.generation
                                        and owner == s.owner == actor
                                        and token in s.held and token not in s.pins)
                            self.assertEqual(can_start(s, token, actor), expected)
                            denied += not expected
            for action, t in successors(s):
                edges += 1
                self.assertGreaterEqual(t.generation, s.generation)
                if action == "cancel":
                    self.assertEqual(s.pins, t.pins)
                    self.assertEqual(t.phase, DRAIN)
                if action == "reclaim":
                    self.assertFalse(s.pins)
                    self.assertFalse(t.pins)
                if action == "open":
                    self.assertFalse(s.pins)
                    self.assertGreater(t.generation, s.generation)
                if action == "borrow":
                    new = t.held - s.held
                    self.assertEqual(len(new), 1)
                    self.assertEqual(next(iter(new))[2], s.serial + 1)
                if action == "finish":
                    self.assertEqual(len(s.pins) - len(t.pins), 1)
                if t not in seen:
                    seen.add(t)
                    queue.append(t)
        self.assertEqual(max_pins, MAX_SERIAL)
        self.assertGreater(len(seen), 100)
        print(f"MULTI_ROW_MODEL states={len(seen)} edges={edges} denied={denied} max_pins={max_pins}")

    def test_cancellation_drain_and_fresh_incarnation(self):
        a, b = (1, 0, 1), (1, 0, 2)
        s = State(OPEN, 1, 0, 2, frozenset({a,b}), frozenset({a,b}))
        cancelled = next(t for action,t in successors(s) if action == "cancel")
        self.assertFalse(can_start(cancelled, a, 0))
        self.assertFalse(any(action == "reclaim" for action,_ in successors(cancelled)))
        first = next(t for action,t in successors(cancelled) if action == "finish")
        self.assertFalse(any(action == "reclaim" for action,_ in successors(first)))
        last = next(t for action,t in successors(first) if action == "finish")
        free = next(t for action,t in successors(last) if action == "reclaim")
        reopened = next(t for action,t in successors(free) if action == "open")
        new = next(t for action,t in successors(reopened) if action == "borrow")
        self.assertFalse(can_start(new, a, 0))
        self.assertFalse(can_start(new, b, 0))
        # Same-generation release cannot reissue an old serial.
        released = State(OPEN, 1, 0, 1)
        fresh = next(t for action,t in successors(released) if action == "borrow")
        self.assertFalse(can_start(fresh, a, 0))
        self.assertTrue(can_start(fresh, b, 0))
        self.assertFalse(can_start(fresh, b, 1))

if __name__ == "__main__":
    unittest.main()
