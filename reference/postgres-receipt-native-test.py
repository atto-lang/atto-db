"""PostgreSQL authority and actual native C SQLite outbox: end-to-end."""
import ctypes as C
import importlib.util
import pathlib
import sys
import tempfile
import uuid
spec=importlib.util.spec_from_file_location('pg_authority',pathlib.Path(__file__).with_name('postgres-receipt-authority.py'))
p=importlib.util.module_from_spec(spec);sys.modules[spec.name]=p;spec.loader.exec_module(p)
a=p.a
class Owner(C.Structure):
    _fields_=[(k,C.c_uint64) for k in ('tenant','actor','epoch','issuer')]
class Ticket(C.Structure):
    _fields_=[('gate',C.c_uint64),('serial',C.c_uint64)]
class Event(C.Structure):
    _fields_=[('operation',C.c_char_p),('digest',C.c_uint8*32),('record',C.c_char_p),('version',C.c_int64),('payload',C.c_void_p),('length',C.c_size_t)]
class Result(C.Structure):
    _fields_=[('status',C.c_int),('version',C.c_int64),('sequence',C.c_int64)]
U8=C.c_uint8*32; P=C.c_void_p; lib=C.CDLL(sys.argv[1])
def bind(n,args):
    f=getattr(lib,n);f.argtypes=args;f.restype=C.c_int;return f
open_gate=bind('atto_gate_open',[Owner,C.c_uint64,C.c_char_p,C.POINTER(P)])
put=bind('atto_gate_put',[P,Owner,C.c_char_p,C.POINTER(C.c_uint8),C.c_char_p,C.c_int64,P,C.c_size_t,C.c_int64,C.c_int64,C.POINTER(Result)])
begin=bind('atto_gate_begin',[P,Owner,C.c_size_t,C.POINTER(Ticket),C.POINTER(Event)])
finish=bind('atto_gate_finish_authenticated',[P,Owner,Ticket,C.c_char_p,C.POINTER(C.c_uint8),C.POINTER(Event),C.c_int64,C.POINTER(C.c_uint8),C.POINTER(C.c_int)])
retire=bind('atto_gate_retire',[P,Owner]);destroy=bind('atto_gate_destroy',[C.POINTER(P),Owner])
free=lib.atto_sqlite_free_outbox_event;free.argtypes=[C.POINTER(Event)];free.restype=None
def native(o):return Owner(*o.values()[:4])
def event(e):return a.Event(e.operation,e.record,e.version,bytes(e.digest),C.string_at(e.payload,e.length))
def close(g,o):
    assert retire(g,native(o))==0
    assert destroy(C.byref(g),native(o))==0
key=bytes(range(32));newkey=bytes(reversed(range(32)));stream=uuid.uuid4().hex.encode();digest=bytes([4])*32
old=a.Owner(1,2,1,4,5);new=a.Owner(1,2,2,6,7)
s=p.Authority(stream,key,2,1000);assert s.claim(old)=='ok'
with tempfile.TemporaryDirectory() as tmp:
    local=(tmp+'/local.db').encode();g=P();assert open_gate(native(old),old.gate,local,C.byref(g))==0
    result=Result();payload=C.create_string_buffer(b'abc')
    assert put(g,native(old),b'op',U8.from_buffer_copy(digest),b'k',0,payload,3,2,10,C.byref(result))==0 and result.status==0
    t=Ticket();e=Event();assert begin(g,native(old),10,C.byref(t),C.byref(e))==0
    original=event(e);r=s.apply(old,t.serial,original);assert r.status=='ok' and r.sequence==1
    # Lose the reply, drain, close and reopen with a new local/remote incarnation.
    rc=C.c_int();assert finish(g,native(old),t,stream,U8.from_buffer_copy(key),C.byref(e),0,None,C.byref(rc))==8
    free(C.byref(e));close(g,old)
    assert s.claim(new)=='ok' and s.apply(old,1,original).status=='fenced'
    assert open_gate(native(new),new.gate,local,C.byref(g))==0
    assert begin(g,native(new),10,C.byref(t),C.byref(e))==0
    r2=s.apply(new,t.serial,event(e));assert r2.status=='replayed' and r2.sequence==1
    # Rotate after signing the exact active-ticket receipt. Old key must fail.
    assert s.rotate_key(newkey,2)=='ok'
    assert finish(g,native(new),t,stream,U8.from_buffer_copy(newkey),C.byref(e),1,U8.from_buffer_copy(r2.tag),C.byref(rc))==8
    free(C.byref(e));assert begin(g,native(new),10,C.byref(t),C.byref(e))==0
    s=p.Authority(stream,newkey,2,1000,key_generation=2)
    r3=s.apply(new,t.serial,event(e));assert r3.status=='replayed' and r3.sequence==1
    assert finish(g,native(new),t,stream,U8.from_buffer_copy(newkey),C.byref(e),1,U8.from_buffer_copy(r3.tag),C.byref(rc))==0 and rc.value==0
    free(C.byref(e));assert begin(g,native(new),10,C.byref(t),C.byref(e))==9
    close(g,new)
    assert p.query('SELECT hwm FROM atto_authority.streams WHERE stream='+p.literal(stream))=='1'
print('PASS native SQLite client / PostgreSQL authority: lost reply, takeover, key rotation, stale tag denial, original sequence, durable authenticated ACK')
