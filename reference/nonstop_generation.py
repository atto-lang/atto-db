"""Trusted external generation authority reference; no distributed consensus.
All admission and replacement use the SAME non-rollback authority database.
A replica's local database is not an authority and cannot issue generations.
"""
import hashlib
import hmac
import json
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path

MAX = (1 << 63) - 1
DOMAIN = b'atto/nonstop/storage-generation/v1\x00'


def ident(v):
    return type(v) is str and re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', v) is not None


def seal(key, scope, member, generation, plan):
    return hmac.new(key, DOMAIN + json.dumps([scope, member, generation, plan], separators=(',', ':'), ensure_ascii=True).encode('ascii'), hashlib.sha256).hexdigest()


def connect(path):
    db = sqlite3.connect(path, isolation_level=None, timeout=5)
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('PRAGMA synchronous=FULL')
    db.execute('CREATE TABLE IF NOT EXISTS generation(scope TEXT NOT NULL, member TEXT NOT NULL, value INTEGER NOT NULL, plan TEXT NOT NULL, PRIMARY KEY(scope,member))')
    return db


def replace(db, scope, member, expected, plan, fault=False):
    if not all(ident(x) for x in (scope,member,plan)) or type(expected) is not int or not 0 <= expected < MAX:
        return 'invalid'
    db.execute('BEGIN IMMEDIATE')
    try:
        prior = db.execute('SELECT value,plan FROM generation WHERE scope=? AND member=?',(scope,member)).fetchone()
        if prior == (expected+1,plan):
            result = 'duplicate'
        elif (prior[0] if prior else 0) != expected or (prior and prior[1] == plan):
            result = 'stale'
        else:
            db.execute('INSERT INTO generation VALUES(?,?,?,?) ON CONFLICT(scope,member) DO UPDATE SET value=excluded.value,plan=excluded.plan',(scope,member,expected+1,plan))
            if fault:
                raise RuntimeError('before commit')
            result = 'replaced'
        db.execute('COMMIT')
        return result
    except BaseException:
        if db.in_transaction:
            db.execute('ROLLBACK')
        raise


def admit(db, key, scope, member, generation, plan, tag):
    """Point-in-time check only; protected side effects require the same transaction."""
    if not all(ident(x) for x in (scope,member,plan)) or type(generation) is not int or not 1 <= generation <= MAX or type(key) is not bytes or len(key)<32 or type(tag) is not str or not re.fullmatch(r'[0-9a-f]{64}',tag):
        return False
    if not hmac.compare_digest(tag,seal(key,scope,member,generation,plan)):
        return False
    return db.execute('SELECT value,plan FROM generation WHERE scope=? AND member=?',(scope,member)).fetchone()==(generation,plan)


class Tests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'authority';self.a=connect(self.path);self.b=connect(self.path)
        self.addCleanup(self.a.close);self.addCleanup(self.b.close);self.key=b'x'*32
    def valid(self,g,p,scope='s',member='a'):
        return admit(self.b,self.key,scope,member,g,p,seal(self.key,scope,member,g,p))
    def test_replacement_and_replay(self):
        self.assertEqual(replace(self.a,'s','a',0,'p1'),'replaced')
        self.assertTrue(self.valid(1,'p1'))
        self.assertEqual(replace(self.a,'s','a',1,'p2'),'replaced')
        self.assertFalse(self.valid(1,'p1'));self.assertTrue(self.valid(2,'p2'))
        self.assertEqual(replace(self.b,'s','a',0,'p1'),'stale')
        self.assertEqual(replace(self.b,'s','a',1,'p2'),'duplicate')
    def test_scope_and_key(self):
        replace(self.a,'s','a',0,'p1')
        self.assertFalse(self.valid(1,'p1','other'));self.assertFalse(self.valid(1,'p1',member='b'))
        self.assertFalse(admit(self.a,self.key,'s','a',1,'p1',seal(b'y'*32,'s','a',1,'p1')))
        self.assertFalse(admit(self.a,self.key,'s','a',True,'p1','0'*64))
    def test_rollback_and_reopen(self):
        replace(self.a,'s','a',0,'p1')
        with self.assertRaises(RuntimeError):replace(self.a,'s','a',1,'p2',True)
        self.assertTrue(self.valid(1,'p1'));self.assertFalse(self.valid(2,'p2'))
        c=connect(self.path)
        try:self.assertEqual(replace(c,'s','a',1,'p2'),'replaced')
        finally:c.close()
        self.assertFalse(self.valid(1,'p1'))
    def test_exhaustion_and_cas(self):
        replace(self.a,'s','a',0,'p1')
        self.assertEqual(replace(self.b,'s','a',0,'p2'),'stale')
        self.assertEqual(replace(self.b,'s','a',1,'p1'),'stale')
        self.a.execute('UPDATE generation SET value=?',(MAX,))
        self.assertEqual(replace(self.b,'s','a',MAX,'p2'),'invalid')
        self.assertTrue(self.valid(MAX,'p1'))

if __name__=='__main__': unittest.main(verbosity=2)
