"""Finite differential test: real C driver versus independent serial oracle.
Only normal, replay, time and bounded-copy backpressure paths; no VFS fault model."""
import ctypes as C
import itertools
import pathlib
import sys
import tempfile
from dataclasses import dataclass, field

class Policy(C.Structure):
    _fields_=[('interval',C.c_uint64),('threshold',C.c_uint64),('retry_base',C.c_uint64),('retry_cap',C.c_uint64),('max_pages',C.c_int),('max_bytes',C.c_uint64)]
class Result(C.Structure):
    _fields_=[('status',C.c_int),('version',C.c_int64),('change_sequence',C.c_int64)]
class Progress(C.Structure):
    _fields_=[('committed',C.c_uint64),('durable',C.c_uint64),('now',C.c_uint64),('retry_at',C.c_uint64),('uncertain',C.c_int)]
def bind(lib,name,args,result):
    fn=getattr(lib,name);fn.argtypes=args;fn.restype=result;return fn
lib=C.CDLL(sys.argv[1]);ptr=C.c_void_p;u=C.c_uint64;ci=C.c_int
op=bind(lib,'atto_snapshot_driver_open',[C.c_char_p,Policy,u,C.POINTER(ptr)],ci)
put=bind(lib,'atto_snapshot_driver_put',[ptr,u,C.c_char_p,ptr,C.c_char_p,C.c_int64,ptr,C.c_size_t],Result)
tick=bind(lib,'atto_snapshot_driver_tick',[ptr,u,ci,ci],ci)
progress=bind(lib,'atto_snapshot_driver_progress',[ptr,C.POINTER(Progress)],ci)
close=bind(lib,'atto_snapshot_driver_close',[ptr],None)
digest=(C.c_ubyte*32)(1);payload=C.create_string_buffer(b'a')
@dataclass
class Oracle:
    now:int=0
    committed:int=0
    durable:int=0
    since:int=0
    retry:int=0
    delay:int=3
    ids:set=field(default_factory=set)
    def step(self,action,index):
        t=self.now+1
        if action=='reverse':return 6
        if action=='wait':t=self.now+10
        self.now=t
        if action in ('put','same'):
            key=f'new{index}' if action=='put' else 'same'
            if key in self.ids:return 1
            self.ids.add(key)
            if self.committed==self.durable:self.since=t
            self.committed+=1
            return 0
        if self.committed==self.durable:return 0
        if t<self.retry:return 2
        if action!='force' and self.committed-self.durable<2 and t-self.since<10:return 1
        if action=='small':
            self.retry=t+self.delay
            self.delay=min(8,self.delay*2)
            return 4
        self.durable=self.committed;self.retry=0;self.delay=3
        return 3
    def state(self):return (self.committed,self.durable,self.now,self.retry,0)
actions=('put','same','tick','small','force','wait','reverse')
counts={};histories=edges=assertions=0
with tempfile.TemporaryDirectory(prefix='atto-diff-') as root:
    for history in itertools.product(actions,repeat=4):
        path=pathlib.Path(root)/'db'
        d=ptr();assert op(str(path).encode(),Policy(10,2,3,8,128,128*4096),0,C.byref(d))==0 and d
        m=Oracle()
        try:
            for i,a in enumerate(history):
                t=m.now+1
                if a=='wait':t=m.now+10
                if a=='reverse':t=m.now-1 if m.now else 0
                if a=='reverse' and m.now==0:
                    # A clock cannot go below zero. Exercise invalid copy limit instead.
                    got=tick(d,0,0,0)
                elif a in ('put','same'):
                    key=(f'new{i}' if a=='put' else 'same').encode()
                    got=put(d,t,key,digest,key,0,payload,1).status
                else:
                    got=tick(d,t,int(a=='force'),1 if a=='small' else 128)
                expected=m.step(a,i)
                assert got==expected,(history,i,a,got,expected)
                x=Progress();assert progress(d,C.byref(x))==0
                assert (x.committed,x.durable,x.now,x.retry_at,x.uncertain)==m.state(),(history,i,m,x)
                assert x.durable<=x.committed
                counts[(a,got)]=counts.get((a,got),0)+1
                edges+=1;assertions+=4
        finally:close(d)
        path.unlink()
        histories+=1
assert counts[('same',1)]>0 and counts[('small',4)]>0 and counts[('force',2)]>0 and counts[('wait',3)]>0
print(f'native differential: {histories} histories, {edges} transitions, {assertions+1} assertions, {len(counts)} action/status pairs')
