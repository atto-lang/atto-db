"""Independent bounded row-set oracle against actual C/SQLite, no guest claim."""
import ctypes as C
import itertools
import sys

OK, REPLAY, COLLISION, MISSING, GAP, INVALID, PRESSURE = 0, 1, 3, 4, 5, 7, 9
class Row(C.Structure):
    _fields_ = [('key', C.c_char_p), ('version', C.c_int64), ('payload', C.c_void_p), ('length', C.c_size_t)]
class Result(C.Structure):
    _fields_ = [('status', C.c_int), ('version', C.c_int64), ('sequence', C.c_int64)]

def oracle(state, action, mutant=''):
    cursor, rows, receipts = state
    if action == 'pull':
        if cursor == 3: return state, GAP
        n = cursor + 1
        return (n, tuple(sorted(dict(rows, a=(n,b'x')).items())), receipts + (n,)), OK
    if action == 'replay':
        if cursor==0:return (1,A,(1,)),OK
        return state, REPLAY if 1 in receipts else GAP
    hwm, entries, rowcap, bytecap = action
    if (len(entries)>rowcap or sum(len(k)+len(b) for k,(_,b) in entries)>bytecap) and mutant!='ignore-budget': return state,PRESSURE
    if hwm < cursor and mutant!='cursor-rollback': return state,GAP
    if len(dict(entries))!=len(entries) and mutant!='duplicate-key': return state,INVALID
    incoming=tuple(sorted(entries))
    if hwm==cursor:
        if incoming!=rows and mutant!='same-cursor-overwrite': return state,COLLISION
        if incoming==rows and mutant!='erase-replay': return state,REPLAY
    return (hwm,incoming,() if mutant!='retain-stale-inbox' else receipts),OK

A=(('a',(1,b'x')),); B=(('b',(1,b'')),); AB=A+B
ACTIONS=('pull','replay',(1,A,2,4),(1,B,2,4),(2,AB,2,4),(2,tuple(reversed(AB)),2,4),(3,(),0,0),(3,A+A,2,4),(3,AB,1,4),(3,AB,2,2))

def model(mutant=''):
    initial=(0,(),());seen={initial};todo=[initial];edges=0
    for s in todo:
        for a in ACTIONS:
            n,rc=oracle(s,a,mutant);edges+=1
            assert n[0]>=s[0], 'cursor regressed'
            if isinstance(a,tuple):
                _,entries,rowcap,bytecap=a
                if len(entries)>rowcap or sum(len(k)+len(b) for k,(_,b) in entries)>bytecap: assert n==s and rc==PRESSURE,'budget ignored'
                elif a[0]>=s[0] and len(dict(entries))!=len(entries): assert n==s and rc==INVALID,'duplicate key admitted'
            if isinstance(a,tuple) and a[0]==s[0]: assert n==s,'equal cursor changed state or receipt'
            if rc!=OK: assert n==s,'rejection changed state'
            if isinstance(a,tuple) and rc==OK: assert not n[2],'obsolete inbox retained'
            if n not in seen:seen.add(n);todo.append(n)
    return len(seen),edges

def run(libpath):
    lib=C.CDLL(libpath); ptr=C.c_void_p; i64=C.c_int64; sz=C.c_size_t; st=C.c_char_p
    def bind(name,args,ret=C.c_int):
        f=getattr(lib,name);f.argtypes=args;f.restype=ret;return f
    op=bind('atto_sqlite_open_memory',[C.POINTER(ptr)])
    close=bind('atto_sqlite_close',[ptr],None)
    snap=bind('atto_sqlite_install_snapshot_bounded',[ptr,i64,C.POINTER(Row),sz,sz,sz])
    get=bind('atto_sqlite_get_remote',[ptr,st,C.POINTER(i64),C.POINTER(ptr),C.POINTER(sz)])
    cursor=bind('atto_sqlite_get_remote_cursor',[ptr,C.POINTER(i64)])
    free=bind('atto_sqlite_free',[ptr],None)
    pull=bind('atto_sqlite_apply_remote',[ptr,i64,st,ptr,st,i64,ptr,sz],Result)
    digest=(C.c_ubyte*32)(1); payload=C.create_string_buffer(b'x'); checks=0;traces=0;transitions=0
    for history in itertools.product(ACTIONS,repeat=4):
        db=ptr();assert op(C.byref(db))==OK; state=(0,(),())
        try:
            for action in history:
                expected,rc=oracle(state,action)
                if action in ('pull','replay'):
                    n=state[0]+1 if action=='pull' else 1
                    # At the model ceiling send a real gap request rather than advance outside the finite domain.
                    actual=pull(db,5 if n==4 else n,str(n).encode(),digest,b'a',n,payload,1).status
                else:
                    hwm,entries,rowcap,bytecap=action
                    buffers=[C.create_string_buffer(b) for _,(_,b) in entries]
                    rows=(Row*len(entries))(*(Row(k.encode(),v,C.cast(buf,ptr),len(b)) for (k,(v,b)),buf in zip(entries,buffers)))
                    actual=snap(db,hwm,rows,len(entries),rowcap,bytecap)
                # Compare the status and visible row set after every operation.
                assert actual==rc,(history,action,state,actual,rc);checks+=1
                c=i64();assert cursor(db,C.byref(c))==OK and c.value==expected[0];checks+=1
                for k in ('a','b'):
                    v=i64();b=ptr();n=sz();status=get(db,k.encode(),C.byref(v),C.byref(b),C.byref(n));want=dict(expected[1]).get(k)
                    if want is None:assert status==MISSING
                    else:
                        assert status==OK and (v.value,C.string_at(b,n.value))==want
                        free(b)
                    checks+=1
                state=expected;transitions+=1
            traces+=1
        finally:close(db)
    print(f'PASS actual snapshot refinement: {traces} traces, {transitions} actions, {checks} assertions')

if __name__=='__main__':
    print('PASS abstract snapshot model: %d states, %d edges'%model())
    for mutant in ('same-cursor-overwrite','erase-replay','retain-stale-inbox','ignore-budget','cursor-rollback','duplicate-key'):
        try:model(mutant)
        except AssertionError as e:print('REJECT',mutant,str(e))
        else:raise AssertionError('surviving mutant '+mutant)
    run(sys.argv[1])
