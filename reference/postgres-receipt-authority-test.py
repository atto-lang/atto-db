"""Real PostgreSQL authority compared against independent SQLite authority."""
import importlib.util
import pathlib
import sys
import tempfile
import concurrent.futures
import threading
import uuid
spec=importlib.util.spec_from_file_location('pg_authority',pathlib.Path(__file__).with_name('postgres-receipt-authority.py'))
p=importlib.util.module_from_spec(spec);sys.modules[spec.name]=p;spec.loader.exec_module(p)
a=p.a
key=bytes(range(32));nextkey=bytes(reversed(range(32)))
owner=a.Owner(1,2,1,3,4);nextowner=a.Owner(1,2,2,5,6)
digest=bytes(32)
def evt(op,v,b=b'x'):return a.Event(op,b'k',v,digest,b)
checks=0
def eq(x,y):
    global checks
    assert x==y,(x,y)
    checks+=1
def stream():return uuid.uuid4().hex.encode()
with tempfile.TemporaryDirectory() as tmp:
    for code in range(64):
        s=stream();pg=p.Authority(s,key,2,1000);sq=a.Authority(f'{tmp}/{code}.db',s,key,2,1000)
        eq(pg.claim(owner),sq.claim(owner))
        actions=[evt(b'a',1),evt(b'a',1,b'y'),evt(b'b',2),evt(b'c',3)]
        for i in range(3):
            v=actions[code%4];code//=4
            eq(pg.apply(owner,i+1,v),sq.apply(owner,i+1,v))
        eq(pg.claim(nextowner),sq.claim(nextowner))
        eq(pg.apply(owner,4,actions[0]),sq.apply(owner,4,actions[0]))
        eq(pg.rotate_key(nextkey,2),sq.rotate_key(nextkey,2))
        eq(pg.apply(nextowner,5,actions[0]),sq.apply(nextowner,5,actions[0]))
        pg=p.Authority(s,nextkey,2,1000,key_generation=2);sq=a.Authority(sq.path,s,nextkey,2,1000,key_generation=2)
        eq(pg.apply(nextowner,6,actions[0]),sq.apply(nextowner,6,actions[0]))
        eq(pg.rotate_key(key,3),sq.rotate_key(key,3))
    print('PASS PostgreSQL/SQLite authority differential: 64 traces, '+str(checks)+' assertions')
    before=checks;orders={'ok':0,'fenced':0}
    for i in range(16):
        s=stream();pg=p.Authority(s,key,2,1000);eq(pg.claim(owner),'ok')
        barrier=threading.Barrier(2)
        def send():barrier.wait();return pg.apply(owner,1,evt(b'a',1))
        def claim():barrier.wait();return pg.claim(nextowner)
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            f=pool.submit(send);g=pool.submit(claim);r=f.result();eq(g.result(),'ok')
        assert r.status in orders;orders[r.status]+=1
        eq(pg.apply(owner,2,evt(b'b',2)).status,'fenced')
        replay=pg.apply(nextowner,3,evt(b'a',1));eq(replay.status,'replayed' if r.status=='ok' else 'ok');eq(replay.sequence,1)
    print('PASS concurrent PostgreSQL takeover: 16 histories, '+str(checks-before)+' assertions, '+str(orders))
    s=stream();pg=p.Authority(s,key,2,1000);eq(pg.claim(owner),'ok')
    p.query("CREATE FUNCTION atto_authority.inject_test_failure() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'injected'; END $$; CREATE TRIGGER inject_test_failure BEFORE INSERT ON atto_authority.records FOR EACH ROW EXECUTE FUNCTION atto_authority.inject_test_failure()")
    try:
        try:pg.apply(owner,1,evt(b'a',1))
        except RuntimeError:pass
        else:raise AssertionError('failure produced receipt')
        eq(p.query("SELECT hwm||'|'||used_bytes FROM atto_authority.streams WHERE stream="+p.literal(s)),'0|0')
        eq(p.query("SELECT count(*) FROM atto_authority.ops WHERE stream="+p.literal(s)),'0')
    finally:p.query("DROP TRIGGER inject_test_failure ON atto_authority.records; DROP FUNCTION atto_authority.inject_test_failure()")
    r=pg.apply(owner,1,evt(b'a',1));eq(r.status,'ok');eq(r.sequence,1)
    eq(pg.apply(owner,2,evt(b'a',1)).sequence,1)
    print('PASS PostgreSQL injected failure rollback and committed retry; total assertions='+str(checks))
