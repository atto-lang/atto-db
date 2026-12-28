"""Finite key authority transition system; independent safety edge checks."""
from collections import deque
from dataclasses import dataclass

@dataclass(frozen=True)
class State:
    history: tuple = (0,)
    applied: bool = False
    effects: int = 0

# Three distinct keys and at most three generations. A handle is a generation,
# not just key material; old handles persist across a rotation.
actions = [('apply', g, -1) for g in range(1,4)] + [('rotate',g,k) for g in range(1,4) for k in range(3)]

def step(s, action, mutant=''):
    kind,g,k=action;current=len(s.history)
    if g>current: return s,'invalid'
    if g!=current and mutant!='ignore-generation': return s,'key_fenced'
    if kind=='apply':
        if s.applied:
            if mutant=='duplicate-effect': return State(s.history,True,s.effects+1),'replayed'
            return s,'replayed'
        return State(s.history,True,1),'ok'
    if current==3: return s,'exhausted'
    if k in s.history and mutant!='reuse-key': return s,'key_reuse'
    if mutant=='replace-history': return State((k,),s.applied,s.effects),'ok'
    if mutant=='erase-operations': return State(s.history+(k,),False,0),'ok'
    return State(s.history+(k,),s.applied,s.effects),'ok'

def valid(s, action, n, result):
    kind,g,k=action;current=len(s.history)
    if len(n.history)<current or n.history[:current]!=s.history: return False
    if len(set(n.history))!=len(n.history) or len(n.history)>3: return False
    if n.effects not in (0,1) or n.applied!=(n.effects==1) or n.effects<s.effects: return False
    if g!=current: return n==s and result in ('invalid','key_fenced')
    if result not in ('ok','replayed'): return n==s
    if kind=='rotate': return result=='ok' and n.history==s.history+(k,) and n.effects==s.effects
    return n.history==s.history and n.effects==1 and result==('replayed' if s.applied else 'ok')

def explore(mutant=''):
    initial=State();seen={initial};queue=deque([initial]);edges=0
    while queue:
        s=queue.popleft()
        for action in actions:
            n,r=step(s,action,mutant);edges+=1
            if not valid(s,action,n,r): return False,len(seen),edges,(s,action,n,r)
            if n not in seen: seen.add(n);queue.append(n)
    return True,len(seen),edges,None

ok,states,edges,_=explore();assert ok
print(f'PASS key rotation finite model: {states} states, {edges} edges')
for mutant in ('ignore-generation','reuse-key','replace-history','erase-operations','duplicate-effect'):
    ok,_,_,witness=explore(mutant);assert not ok,mutant
    print('REJECT',mutant,witness)
