"""Local SQLite reference: trusted epoch authority, not distributed consensus."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

MAX = (1 << 63) - 1


def connect(path):
    db = sqlite3.connect(path, isolation_level=None, timeout=5)
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('PRAGMA synchronous=FULL')
    db.executescript('''CREATE TABLE IF NOT EXISTS actor(id TEXT PRIMARY KEY, epoch INTEGER NOT NULL, owner TEXT NOT NULL, version INTEGER NOT NULL, value INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS receipt(actor TEXT NOT NULL, command TEXT NOT NULL, delta INTEGER NOT NULL, version INTEGER NOT NULL, value INTEGER NOT NULL, PRIMARY KEY(actor,command));
    CREATE TABLE IF NOT EXISTS outbox(actor TEXT NOT NULL, command TEXT NOT NULL, PRIMARY KEY(actor,command));''')
    return db


def tx(db, fn):
    db.execute('BEGIN IMMEDIATE')
    try:
        result = fn()
        db.execute('COMMIT')
        return result
    except BaseException:
        db.execute('ROLLBACK')
        raise


def promote(db, actor, expected, owner, replacement):
    if type(expected) is not int or not 1 <= expected < MAX or not replacement or replacement == owner:
        return False
    return tx(db, lambda: db.execute('UPDATE actor SET epoch=epoch+1,owner=? WHERE id=? AND epoch=? AND owner=?', (replacement,actor,expected,owner)).rowcount == 1)


def apply(db, actor, epoch, owner, command, delta, fault=False):
    if type(epoch) is not int or not 1 <= epoch <= MAX or type(delta) is not int or delta not in (-1,1) or not command:
        return ('invalid',)
    def body():
        row = db.execute('SELECT epoch,owner,version,value FROM actor WHERE id=?',(actor,)).fetchone()
        if row is None or row[:2] != (epoch,owner):
            return ('stale',)
        old = db.execute('SELECT delta,version,value FROM receipt WHERE actor=? AND command=?',(actor,command)).fetchone()
        if old is not None:
            return ('duplicate',*old[1:]) if old[0] == delta else ('conflict',)
        version,value = row[2]+1,row[3]+delta
        if version > MAX or not -MAX <= value <= MAX:
            return ('exhausted',)
        db.execute('UPDATE actor SET version=?,value=? WHERE id=?',(version,value,actor))
        db.execute('INSERT INTO receipt VALUES(?,?,?,?,?)',(actor,command,delta,version,value))
        if fault:
            raise RuntimeError('injected failure before outbox')
        db.execute('INSERT INTO outbox VALUES(?,?)',(actor,command))
        return ('committed',version,value)
    return tx(db,body)


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name)/'actor.db'
        self.a = connect(self.path)
        self.a.execute("INSERT INTO actor VALUES('actor',1,'a',0,0)")
        self.b = connect(self.path)
    def tearDown(self):
        self.a.close(); self.b.close(); self.tmp.cleanup()
    def test_failover_and_lost_reply(self):
        self.assertEqual(apply(self.a,'actor',1,'a','x',1),('committed',1,1))
        self.assertTrue(promote(self.b,'actor',1,'a','b'))
        self.assertFalse(promote(self.a,'actor',1,'a','c'))
        self.assertEqual(apply(self.a,'actor',1,'a','y',1),('stale',))
        self.assertEqual(apply(self.b,'actor',2,'b','x',1),('duplicate',1,1))
        self.assertEqual(apply(self.b,'actor',2,'b','x',-1),('conflict',))
        self.assertEqual(self.b.execute('SELECT count(*) FROM outbox').fetchone(),(1,))
    def test_rollback_and_reopen(self):
        with self.assertRaises(RuntimeError):
            apply(self.a,'actor',1,'a','x',1,True)
        self.a.close(); self.a = connect(self.path)
        self.assertEqual(self.a.execute('SELECT version,value FROM actor').fetchone(),(0,0))
        for table in ('receipt','outbox'):
            self.assertEqual(self.a.execute('SELECT count(*) FROM '+table).fetchone(),(0,))
        self.assertEqual(apply(self.b,'actor',1,'a','x',1),('committed',1,1))
        self.a.close(); self.a = connect(self.path)
        self.assertEqual(apply(self.a,'actor',1,'a','x',1),('duplicate',1,1))
    def test_epoch_exhaustion(self):
        self.a.execute('UPDATE actor SET epoch=?',(MAX,))
        self.assertFalse(promote(self.b,'actor',MAX,'a','b'))
        self.assertEqual(apply(self.b,'actor',MAX-1,'a','x',1),('stale',))
        self.assertEqual(apply(self.b,'actor',MAX,'a','x',1),('committed',1,1))
    def test_scope_and_owner(self):
        self.assertEqual(apply(self.b,'unknown',1,'a','x',1),('stale',))
        self.assertEqual(apply(self.b,'actor',1,'b','x',1),('stale',))
        self.assertEqual(apply(self.b,'actor',True,'a','x',1),('invalid',))


if __name__ == '__main__':
    unittest.main(verbosity=2)
