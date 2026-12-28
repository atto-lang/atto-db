"""Co-located generation fence, state and outbox; no external side effects."""
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from nonstop_generation import MAX, admit, connect, ident, replace, seal


def provision(db):
    db.executescript('''CREATE TABLE IF NOT EXISTS effect_state(scope TEXT PRIMARY KEY, value INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS effect_receipt(scope TEXT, command TEXT, delta INTEGER NOT NULL, value INTEGER NOT NULL, member TEXT NOT NULL, generation INTEGER NOT NULL, PRIMARY KEY(scope,command));
    CREATE TABLE IF NOT EXISTS effect_outbox(scope TEXT, command TEXT, value INTEGER NOT NULL, PRIMARY KEY(scope,command));''')


def apply(db, key, scope, member, generation, plan, tag, command, delta, fault=False):
    if not ident(command) or type(delta) is not int or delta not in (-1,1):
        return ('invalid',)
    db.execute('BEGIN IMMEDIATE')
    try:
        if not admit(db,key,scope,member,generation,plan,tag):
            result=('stale',)
        else:
            prior=db.execute('SELECT delta,value FROM effect_receipt WHERE scope=? AND command=?',(scope,command)).fetchone()
            if prior:
                result=('duplicate',prior[1]) if prior[0]==delta else ('conflict',)
            else:
                row=db.execute('SELECT value FROM effect_state WHERE scope=?',(scope,)).fetchone()
                value=(row[0] if row else 0)+delta
                if not -MAX-1<=value<=MAX:
                    result=('exhausted',)
                else:
                    db.execute('INSERT INTO effect_state VALUES(?,?) ON CONFLICT(scope) DO UPDATE SET value=excluded.value',(scope,value))
                    db.execute('INSERT INTO effect_receipt VALUES(?,?,?,?,?,?)',(scope,command,delta,value,member,generation))
                    if fault: raise RuntimeError('before outbox')
                    db.execute('INSERT INTO effect_outbox VALUES(?,?,?)',(scope,command,value))
                    result=('committed',value)
        db.execute('COMMIT')
        return result
    except BaseException:
        if db.in_transaction: db.execute('ROLLBACK')
        raise


class Tests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'authority';self.db=connect(self.path);self.addCleanup(self.db.close)
        provision(self.db);self.key=b'x'*32
        self.assertEqual(replace(self.db,'s','a',0,'p1'),'replaced')
    def run_command(self,db,g,p,cmd='x',delta=1,fault=False):
        return apply(db,self.key,'s','a',g,p,seal(self.key,'s','a',g,p),cmd,delta,fault)
    def test_replacement_dedup(self):
        self.assertEqual(self.run_command(self.db,1,'p1'),('committed',1))
        self.assertEqual(replace(self.db,'s','a',1,'p2'),'replaced')
        self.assertEqual(self.run_command(self.db,1,'p1'),('stale',))
        self.assertEqual(self.run_command(self.db,2,'p2'),('duplicate',1))
        self.assertEqual(self.run_command(self.db,2,'p2',delta=-1),('conflict',))
        self.assertEqual(self.db.execute('SELECT count(*) FROM effect_outbox').fetchone(),(1,))
    def test_rollback(self):
        with self.assertRaises(RuntimeError): self.run_command(self.db,1,'p1',fault=True)
        for table in ('effect_state','effect_receipt','effect_outbox'):
            self.assertEqual(self.db.execute('SELECT count(*) FROM '+table).fetchone(),(0,))
        other=connect(self.path)
        try: self.assertEqual(self.run_command(other,1,'p1'),('committed',1))
        finally: other.close()
    def test_racing_replacement(self):
        for g in range(1,17):
            gate=Barrier(2,timeout=10);cmd='x'+str(g);p='p'+str(g);q='p'+str(g+1)
            def worker(replacing):
                db=connect(self.path)
                try:
                    gate.wait()
                    return replace(db,'s','a',g,q) if replacing else self.run_command(db,g,p,cmd)
                finally: db.close()
            with ThreadPoolExecutor(max_workers=2) as pool:
                w,r=pool.submit(worker,False),pool.submit(worker,True)
                result=w.result();self.assertEqual(r.result(),'replaced')
            self.assertIn(result[0],('committed','stale'))
            self.assertEqual(self.run_command(self.db,g,p,cmd),('stale',))
            new=self.run_command(self.db,g+1,q,cmd)
            self.assertEqual(new[0],'duplicate' if result[0]=='committed' else 'committed')
            self.assertEqual(self.db.execute('SELECT value FROM effect_state').fetchone(),(g,))
            self.assertEqual(self.db.execute('SELECT count(*) FROM effect_receipt').fetchone(),(g,))
            self.assertEqual(self.db.execute('SELECT count(*) FROM effect_outbox').fetchone(),(g,))
    def test_auth_and_bounds(self):
        self.assertEqual(apply(self.db,self.key,'s','a',1,'p1','0'*64,'x',1),('stale',))
        self.assertEqual(self.run_command(self.db,1,'p1',delta=True),('invalid',))
        self.db.execute('INSERT INTO effect_state VALUES(?,?)',('s',MAX))
        self.assertEqual(self.run_command(self.db,1,'p1'),('exhausted',))
        self.assertEqual(self.db.execute('SELECT count(*) FROM effect_receipt').fetchone(),(0,))

if __name__=='__main__': unittest.main(verbosity=2)
