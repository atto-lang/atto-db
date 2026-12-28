"""Real SQLite authority: rotation, restart, bounded retention, concurrent ordering."""
import concurrent.futures
import hashlib
import hmac
import importlib.util
import pathlib
import random
import sqlite3
import sys
import tempfile
import threading

spec=importlib.util.spec_from_file_location('authority', pathlib.Path(__file__).with_name('sqlite-receipt-authority.py'))
a=importlib.util.module_from_spec(spec);sys.modules[spec.name]=a;spec.loader.exec_module(a)
stream=b'rotation-stream'; owner=a.Owner(1,2,1,4,5); new=a.Owner(1,2,2,6,7)
keys=[hashlib.sha256(f'test-only-key-{i}'.encode()).digest() for i in range(5)]
e=a.Event(b'op',b'k',1,bytes(32),b'x')
checks=0
def check(b):
    global checks
    checks+=1
    if not b: raise AssertionError('rotation invariant failed')
def opened(path,i):
    return a.Authority(path,stream,keys[i],key_generation=i+1)
def denied(path,i):
    try: opened(path,i)
    except ValueError: return True
    return False

with tempfile.TemporaryDirectory() as d:
    path=d+'/db';s=opened(path,0);check(s.claim(owner)=='ok')
    check(denied(path,1));check(s.rotate_key(keys[0],2)=='key_reuse');check(s.rotate_key(keys[1],3)=='invalid')
    r=s.apply(owner,1,e);check(r.status=='ok' and r.sequence==1)
    check(s.rotate_key(keys[1],2)=='ok')
    # Lost rotation response: exact old key is now fenced, reopen with new key.
    check(denied(path,0));check(s.claim(new)=='key_fenced')
    check(s.rotate_key(keys[2],2)=='key_fenced')
    check(s.apply(owner,2,e).status=='key_fenced')
    t=opened(path,1);r2=t.apply(owner,1,e)
    check(r2.status=='replayed' and r2.sequence==1 and r2.tag!=r.tag)
    check(hmac.compare_digest(r2.tag,a.sign(keys[1],stream,owner,1,e,1)))
    check(not hmac.compare_digest(r2.tag,a.sign(keys[0],stream,owner,1,e,1)))
    check(t.rotate_key(keys[0],3)=='key_reuse');check(t.rotate_key(keys[2],3)=='ok')
    check(denied(path,1));u=opened(path,2);check(u.claim(new)=='ok')
    check(u.apply(owner,1,e).status=='fenced');check(u.apply(new,1,e).sequence==1)
    with sqlite3.connect(path) as db:
        check(db.execute('select count(*) from operations').fetchone()==(1,))
        check(db.execute('select count(*) from signing_keys').fetchone()==(3,))
        check(db.execute('select commitment from signing_keys order by generation').fetchall()==[(a.key_commitment(k),) for k in keys[:3]])
    # Existing unprovisioned database cannot be silently bound to an arbitrary key.
    legacy=d+'/legacy';db=sqlite3.connect(legacy)
    db.execute('create table config(id INTEGER PRIMARY KEY, stream BLOB, max_ops INTEGER, max_bytes INTEGER)')
    db.execute('insert into config values(1,?,?,?)',(stream,10000,64<<20));db.commit();db.close()
    check(denied(legacy,0))
    check(denied(d+'/fresh-wrong-generation',1))
print('PASS rotation/reopen, rollback protection, replay, key reuse, legacy fail-closed')

# Actual independent connection races. A committed effect may precede rotation,
# but no old-key instance may admit a new transaction after rotation completes.
orders={'ok':0,'key_fenced':0}
with tempfile.TemporaryDirectory() as d:
    for i in range(64):
        path=f'{d}/{i}';s=opened(path,0);check(s.claim(owner)=='ok');bar=threading.Barrier(2)
        def apply(): bar.wait();return s.apply(owner,1,e)
        def rotate(): bar.wait();return s.rotate_key(keys[1],2)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            f=pool.submit(apply);g=pool.submit(rotate);r=f.result();check(g.result()=='ok')
        check(r.status in orders);orders[r.status]+=1
        check(s.apply(owner,2,e).status=='key_fenced')
        t=opened(path,1);rr=t.apply(owner,2,e)
        check(rr.status==('replayed' if r.status=='ok' else 'ok') and rr.sequence==1)
        with sqlite3.connect(path) as db:
            check(db.execute('select count(*) from operations').fetchone()==(1,))
            check(db.execute('select max(generation) from signing_keys').fetchone()==(2,))
print('PASS 64 rotation/apply races:',orders)

# Independent finite serial oracle: current key index, immutable record,
# stale instances, and key history. Every action reads actual database state.
rng=random.Random(0xA770);transitions=0;start=checks
with tempfile.TemporaryDirectory() as d:
    for i in range(96):
        path=f'{d}/{i}';current=0;instances=[opened(path,0)];check(instances[0].claim(owner)=='ok');committed=False
        for j in range(20):
            idx=rng.randrange(len(instances));s=instances[idx];act=rng.randrange(4)
            if act==0:
                expected='key_fenced' if idx!=current else 'replayed' if committed else 'ok'
                r=s.apply(owner,j+1,e);check(r.status==expected)
                if expected in ('replayed','ok'):
                    committed=True;check(r.sequence==1 and len(r.tag)==32)
                else: check(r.sequence==0 and r.tag==b'')
            elif act==1:
                if idx<4:
                    expected='key_fenced' if idx!=current else 'ok'
                    check(s.rotate_key(keys[idx+1],idx+2)==expected)
                    if expected=='ok': current+=1;instances.append(opened(path,current))
                else: check(s.rotate_key(keys[0],idx+2)=='key_reuse')
            elif act==2:
                check(s.claim(owner)==('replayed' if idx==current else 'key_fenced'))
            else:
                check(denied(path,idx)==(idx!=current))
            with sqlite3.connect(path) as db:
                check(db.execute('select max(generation),count(*) from signing_keys').fetchone()==(current+1,current+1))
                check(db.execute('select count(*) from operations').fetchone()==(int(committed),))
            transitions+=1
print(f'PASS rotation oracle: {transitions} transitions, {checks-start} assertions; total {checks} assertions')

# Competing authorized administrators cannot publish two keys for one generation.
# Exercise separate connections; then reconcile the winning proposed key.
start=checks
with tempfile.TemporaryDirectory() as d:
    for i in range(32):
        path=f'{d}/{i}';s=opened(path,0);bar=threading.Barrier(2)
        def rotate(k): bar.wait();return s.rotate_key(keys[k],2)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            x=pool.submit(rotate,1);y=pool.submit(rotate,2);results=[x.result(),y.result()]
        check(sorted(results)==['key_fenced','ok'])
        winner=results.index('ok')+1;loser=3-winner
        current=a.Authority(path,stream,keys[winner],key_generation=2)
        try: a.Authority(path,stream,keys[loser],key_generation=2)
        except ValueError: check(True)
        else: check(False)
        check(current.claim(owner)=='ok');check(s.claim(owner)=='key_fenced')
        with sqlite3.connect(path) as db: check(db.execute('select count(*) from signing_keys').fetchone()==(2,))
print(f'PASS 32 competing rotation histories, {checks-start} assertions')
