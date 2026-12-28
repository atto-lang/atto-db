"""Exhaustive bounded receiver safety model; not a database refinement proof."""
from collections import deque
from dataclasses import dataclass, replace

@dataclass(frozen=True)
class State:
    epoch: int = 1
    effect: int = 0  # one immutable operation, payload 1
    receipt: int = 0
    applied: int = 0
    signed: int = 0  # signed receipt count; may repeat with fresh ticket


def edges(s, mutant):
    if s.epoch < 2: yield 'claim2',replace(s,epoch=2)
    if mutant=='epoch-rollback' and s.epoch==2: yield 'claim1',replace(s,epoch=1)
    for epoch in (1,2):
        for payload in (1,2):
            if epoch!=s.epoch and mutant!='stale-admission': continue
            if s.effect:
                if payload!=s.effect and mutant!='collision-replay': continue
                if s.signed<2: yield f'replay:{epoch}:{payload}',replace(s,signed=s.signed+1)
            else:
                # Commit all effects atomically before signing, or abort with no effect.
                if payload!=1: continue
                yield f'apply:{epoch}:{payload}',replace(s,effect=payload,receipt=1,applied=s.applied+1,signed=s.signed+1)
                yield f'abort:{epoch}:{payload}',s
                if mutant=='split-commit': yield f'partial:{epoch}:{payload}',replace(s,effect=payload,applied=s.applied+1)
                if mutant=='sign-before-commit': yield f'early:{epoch}:{payload}',replace(s,signed=s.signed+1)


def violation(s,label,t):
    if t.epoch<s.epoch: return 'epoch rollback'
    if ':' in label:
        _,epoch,payload=label.split(':')
        if int(epoch)!=s.epoch: return 'stale incarnation'
        if label.startswith('replay') and int(payload)!=s.effect: return 'identity collision'
    if bool(t.effect)!=bool(t.receipt) or t.applied!=int(bool(t.effect)): return 'atomicity'
    if t.signed and not t.receipt: return 'receipt before commit'
    return None


def check(mutant=''):
    initial=State();queue=deque([initial]);seen={initial};n=0
    while queue:
        s=queue.popleft()
        for label,t in edges(s,mutant):
            n+=1
            error=violation(s,label,t)
            if error: return len(seen),n,error
            if t not in seen: seen.add(t);queue.append(t)
    return len(seen),n,None

states,transitions,error=check();assert error is None
mutants=('epoch-rollback','stale-admission','collision-replay','split-commit','sign-before-commit')
for m in mutants:
    _,_,err=check(m);assert err, m
    print('REJECTED',m,err)
print(f'PASS bounded receiver model: {states} states, {transitions} transitions, {len(mutants)}/{len(mutants)} mutants rejected')
