"""PostgreSQL 17+ trusted authority adapter; uses psql for dependency-free testing.
One subprocess per call, no shell, no secret key in SQL. External authentication
and privileged DB access required. Do not expose this adapter to untrusted guests.
"""
import importlib.util
import pathlib
import subprocess
import sys

spec=importlib.util.spec_from_file_location('sqlite_authority',pathlib.Path(__file__).with_name('sqlite-receipt-authority.py'))
a=importlib.util.module_from_spec(spec);sys.modules[spec.name]=a;spec.loader.exec_module(a)
Owner,Event,Receipt=a.Owner,a.Event,a.Receipt

def literal(v):
    if type(v) is bytes: return "decode('"+v.hex()+"','hex')"
    if type(v) is int: return str(v)
    raise ValueError('invalid SQL argument')

def query(sql):
    # SQL comes exclusively from fixed function names and encoded literals.
    # psql returns success only after explicit COMMIT; discard all output on failure.
    p=subprocess.run(['psql','-X','-qAt','-v','ON_ERROR_STOP=1'],input='BEGIN; SET LOCAL synchronous_commit=on; '+sql+'; COMMIT;\n',
                     text=True,capture_output=True,timeout=30)
    if p.returncode: raise RuntimeError('PostgreSQL outcome unknown or rejected')
    return p.stdout.strip()

class Authority:
    def __init__(self,stream,key,max_operations=10000,max_bytes=64<<20,*,key_generation=1):
        if not a.text_ok(stream) or type(key) is not bytes or len(key)!=32 or not a.positive(max_operations) or not a.positive(max_bytes) or not a.positive(key_generation,1024):
            raise ValueError('invalid authority configuration')
        self.stream,self.key,self.generation=stream,key,key_generation
        self.commitment=a.key_commitment(key)
        if self.call('configure',max_operations,max_bytes)!='ok': raise ValueError('authority configuration rejected')

    def call(self,name,*args,table=False):
        if name not in ('configure','claim','rotate','apply'): raise ValueError('invalid authority operation')
        values=','.join(map(literal,(self.stream,self.generation,self.commitment,*args)))
        return query(('SELECT * FROM ' if table else 'SELECT ')+'atto_authority.'+name+'('+values+')')

    def claim(self,o):
        if not isinstance(o,Owner) or not all(map(a.positive,o.values())): return 'invalid'
        return self.call('claim',*o.values())

    def rotate_key(self,key,g):
        if type(key) is not bytes or len(key)!=32 or not a.positive(g,1024): return 'invalid'
        return self.call('rotate',g,a.key_commitment(key))

    def apply(self,o,serial,event):
        if not isinstance(o,Owner) or not all(map(a.positive,o.values())) or not a.positive(serial,a.MAX_U) or not a.event_ok(event): return Receipt('invalid')
        status,seq=self.call('apply',*o.values(),event.operation,event.record,event.version,event.digest,event.payload,table=True).split('|')
        seq=int(seq)
        if status in ('ok','replayed'):
            if not a.positive(seq): raise RuntimeError('invalid committed sequence')
            return Receipt(status,seq,a.sign(self.key,self.stream,o,serial,event,seq))
        if seq!=0 or status not in ('invalid','key_fenced','fenced','collision','conflict','backpressure'): raise RuntimeError('invalid authority response')
        return Receipt(status)
