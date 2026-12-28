"""Finite ABI refinement test against the real native adapter; not guest evidence."""
import ctypes as C
import sys
from collections import deque

lib = C.CDLL(sys.argv[1])
class Result(C.Structure):
    _fields_ = [('status', C.c_int), ('version', C.c_int64), ('change_sequence', C.c_int64)]
class Event(C.Structure):
    _fields_ = [('operation_id', C.c_char_p), ('digest', C.c_ubyte * 32),
                ('key', C.c_char_p), ('version', C.c_int64), ('payload', C.c_void_p), ('length', C.c_size_t)]
def bind(name, result, args):
    f = getattr(lib, 'atto_sqlite_' + name)
    f.restype, f.argtypes = result, args
    return f
P, I, Z, S = C.c_void_p, C.c_int64, C.c_size_t, C.c_char_p
open_mem = bind('open_memory', C.c_int, [C.POINTER(P)])
close = bind('close', None, [P])
put = bind('put_limited', Result, [P,S,P,S,I,P,Z,I,I])
get = bind('get', C.c_int, [P,S,C.POINTER(I),C.POINTER(P),C.POINTER(Z)])
ack = bind('ack_outbox', C.c_int, [P,S,P])
next_event = bind('next_outbox', C.c_int, [P,C.POINTER(Event)])
free_event = bind('free_outbox_event', None, [C.POINTER(Event)])
free = bind('free', None, [P])
OK, REPLAY, COLLISION, MISSING, FULL = 0,1,3,4,9
# Same digest intentionally reused across changed payloads; exact comparison required.
digest = (C.c_ubyte * 32)(7)
keys = (b'a', b'b', b'c')
actions = [('put',i,p) for i,p in ((0,b''),(0,b'X'),(1,b'Y'),(2,b'ZZ'))] + [('ack',i,b'') for i in range(3)]
# state records retain bytes/sequence after ACK; pending order is explicit.
initial = ((None,None,None), ())
def step(state, action, cap_count, cap_bytes):
    records,pending = state
    kind,i,p = action
    old = records[i]
    if kind == 'ack':
        if old is None: return state,MISSING
        if i not in pending: return state,REPLAY
        return (records,tuple(x for x in pending if x!=i)),OK
    if old is not None: return state, REPLAY if old[0]==p else COLLISION
    if len(pending)>=cap_count or sum(len(records[x][0]) for x in pending)+len(p)>cap_bytes: return state,FULL
    rr=list(records);rr[i]=(p,1+sum(x is not None for x in records))
    return (tuple(rr),pending+(i,)),OK

def invoke(db, action, state, cap_count, cap_bytes):
    kind,i,p=action
    if kind=='ack': return ack(db,keys[i],digest)
    buf=C.create_string_buffer(p) if p else None
    r=put(db,keys[i],digest,keys[i],0,buf,len(p),cap_count,cap_bytes)
    if r.status in (OK,REPLAY):
        seq=state[0][i][1] if state[0][i] is not None else 1+sum(x is not None for x in state[0])
        assert (r.version,r.change_sequence)==(1,seq)
    return r.status

def check(db, state):
    records,pending=state
    for i,record in enumerate(records):
        v,b,n=I(),P(),Z();status=get(db,keys[i],C.byref(v),C.byref(b),C.byref(n))
        if record is None: assert status==MISSING
        else:
            assert status==OK and v.value==1 and C.string_at(b,n.value)==record[0]
            free(b)
    e=Event();status=next_event(db,C.byref(e))
    if pending:
        assert status==OK and e.operation_id==keys[pending[0]] and e.key==keys[pending[0]]
        assert C.string_at(e.payload,e.length)==records[pending[0]][0]
        assert bytes(e.digest)==bytes(digest) and e.version==1
        free_event(C.byref(e))
    else: assert status==MISSING

def explore(cap_count,cap_bytes):
    paths={initial:()};q=deque([initial]);edges=0
    while q:
        state=q.popleft()
        for action in actions:
            db=P();assert open_mem(C.byref(db))==OK and db.value
            try:
                replay=initial
                for prior in paths[state]:
                    expected,code=step(replay,prior,cap_count,cap_bytes)
                    assert invoke(db,prior,replay,cap_count,cap_bytes)==code
                    replay=expected
                assert replay==state
                check(db,state)
                expected,code=step(state,action,cap_count,cap_bytes)
                assert invoke(db,action,state,cap_count,cap_bytes)==code,(state,action,code)
                check(db,expected)
            finally: close(db)
            edges+=1
            if expected not in paths:
                paths[expected]=paths[state]+(action,);q.append(expected)
    return len(paths),edges

for count,byte_budget in ((1,8),(3,1),(2,3)):
    states,edges=explore(count,byte_budget)
    print(f'PASS count={count} bytes={byte_budget}: states={states}, edges={edges}')
