"""Actual Python/SQLite receiver + native C/SQLite client integration."""
import ctypes as C
import importlib.util
import pathlib
import sqlite3
import sys
import tempfile
import threading
import concurrent.futures
import random

spec=importlib.util.spec_from_file_location('authority', pathlib.Path(__file__).with_name('sqlite-receipt-authority.py'))
a=importlib.util.module_from_spec(spec);sys.modules[spec.name]=a;spec.loader.exec_module(a)
class Owner(C.Structure):
    _fields_=[(k,C.c_uint64) for k in ('tenant','actor','epoch','issuer')]
class Ticket(C.Structure):
    _fields_=[('gate',C.c_uint64),('serial',C.c_uint64)]
class Event(C.Structure):
    _fields_=[('operation',C.c_char_p),('digest',C.c_uint8*32),('record',C.c_char_p),('version',C.c_int64),('payload',C.c_void_p),('length',C.c_size_t)]
class Result(C.Structure):
    _fields_=[('status',C.c_int),('version',C.c_int64),('sequence',C.c_int64)]
U8=C.c_uint8*32
P=C.c_void_p
lib=C.CDLL(sys.argv[1])
def bind(n,args):
    f=getattr(lib,n);f.argtypes=args;f.restype=C.c_int;return f
open_gate=bind('atto_gate_open',[Owner,C.c_uint64,C.c_char_p,C.POINTER(P)])
put=bind('atto_gate_put',[P,Owner,C.c_char_p,C.POINTER(C.c_uint8),C.c_char_p,C.c_int64,P,C.c_size_t,C.c_int64,C.c_int64,C.POINTER(Result)])
begin=bind('atto_gate_begin',[P,Owner,C.c_size_t,C.POINTER(Ticket),C.POINTER(Event)])
finish=bind('atto_gate_finish_authenticated',[P,Owner,Ticket,C.c_char_p,C.POINTER(C.c_uint8),C.POINTER(Event),C.c_int64,C.POINTER(C.c_uint8),C.POINTER(C.c_int)])
retire=bind('atto_gate_retire',[P,Owner]);destroy=bind('atto_gate_destroy',[C.POINTER(P),Owner])
free=lib.atto_sqlite_free_outbox_event;free.argtypes=[C.POINTER(Event)];free.restype=None
key=bytes(range(32));stream=b'actor-stream';digest=bytes([4])*32
owner=a.Owner(1,2,1,4,5);new=a.Owner(1,2,2,6,7)
def native(o): return Owner(*o.values()[:4])
def event(e): return a.Event(e.operation,e.record,e.version,bytes(e.digest),C.string_at(e.payload,e.length))
def settle(g,o,t,e,r):
    out=C.c_int(-1)
    assert finish(g,native(o),t,stream,U8.from_buffer_copy(key),C.byref(e),r.sequence,U8.from_buffer_copy(r.tag),C.byref(out))==0 and out.value==0

def close(g,o):
    assert retire(g,native(o))==0;assert destroy(C.byref(g),native(o))==0

with tempfile.TemporaryDirectory() as tmp:
    remote=tmp+'/remote.db';local=(tmp+'/local.db').encode();s=a.Authority(remote,stream,key,max_operations=2,max_bytes=1000)
    assert s.claim(owner)=='ok' and s.claim(owner)=='replayed'
    assert s.claim(a.Owner(2,2,9,4,5))=='fenced'
    assert s.claim(a.Owner(1,2,1,9,5))=='fenced'
    g=P();assert open_gate(native(owner),owner.gate,local,C.byref(g))==0
    result=Result();payload=C.create_string_buffer(b'abc')
    assert put(g,native(owner),b'op',U8.from_buffer_copy(digest),b'k',0,payload,3,2,10,C.byref(result))==0 and result.status==0
    t=Ticket();e=Event();assert begin(g,native(owner),10,C.byref(t),C.byref(e))==0
    original=event(e);r=s.apply(owner,t.serial,original);assert r.status=='ok' and r.sequence==1
    # Simulate lost response and real native cancellation/retirement.
    rc=C.c_int();assert finish(g,native(owner),t,stream,U8.from_buffer_copy(key),C.byref(e),0,None,C.byref(rc))==8
    free(C.byref(e));close(g,owner)
    s=a.Authority(remote,stream,key,max_operations=2,max_bytes=1000)
    assert s.claim(new)=='ok' and s.apply(owner,1,original).status=='fenced'
    assert open_gate(native(new),new.gate,local,C.byref(g))==0
    assert begin(g,native(new),10,C.byref(t),C.byref(e))==0
    r2=s.apply(new,t.serial,event(e));assert r2.status=='replayed' and r2.sequence==r.sequence and r2.tag!=r.tag
    settle(g,new,t,e,r2);free(C.byref(e));assert begin(g,native(new),10,C.byref(t),C.byref(e))==9
    close(g,new)
    assert s.apply(new,2,a.Event(b'op',b'k',1,digest,b'changed')).status=='collision'
    assert s.apply(new,2,a.Event(b'gap',b'k',3,digest,b'x')).status=='conflict'
    assert s.apply(new,2,a.Event(b'next',b'k',2,digest,b'x')).status=='ok'
    assert s.apply(new,3,a.Event(b'full',b'k',3,digest,b'x')).status=='backpressure'
    assert s.apply(new,4,original).status=='replayed'
    with sqlite3.connect(remote) as db:
        assert db.execute('select count(*) from operations').fetchone()==(2,)
        assert db.execute('select v,b from records').fetchone()==(2,b'x')
    try: a.Authority(remote,b'other',key,2,1000)
    except ValueError: pass
    else: raise AssertionError('stream mismatch')
print('PASS native client / durable receiver: lost response, restart, takeover, original sequence, authenticated ACK, collision/conflict, retention cap')

# Actual concurrent SQLite transactions: claim and apply may serialize either way;
# after the claim returns, old incarnation cannot create a new effect or receipt.
orders={'ok':0,'fenced':0}
with tempfile.TemporaryDirectory() as tmp:
    for i in range(64):
        s=a.Authority(f'{tmp}/{i}.db',stream,key);assert s.claim(owner)=='ok'
        barrier=threading.Barrier(2)
        def send(): barrier.wait();return s.apply(owner,1,a.Event(b'op',b'k',1,digest,b'x'))
        def claim(): barrier.wait();return s.claim(new)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
            f=ex.submit(send);h=ex.submit(claim);r=f.result();assert h.result()=='ok'
        assert r.status in orders;orders[r.status]+=1
        assert s.apply(owner,2,a.Event(b'late',b'k',1,digest,b'y')).status=='fenced'
        with sqlite3.connect(s.path) as db:
            assert db.execute('select count(*) from operations').fetchone()==(int(r.status=='ok'),)
        retry=s.apply(new,1,a.Event(b'op',b'k',1,digest,b'x'));assert retry.status==('replayed' if r.status=='ok' else 'ok') and retry.sequence==1
print('PASS 64 concurrent claim/apply histories:',orders)

# Independent bounded oracle, actual receiver transactions, seeded deterministic histories.
rng=random.Random(0xA770);checks=0
with tempfile.TemporaryDirectory() as tmp:
    for i in range(128):
        s=a.Authority(f'{tmp}/{i}.db',stream,key,max_operations=3,max_bytes=1000)
        current=None;ops={};records={}
        for j in range(24):
            o=a.Owner(1,2,rng.randrange(1,5),4,5)
            if rng.randrange(4)==0:
                expected='ok' if current is None or o.epoch>current.epoch else 'replayed' if o==current else 'fenced'
                assert s.claim(o)==expected;checks+=1
                if expected=='ok':current=o
            else:
                e=a.Event(f'op{rng.randrange(5)}'.encode(),f'k{rng.randrange(2)}'.encode(),rng.randrange(1,4),digest,bytes([rng.randrange(2)]))
                old=ops.get(e.operation)
                expected=('fenced' if o!=current else 'replayed' if old and old[0]==e else 'collision' if old else 'conflict' if records.get(e.record,0)!=e.version-1 else 'backpressure' if len(ops)>=3 else 'ok')
                r=s.apply(o,j+1,e);assert r.status==expected;checks+=1
                if expected=='ok':ops[e.operation]=(e,len(ops)+1);records[e.record]=e.version
                if expected in ('ok','replayed'):
                    assert r.sequence==ops[e.operation][1] and len(r.tag)==32;checks+=2
                else: assert r.sequence==0 and not r.tag;checks+=2
            with sqlite3.connect(s.path) as db:
                assert db.execute('select count(*) from operations').fetchone()==(len(ops),);checks+=1
                assert dict(db.execute('select k,v from records'))==records;checks+=1
print(f'PASS receiver refinement: 128 histories, 3072 transitions, {checks} assertions')

# Fault injection between operation insertion and record publication: no tag,
# no partial effect, retry succeeds. Real post-commit process death loses reply.
import signal
import subprocess
with tempfile.TemporaryDirectory() as tmp:
    path=tmp+'/crash.db';s=a.Authority(path,stream,key);assert s.claim(owner)=='ok'
    e=a.Event(b'crash',b'key',1,digest,b'x')
    with sqlite3.connect(path) as db:
        db.execute("CREATE TRIGGER fail_record BEFORE INSERT ON records BEGIN SELECT RAISE(ABORT,'fault'); END")
    try: s.apply(owner,1,e)
    except sqlite3.IntegrityError: pass
    else: raise AssertionError('partial commit unexpectedly returned receipt')
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT count(*) FROM operations').fetchone()==(0,)
        assert db.execute('SELECT count(*) FROM records').fetchone()==(0,)
        db.execute('DROP TRIGGER fail_record')
    child = """
import importlib.util, sys, os, signal
spec=importlib.util.spec_from_file_location('authority',sys.argv[1]); a=importlib.util.module_from_spec(spec);sys.modules[spec.name]=a;spec.loader.exec_module(a)
s=a.Authority(sys.argv[2],b'actor-stream',bytes(range(32)))
r=s.apply(a.Owner(1,2,1,4,5),1,a.Event(b'crash',b'key',1,bytes([4])*32,b'x'))
if r.status!='ok': sys.exit(11)
os.kill(os.getpid(),signal.SIGKILL)
"""
    completed=subprocess.run([sys.executable,'-c',child,str(pathlib.Path(__file__).with_name('sqlite-receipt-authority.py')),path],check=False)
    assert completed.returncode==-signal.SIGKILL
    s=a.Authority(path,stream,key);assert s.claim(new)=='ok'
    r=s.apply(new,2,e);assert r.status=='replayed' and r.sequence==1 and len(r.tag)==32
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT count(*) FROM operations').fetchone()==(1,)
        assert db.execute('SELECT v,b FROM records').fetchone()==(1,b'x')
print('PASS receiver fault injection and post-commit SIGKILL recovery')

# Exact byte cap, replay at cap, no tag on signing failure after commit.
with tempfile.TemporaryDirectory() as tmp:
    s=a.Authority(tmp+'/budget.db',stream,key,max_operations=5,max_bytes=35)
    assert s.claim(owner)=='ok'
    e=a.Event(b'a',b'k',1,digest,b'x') # exactly 35 retained identity bytes
    signer=a.sign
    def unavailable(*args): raise RuntimeError('signer unavailable')
    a.sign=unavailable
    try:
        try: s.apply(owner,1,e)
        except RuntimeError: pass
        else: raise AssertionError('signer failure should not return receipt')
    finally: a.sign=signer
    r=s.apply(owner,2,e);assert r.status=='replayed' and r.sequence==1
    assert s.apply(owner,3,a.Event(b'b',b'k',2,digest,b'')).status=='backpressure'
    with sqlite3.connect(s.path) as db: assert db.execute('SELECT count(*) FROM operations').fetchone()==(1,)
print('PASS exact retained byte cap and signer-unavailable post-commit recovery')

# Native client with the newly provisioned key: a correctly signed old-key
# receipt must not settle, even for the exact active ticket and operation.
with tempfile.TemporaryDirectory() as tmp:
    next_key=bytes(reversed(range(32)));path=tmp+'/remote.db'
    s=a.Authority(path,stream,key);assert s.claim(owner)=='ok'
    g=P();assert open_gate(native(owner),owner.gate,(tmp+'/local.db').encode(),C.byref(g))==0
    result=Result();payload=C.create_string_buffer(b'abc')
    assert put(g,native(owner),b'op',U8.from_buffer_copy(digest),b'k',0,payload,3,2,10,C.byref(result))==0 and result.status==0
    t=Ticket();e=Event();assert begin(g,native(owner),10,C.byref(t),C.byref(e))==0
    r=s.apply(owner,t.serial,event(e));assert r.status=='ok'
    assert s.rotate_key(next_key,2)=='ok'
    s2=a.Authority(path,stream,next_key,key_generation=2)
    out=C.c_int(-1)
    assert finish(g,native(owner),t,stream,U8.from_buffer_copy(next_key),C.byref(e),r.sequence,U8.from_buffer_copy(r.tag),C.byref(out))==8
    free(C.byref(e));assert begin(g,native(owner),10,C.byref(t),C.byref(e))==0
    rr=s2.apply(owner,t.serial,event(e));assert rr.status=='replayed' and rr.sequence==r.sequence
    assert finish(g,native(owner),t,stream,U8.from_buffer_copy(next_key),C.byref(e),rr.sequence,U8.from_buffer_copy(rr.tag),C.byref(out))==0 and out.value==0
    free(C.byref(e));assert begin(g,native(owner),10,C.byref(t),C.byref(e))==9
    close(g,owner)
print('PASS native client key switch: old-key exact-ticket receipt denied, new-key replay settled')
