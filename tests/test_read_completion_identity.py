"""Completion identity refinement: finite atomic reference, not driver code."""
from collections import deque
from dataclasses import dataclass, replace
import unittest

FREE, OPEN, DRAIN = range(3)
GEN_MAX, READ_MAX = 2, 3
LOANS = (0, 1)


@dataclass(frozen=True)
class State:
    phase: int = FREE
    generation: int = 0
    serial: int = 0
    pins: frozenset = frozenset()
    done: frozenset = frozenset()


def start(s, loan):
    if (s.phase != OPEN or loan not in LOANS or s.serial >= READ_MAX
            or any(t[1] == loan for t in s.pins)):
        return s
    ticket = (s.generation, loan, s.serial + 1)
    return replace(s, serial=s.serial + 1, pins=s.pins | {ticket})


def complete(s, ticket):
    if ticket not in s.pins:
        return s
    return replace(s, pins=s.pins - {ticket}, done=s.done | {ticket})


def successors(s):
    if s.phase == FREE and s.generation < GEN_MAX:
        yield "open", replace(s, phase=OPEN, generation=s.generation + 1,
                              serial=0)
    if s.phase == OPEN:
        for loan in LOANS:
            t = start(s, loan)
            if t != s:
                yield "start", t
        yield "cancel", replace(s, phase=DRAIN)
    for ticket in s.pins:
        yield "complete", complete(s, ticket)
    if s.phase == DRAIN and not s.pins:
        yield "reclaim", replace(s, phase=FREE)


class CompletionIdentity(unittest.TestCase):
    def test_exhaustive(self):
        initial = State()
        seen, queue = {initial}, deque([initial])
        edges = denied = 0
        while queue:
            s = queue.popleft()
            self.assertFalse(s.pins & s.done)
            self.assertEqual(len({t[1] for t in s.pins}), len(s.pins))
            self.assertTrue(all(t[0] == s.generation and
                                1 <= t[2] <= s.serial for t in s.pins))
            if s.phase == FREE:
                self.assertFalse(s.pins)
            for g in range(GEN_MAX + 1):
                for loan in LOANS:
                    for n in range(READ_MAX + 1):
                        ticket = (g, loan, n)
                        t = complete(s, ticket)
                        if ticket not in s.pins:
                            self.assertEqual(t, s)
                            denied += 1
                        else:
                            self.assertEqual(t.pins, s.pins - {ticket})
                            self.assertEqual(complete(t, ticket), t)
            for action, t in successors(s):
                edges += 1
                self.assertTrue(s.done <= t.done)
                if action == "start":
                    self.assertFalse((t.pins - s.pins) & s.done)
                if action == "cancel":
                    self.assertEqual(t.pins, s.pins)
                    self.assertTrue(all(start(t, loan) == t for loan in LOANS))
                if action == "reclaim":
                    self.assertFalse(s.pins)
                if t not in seen:
                    seen.add(t)
                    queue.append(t)
        self.assertGreater(len(seen), 100)
        print(f"COMPLETION_MODEL states={len(seen)} edges={edges} denied={denied}")

    def test_delayed_duplicate_same_loan(self):
        s = State(OPEN, 1)
        first = start(s, 0)
        old = next(iter(first.pins))
        second = start(complete(first, old), 0)
        new = next(iter(second.pins))
        self.assertNotEqual(old, new)
        draining = replace(second, phase=DRAIN)
        self.assertEqual(complete(draining, old), draining)
        self.assertFalse(any(a == "reclaim" for a, _ in successors(draining)))
        completed = complete(draining, new)
        self.assertTrue(any(a == "reclaim" for a, _ in successors(completed)))
        # Negative control: loan-only completion would remove the newer pin.
        wrong = replace(draining, pins=frozenset(t for t in draining.pins
                                                 if t[1] != old[1]))
        self.assertTrue(any(a == "reclaim" for a, _ in successors(wrong)))

if __name__ == "__main__":
    unittest.main()
