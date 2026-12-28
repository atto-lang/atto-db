"""Finite transaction interleavings, not a proof of SQLite or global election."""
from collections import deque
from dataclasses import dataclass, replace

@dataclass(frozen=True)
class State:
    epoch: int = 1
    owner_lock: int = 0  # zero or epoch of ACK transaction
    pending: bool = True
    receipts: int = 0
    acked: bool = False
    prechecked: int = 0


def edges(s, mutant):
    if not s.owner_lock:
        if s.epoch < 3:
            yield 'claim', replace(s, epoch=s.epoch + 1)
        if mutant == 'rollback-epoch' and s.epoch > 1:
            yield 'claim', replace(s, epoch=s.epoch - 1)
        for actor in range(1, 4):
            if mutant == 'split-check' and actor == s.epoch:
                yield 'precheck', replace(s, prechecked=actor)
            if actor == s.epoch or (mutant == 'split-check' and actor == s.prechecked) or mutant == 'ignore-fence':
                yield 'begin', replace(s, owner_lock=actor)
    else:
        yield 'abort', replace(s, owner_lock=0)
        if s.pending:
            yield 'commit', replace(s, owner_lock=0, pending=False, receipts=s.receipts + 1, acked=mutant != 'split-settlement')
        else:
            yield 'replay', replace(s, owner_lock=0, receipts=s.receipts + (mutant == 'duplicate-receipt'))


def explore(mutant='none'):
    init = State()
    seen = {init}; queue = deque([init]); count = 0
    while queue:
        old = queue.popleft()
        for action, new in edges(old, mutant):
            count += 1
            assert new.epoch >= old.epoch, 'epoch regressed'
            assert new.receipts == int(new.acked) == int(not new.pending), 'settlement split or duplicated'
            if action == 'commit':
                assert old.owner_lock == old.epoch, 'stale owner committed'
            if action == 'replay':
                assert new.receipts == old.receipts, 'replay mutated receipt'
            if action == 'abort':
                assert (old.pending, old.receipts, old.acked) == (new.pending, new.receipts, new.acked), 'abort published state'
            if new not in seen:
                seen.add(new); queue.append(new)
    return len(seen), count

if __name__ == '__main__':
    print('PASS finite fence model: %d states, %d transitions' % explore())
    for m in ('split-check', 'ignore-fence', 'rollback-epoch', 'split-settlement', 'duplicate-receipt'):
        try:
            explore(m)
        except AssertionError as e:
            print(f'REJECT {m}: {e}')
        else:
            raise AssertionError(f'mutation survived: {m}')
