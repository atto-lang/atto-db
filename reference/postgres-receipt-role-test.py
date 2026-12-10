"""Actual PostgreSQL function privileges and concurrent key-rotation tests.
Run only in an isolated test database as a trusted role able to create NOLOGIN
roles. These roles are not tenant identities; the application authenticates
principals before calling the functions. No real credentials are provisioned.
"""
import concurrent.futures
import importlib.util
import pathlib
import subprocess
import sys
import threading
import uuid

spec=importlib.util.spec_from_file_location('pg_authority',pathlib.Path(__file__).with_name('postgres-receipt-authority.py'))
p=importlib.util.module_from_spec(spec);sys.modules[spec.name]=p;spec.loader.exec_module(p)
a=p.a
key=bytes(range(32)); new=bytes(reversed(range(32))); third=bytes([97])*32
owner=a.Owner(1,2,1,3,4);event=a.Event(b'op',b'k',1,bytes(32),b'x')
checks=0
def eq(x,y):
    global checks
    assert x==y,(x,y)
    checks+=1

def sqlcall(role,name,*args,table=False):
    # All role names are generated below from a fixed prefix and hex UUID.
    return p.query('SET LOCAL ROLE '+role+'; SELECT '+('* FROM ' if table else '')+'atto_authority.'+name+'('+','.join(map(p.literal,args))+')')

def denied(role,sql):
    global checks
    result=subprocess.run(['psql','-X','-qAt','-v','ON_ERROR_STOP=1','-v','VERBOSITY=verbose'],
        input='BEGIN; SET LOCAL ROLE '+role+'; '+sql+'; COMMIT;\n',text=True,capture_output=True,timeout=30)
    assert result.returncode!=0 and '42501:' in result.stderr,(result.returncode,result.stdout,result.stderr)
    checks+=1

suffix=uuid.uuid4().hex
admin='atto_test_admin_'+suffix
writer='atto_test_apply_'+suffix
outsider='atto_test_none_'+suffix
roles=(admin,writer,outsider)
s=uuid.uuid4().hex.encode(); c=a.key_commitment(key)
prefix=(s,1,c)
p.query('; '.join('CREATE ROLE '+r+' NOLOGIN' for r in roles))
try:
    p.query('GRANT USAGE ON SCHEMA atto_authority TO '+admin+','+writer
      +'; GRANT EXECUTE ON FUNCTION atto_authority.configure(bytea,integer,bytea,bigint,bigint),'
      +'atto_authority.claim(bytea,integer,bytea,bigint,bigint,bigint,bigint,bigint),'
      +'atto_authority.rotate(bytea,integer,bytea,integer,bytea) TO '+admin
      +'; GRANT EXECUTE ON FUNCTION atto_authority.apply(bytea,integer,bytea,bigint,bigint,bigint,bigint,bigint,bytea,bytea,bigint,bytea,bytea) TO '+writer)
    eq(sqlcall(admin,'configure',*prefix,2,1000),'ok')
    eq(sqlcall(admin,'claim',*prefix,*owner.values()),'ok')
    args=(*prefix,*owner.values(),event.operation,event.record,event.version,event.digest,event.payload)
    eq(sqlcall(writer,'apply',*args,table=True),'ok|1')
    eq(sqlcall(writer,'apply',*args,table=True),'replayed|1')
    asql='SELECT * FROM atto_authority.apply('+','.join(map(p.literal,args))+')'
    csql='SELECT atto_authority.claim('+','.join(map(p.literal,(*prefix,*owner.values())))+')'
    rsql='SELECT atto_authority.rotate('+','.join(map(p.literal,(*prefix,2,a.key_commitment(new))))+')'
    denied(admin,asql);denied(outsider,asql);denied(writer,csql);denied(writer,rsql)
    for role in (admin,writer):
        denied(role,'SELECT * FROM atto_authority.keys')
        denied(role,'UPDATE atto_authority.streams SET hwm=0')
        denied(role,'DELETE FROM atto_authority.ops')
        denied(role,'CREATE TABLE atto_authority.intruder(x int)')
    eq(sqlcall(admin,'rotate',*prefix,2,a.key_commitment(new)),'ok')
    eq(sqlcall(writer,'apply',*args,table=True),'key_fenced|0')
    eq(sqlcall(writer,'apply',s,2,a.key_commitment(new),*args[3:],table=True),'replayed|1')
    eq(p.query("SELECT hwm||'|'||generation FROM atto_authority.streams WHERE stream="+p.literal(s)),'1|2')
finally:
    for role in roles:
        p.query('DROP OWNED BY '+role+'; DROP ROLE '+role)
print('PASS PostgreSQL restricted trusted function roles: '+str(checks)+' assertions')

before=checks;orders={'ok':0,'key_fenced':0}
for i in range(32):
    s=uuid.uuid4().hex.encode(); old=p.Authority(s,key,2,1000)
    eq(old.claim(owner),'ok')
    barrier=threading.Barrier(2)
    def apply():barrier.wait();return old.apply(owner,1,event)
    def rotate():barrier.wait();return old.rotate_key(new,2)
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        x=pool.submit(apply);y=pool.submit(rotate);r=x.result();eq(y.result(),'ok')
    assert r.status in orders;orders[r.status]+=1
    eq(old.apply(owner,2,event).status,'key_fenced')
    now=p.Authority(s,new,2,1000,key_generation=2)
    retry=now.apply(owner,3,event)
    eq(retry.status,'replayed' if r.status=='ok' else 'ok')
    eq(retry.sequence,1);eq(retry.tag,a.sign(new,s,owner,3,event,1))
    eq(p.query("SELECT hwm||'|'||generation FROM atto_authority.streams WHERE stream="+p.literal(s)),'1|2')
print('PASS PostgreSQL rotation/apply: 32 histories, '+str(checks-before)+' assertions, '+str(orders))
before=checks
for i in range(16):
    s=uuid.uuid4().hex.encode();old=p.Authority(s,key,2,1000);eq(old.claim(owner),'ok')
    barrier=threading.Barrier(2)
    def rotate(k):barrier.wait();return old.rotate_key(k,2)
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        x=pool.submit(rotate,new);y=pool.submit(rotate,third);first,second=x.result(),y.result()
    eq(sorted([first,second]),['key_fenced','ok'])
    winner,loser=(new,third) if first=='ok' else (third,new)
    now=p.Authority(s,winner,2,1000,key_generation=2)
    try:p.Authority(s,loser,2,1000,key_generation=2)
    except ValueError:checks+=1
    else:raise AssertionError('losing key admitted')
    eq(now.apply(owner,1,event).sequence,1)
    eq(now.rotate_key(key,3),'key_reuse')
    eq(p.query('SELECT count(*) FROM atto_authority.keys WHERE stream='+p.literal(s)),'2')
print('PASS PostgreSQL competing rotations: 16 histories, '+str(checks-before)+' assertions; total='+str(checks))
