"""Local authenticated authority publication reference, not a quorum protocol."""
import hashlib
import hmac
import json
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path

DOMAIN = b'atto/nonstop/checkpoint-authority/v1\x00'
MAX = (1 << 63) - 1


def ident(value):
    return type(value) is str and re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', value) is not None


def encode(value):
    return json.dumps(value, ensure_ascii=True, separators=(',', ':')).encode('ascii')


def mac(key, body):
    return hmac.new(key, DOMAIN + body, hashlib.sha256).hexdigest()


def sign(key, key_id, scope, actor, epoch, owner, version, checksum):
    body = encode([key_id, scope, actor, epoch, owner, version, checksum])
    return encode([body.decode('ascii'), mac(key, body)])


def verify(raw, keys, expected_scope):
    if type(raw) is not bytes or len(raw) > 4096:
        raise ValueError('size')
    try:
        envelope = json.loads(raw.decode('ascii'))
        if type(envelope) is not list or len(envelope) != 2 or any(type(x) is not str for x in envelope):
            raise ValueError('envelope')
        body, tag = envelope[0].encode('ascii'), envelope[1]
        fields = json.loads(body)
        if type(fields) is not list or len(fields) != 7:
            raise ValueError('fields')
        kid, scope, actor, epoch, owner, version, checksum = fields
        if not all(ident(x) for x in (kid, scope, actor, owner)) or scope != expected_scope:
            raise ValueError('scope')
        if type(epoch) is not int or not 1 <= epoch <= MAX or type(version) is not int or not 0 <= version <= 64:
            raise ValueError('integer')
        if type(checksum) is not str or not re.fullmatch(r'[0-9a-f]{64}', checksum) or not re.fullmatch(r'[0-9a-f]{64}', tag):
            raise ValueError('digest')
        key = keys.get(kid)
        if type(key) is not bytes or len(key) < 32 or not hmac.compare_digest(mac(key, body), tag):
            raise ValueError('authentication')
        if encode(fields) != body or encode(envelope) != raw:
            raise ValueError('canonical')
        return actor, epoch, owner, version, checksum
    except (UnicodeError, RecursionError, TypeError, OverflowError) as exc:
        raise ValueError('malformed') from exc


def connect(path):
    db = sqlite3.connect(path, isolation_level=None, timeout=5)
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('PRAGMA synchronous=FULL')
    db.executescript('''CREATE TABLE IF NOT EXISTS authority(actor TEXT PRIMARY KEY, epoch INTEGER, owner TEXT, version INTEGER, digest TEXT);
    CREATE TABLE IF NOT EXISTS authority_scope(singleton INTEGER PRIMARY KEY CHECK(singleton=1), scope TEXT NOT NULL);''')
    return db


def publish(db, raw, keys, scope, expected, fault=False):
    """DB belongs to exactly one configured scope. expected is prior row or None."""
    try:
        actor, epoch, owner, version, checksum = verify(raw, keys, scope)
    except ValueError:
        return 'invalid'
    candidate = (epoch, owner, version, checksum)
    db.execute('BEGIN IMMEDIATE')
    try:
        configured = db.execute('SELECT scope FROM authority_scope WHERE singleton=1').fetchone()
        prior = db.execute('SELECT epoch,owner,version,digest FROM authority WHERE actor=?', (actor,)).fetchone()
        if configured is None or configured != (scope,):
            result = 'scope-mismatch'
        elif prior == candidate:
            result = 'duplicate'
        elif prior != expected:
            result = 'cas-conflict'
        elif prior and (epoch < prior[0] or version < prior[2] or (epoch == prior[0] and owner != prior[1]) or (epoch == prior[0] and version == prior[2])):
            result = 'rollback-or-equivocation'
        else:
            db.execute('INSERT INTO authority VALUES(?,?,?,?,?) ON CONFLICT(actor) DO UPDATE SET epoch=excluded.epoch,owner=excluded.owner,version=excluded.version,digest=excluded.digest', (actor, *candidate))
            if fault:
                raise RuntimeError('injected before commit')
            result = 'published'
        db.execute('COMMIT')
        return result
    except BaseException:
        if db.in_transaction:
            db.execute('ROLLBACK')
        raise


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'db'
        self.a, self.b = connect(self.path), connect(self.path)
        self.addCleanup(self.a.close)
        self.addCleanup(self.b.close)
        self.a.execute("INSERT INTO authority_scope VALUES(1,'cluster-tenant-incarnation')")
        self.scope = 'cluster-tenant-incarnation'
        self.keys = {'test-key': b'a'*32}
        self.first = (1, 'p', 1, '1'*64)

    def signed(self, row, **kw):
        args = dict(key=self.keys['test-key'], key_id='test-key', scope=self.scope, actor='actor', epoch=row[0], owner=row[1], version=row[2], checksum=row[3])
        args.update(kw)
        return sign(**args)

    def state(self):
        return self.b.execute('SELECT epoch,owner,version,digest FROM authority WHERE actor=?', ('actor',)).fetchone()

    def test_replay_and_cas(self):
        self.assertEqual(publish(self.a,self.signed(self.first),self.keys,self.scope,None),'published')
        self.assertEqual(publish(self.b,self.signed(self.first),self.keys,self.scope,None),'duplicate')
        second = (2,'b',2,'2'*64)
        self.assertEqual(publish(self.b,self.signed(second),self.keys,self.scope,None),'cas-conflict')
        self.assertEqual(publish(self.b,self.signed(second),self.keys,self.scope,self.first),'published')
        self.assertEqual(publish(self.a,self.signed(self.first),self.keys,self.scope,second),'rollback-or-equivocation')
        self.assertEqual(self.state(),second)

    def test_signed_but_unsafe_transitions(self):
        publish(self.a,self.signed(self.first),self.keys,self.scope,None)
        for bad in [(1,'b',2,'2'*64),(1,'p',1,'2'*64),(2,'b',0,'2'*64)]:
            self.assertEqual(publish(self.b,self.signed(bad),self.keys,self.scope,self.first),'rollback-or-equivocation')
        self.assertEqual(self.state(),self.first)

    def test_wrong_key_scope_and_malformed(self):
        valid = self.signed(self.first)
        for bad in [self.signed(self.first,key=b'b'*32), self.signed(self.first,key_id='retired'), self.signed(self.first,scope='other'), self.signed(self.first,epoch=True), self.signed(self.first,version=65), valid+b' ', b'['*2000+b']'*2000, b' '*4097]:
            self.assertEqual(publish(self.a,bad,self.keys,self.scope,None),'invalid')
        self.assertEqual(publish(self.a,self.signed(self.first,scope='other'),self.keys,'other',None),'scope-mismatch')
        self.assertIsNone(self.state())

    def test_atomicity(self):
        publish(self.a,self.signed(self.first),self.keys,self.scope,None)
        second = (2,'b',2,'2'*64)
        with self.assertRaises(RuntimeError):
            publish(self.a,self.signed(second),self.keys,self.scope,self.first,True)
        self.assertEqual(self.state(),self.first)
        self.assertEqual(publish(self.b,self.signed(second),self.keys,self.scope,self.first),'published')
        c = connect(self.path)
        try:
            self.assertEqual(publish(c,self.signed(second),self.keys,self.scope,self.first),'duplicate')
        finally:
            c.close()


if __name__ == '__main__':
    unittest.main(verbosity=2)
