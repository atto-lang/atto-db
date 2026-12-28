"""Host-only checkpoint evidence and promotion/write races; no restore authority."""
import hashlib
import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from nonstop_fenced_store import connect, apply, promote

LIMIT = 64
MAX_BYTES = 32768


def capture(db, actor):
    db.execute('BEGIN')
    try:
        head = db.execute('SELECT epoch,owner,version,value FROM actor WHERE id=?',(actor,)).fetchone()
        rows = db.execute('SELECT command,delta,version,value FROM receipt WHERE actor=? ORDER BY version LIMIT ?', (actor,LIMIT+1)).fetchall()
        outbox = db.execute('SELECT command FROM outbox WHERE actor=? ORDER BY command LIMIT ?', (actor,LIMIT+1)).fetchall()
        if head is None or len(rows)>LIMIT or len(outbox)>LIMIT:
            raise ValueError('missing or oversized checkpoint')
        payload = json.dumps([actor,head,rows,outbox],ensure_ascii=True,separators=(',',':')).encode()
        validate(payload,hashlib.sha256(payload).hexdigest(),actor,head[0],head[2])
        db.execute('COMMIT')
        return payload
    except BaseException:
        if db.in_transaction:
            db.execute('ROLLBACK')
        raise


def validate(payload, trusted_digest, actor, epoch, min_version):
    if len(payload)>MAX_BYTES or hashlib.sha256(payload).hexdigest()!=trusted_digest:
        raise ValueError('size or digest')
    try:
        scope,head,rows,outbox=json.loads(payload)
        e,owner,version,value=head
        if scope!=actor or e!=epoch or not owner or type(version) is not int or not min_version<=version<=LIMIT or len(rows)!=version or len(outbox)!=version:
            raise ValueError('identity or prefix')
        total=0
        ids=set()
        for i,(command,delta,v,result) in enumerate(rows,1):
            if not isinstance(command,str) or not command or command in ids or type(delta) is not int or delta not in (-1,1) or v!=i:
                raise ValueError('receipt')
            ids.add(command)
            total+=delta
            if result!=total:
                raise ValueError('receipt result')
        if total!=value or sorted([r[0] for r in outbox])!=sorted(ids):
            raise ValueError('state or outbox')
    except (TypeError,IndexError,KeyError) as exc:
        raise ValueError('malformed checkpoint') from exc
    return version


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'actor.db'
        self.db=connect(self.path); self.addCleanup(self.db.close)
        self.db.execute("INSERT INTO actor VALUES('a',1,'p',0,0)")
    def test_checkpoint_integrity(self):
        apply(self.db,'a',1,'p','x',1)
        image=capture(self.db,'a'); digest=hashlib.sha256(image).hexdigest()
        self.assertEqual(validate(image,digest,'a',1,1),1)
        for bad in (image[:-1],image+b' ',b'x'*(MAX_BYTES+1)):
            with self.assertRaises(ValueError): validate(bad,digest,'a',1,1)
        for actor,epoch,minimum in (('b',1,1),('a',2,1),('a',1,2)):
            with self.assertRaises(ValueError): validate(image,digest,actor,epoch,minimum)
        self.db.execute("DELETE FROM outbox WHERE actor='a'")
        with self.assertRaises(ValueError): capture(self.db,'a')
    def test_write_promotion_race(self):
        for _ in range(32):
            self.db.executescript("DELETE FROM receipt; DELETE FROM outbox; UPDATE actor SET epoch=1,owner='p',version=0,value=0;")
            barrier=threading.Barrier(2,timeout=5)
            def run(is_write):
                db=connect(self.path)
                try:
                    barrier.wait()
                    return apply(db,'a',1,'p','x',1) if is_write else promote(db,'a',1,'p','b')
                finally: db.close()
            with ThreadPoolExecutor(max_workers=2) as pool:
                a=pool.submit(run,True); b=pool.submit(run,False)
                result=a.result(timeout=10); self.assertTrue(b.result(timeout=10))
            self.assertIn(result,[('stale',),('committed',1,1)])
            expected=int(result[0]=='committed')
            self.assertEqual(self.db.execute('SELECT epoch,owner,version,value FROM actor').fetchone(),(2,'b',expected,expected))
            self.assertEqual(apply(self.db,'a',1,'p','y',1),('stale',))
            image=capture(self.db,'a')
            self.assertEqual(validate(image,hashlib.sha256(image).hexdigest(),'a',2,expected),expected)
            self.assertEqual(apply(self.db,'a',2,'b','x',1),('duplicate' if expected else 'committed',1,1))

if __name__=='__main__':
    unittest.main(verbosity=2)
