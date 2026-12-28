"""Exhaustive bounded abstract projection/cursor model, including mutation controls."""
from collections import deque
import unittest

# State: (generation, committed snapshots, retention floor, subscriber generation,
# subscriber sequence, subscriber projection). Two rows, each represented by a bit.
INITIAL = (1, (0,), 0, 1, 0, 0)
ACTIONS = ('commit0', 'commit1', 'commit2', 'commit3', 'rollback', 'consume',
           'interrupt', 'prune', 'rotate', 'resnapshot')


def step(state, action, mutant=''):
    g, history, floor, sg, seq, projection = state
    head = len(history)-1
    if action.startswith('commit') and head < 3:
        return g, history + (int(action[-1]),), floor, sg, seq, projection
    if action == 'prune':
        return g, history, head, sg, seq, projection
    if action == 'rotate' and g < 2:
        return g+1, history, floor, sg, seq, projection
    if action == 'resnapshot':
        return g, history, floor, g, head, history[-1]
    if action in ('consume', 'interrupt') and seq < head:
        if sg != g and mutant != 'ignore_generation':
            return state
        if seq < floor and mutant != 'ignore_retention':
            return state
        if action == 'interrupt':
            if mutant == 'split_commit':
                return g, history, floor, sg, seq, history[seq+1]
            return state
        return g, history, floor, sg, seq+1, history[seq+1]
    return state


def explore(mutant=''):
    seen = {INITIAL}
    pending = deque([INITIAL])
    edges = 0
    while pending:
        state = pending.popleft()
        g, history, floor, sg, seq, projection = state
        for action in ACTIONS:
            target = step(state, action, mutant)
            ng, nh, nf, nsg, ns, np = target
            if not (ng >= g and nf >= floor and ns >= seq):
                raise AssertionError('regressed coordinate')
            if np != nh[ns]:
                raise AssertionError('projection/cursor split')
            if action in ('rollback', 'interrupt') and target != state:
                raise AssertionError('abort changed state')
            if action == 'consume' and (sg != g or seq < floor) and target != state:
                raise AssertionError('stale subscriber advanced')
            if action == 'consume' and ns > seq and ns != seq+1:
                raise AssertionError('skipped transaction')
            if action == 'resnapshot' and (nsg, ns, np) != (ng, len(nh)-1, nh[-1]):
                raise AssertionError('inconsistent cut')
            edges += 1
            if target not in seen:
                seen.add(target)
                pending.append(target)
    return len(seen), edges


class Model(unittest.TestCase):
    def test_model(self):
        states, edges = explore()
        self.assertGreater(states, 100)
        self.assertEqual(edges, states * len(ACTIONS))
        print(f'PASS abstract model: {states} reachable states, {edges} transitions')

    def test_mutants(self):
        for mutant, diagnostic in (('split_commit', 'projection/cursor split'),
                                   ('ignore_generation', 'stale subscriber advanced'),
                                   ('ignore_retention', 'stale subscriber advanced')):
            with self.subTest(mutant=mutant):
                with self.assertRaisesRegex(AssertionError, diagnostic):
                    explore(mutant)
        print('PASS three weakened-transition mutants rejected')


if __name__ == '__main__':
    unittest.main()
