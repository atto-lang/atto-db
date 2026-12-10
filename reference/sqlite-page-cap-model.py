"""Finite abstract committed-page budget model; not a SQLite refinement proof."""
from collections import deque
from dataclasses import dataclass
@dataclass(frozen=True)
class State:
    cap: int
    pages: int
    transaction: int | None = None

def step(s, e, mutant=None):
    kind,n=e
    if kind=='limit':
        if s.transaction is not None and mutant!='limit_in_transaction': return s
        if n<s.pages and mutant!='shrink_below_use': return s
        return State(n,s.pages,s.transaction)
    if kind=='begin': return State(s.cap,s.pages,s.pages) if s.transaction is None else s
    if kind=='grow' and s.transaction is not None:
        q=s.transaction+n
        if q>s.cap: return State(s.cap,q if mutant=='credit_failed_write' else s.pages,None)
        return State(s.cap,s.pages,q)
    if kind=='commit' and s.transaction is not None:return State(s.cap,s.transaction,None)
    if kind=='abort' and s.transaction is not None:return State(s.cap,s.pages,None)
    if kind=='backup' and s.transaction is None:
        if n>s.cap and mutant!='oversize_backup':return s
        return State(s.cap,n,None)
    return s

def check(mutant=None):
    init=State(4,2);seen={init};q=deque([init]);edges=checks=0
    events=[('begin',0),('commit',0),('abort',0)]+[(k,n) for k in ('limit','grow','backup') for n in range(1,9)]
    while q:
        s=q.popleft()
        for e in events:
            t=step(s,e,mutant);edges+=1
            assert 1<=t.pages<=t.cap;checks+=1
            assert t.transaction is None or t.pages<=t.transaction<=t.cap;checks+=1
            if e[0]=='limit' and (s.transaction is not None or e[1]<s.pages):assert t==s;checks+=1
            if e[0]=='grow' and s.transaction is not None and s.transaction+e[1]>s.cap:assert t.pages==s.pages and t.transaction is None;checks+=1
            if e[0]=='backup' and e[1]>s.cap:assert t==s;checks+=1
            if t not in seen:seen.add(t);q.append(t)
    return len(seen),edges,checks
if __name__=='__main__':
    print('model states, edges, assertions:',check())
    for m in ('limit_in_transaction','shrink_below_use','credit_failed_write','oversize_backup'):
        try:check(m)
        except AssertionError:print('mutant rejected:',m)
        else:raise AssertionError('mutant survived: '+m)
