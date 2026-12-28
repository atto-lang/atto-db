"""Fixed-membership append-only replica reference; no network or Raft repair/liveness."""
import hashlib
import hmac
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from nonstop_voter import MEMBERS, MAX, certificate, connect as voter_connect, vote

ZERO = '0'*64
DOMAIN = b'atto/nonstop/log-ack/v1\x00'


def canonical(fields):
    return json.dumps(fields, ensure_ascii=True, separators=(',', ':')).encode('ascii')


def entry(scope, term, leader, index, parent, command):
    if type(scope) is not str or not 1 <= len(scope) <= 128 or type(term) is not int or not 1 <= term <= MAX or leader not in MEMBERS or type(index) is not int or not 1 <= index <= MAX or type(parent) is not str or len(parent) != 64 or any(c not in '0123456789abcdef' for c in parent) or type(command) is not str or not 1 <= len(command) <= 256:
        raise ValueError('entry')
    return hashlib.sha256(canonical([scope,term,leader,index,parent,command])).hexdigest()


def ack(key, member, scope, term, leader, index, checksum):
    return hmac.new(key, DOMAIN+canonical([member,scope,term,leader,index,checksum]), hashlib.sha256).hexdigest()


def quorum(keys, scope, term, leader, index, checksum, records):
    if set(keys) != set(MEMBERS) or any(type(k) is not bytes or len(k)<32 for k in keys.values()) or len(set(keys.values())) != 3 or type(records) not in (list,tuple) or not 2 <= len(records) <= 3:
        return False
    seen=set()
    for r in records:
        if type(r) not in (tuple,list) or len(r)!=2:
            return False
        member,signature=r
        if type(member) is not str or member not in MEMBERS or member in seen or type(signature) is not str or len(signature)!=64 or not signature.isascii() or not hmac.compare_digest(signature,ack(keys[member],member,scope,term,leader,index,checksum)):
            return False
        seen.add(member)
    return True


def connect(path, scope, member):
    if member not in MEMBERS:
        raise ValueError('member')
    db=sqlite3.connect(path,isolation_level=None,timeout=5)
    try:
        db.execute('PRAGMA journal_mode=WAL')
        db.execute('PRAGMA synchronous=FULL')
        db.executescript('''CREATE TABLE IF NOT EXISTS meta(id INTEGER PRIMARY KEY CHECK(id=1),scope TEXT NOT NULL,member TEXT NOT NULL,term INTEGER NOT NULL,leader TEXT NOT NULL,committed INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS log(idx INTEGER PRIMARY KEY,term INTEGER NOT NULL,leader TEXT NOT NULL,parent TEXT NOT NULL,command TEXT NOT NULL,digest TEXT NOT NULL);''')
        db.execute('INSERT OR IGNORE INTO meta VALUES(1,?,?,0,?,0)',(scope,member,''))
        if db.execute('SELECT scope,member FROM meta').fetchone()!=(scope,member):
            raise ValueError('store identity')
        return db
    except BaseException:
        db.close(); raise


def tx(db, fn):
    db.execute('BEGIN IMMEDIATE')
    try:
        result=fn(); db.execute('COMMIT'); return result
    except BaseException:
        if db.in_transaction: db.execute('ROLLBACK')
        raise


def release_seal(key, member, scope, plan, floor, receipt):
    return hmac.new(key, b'atto/nonstop/upgrade-release/v1\x00'+canonical([member,scope,plan,floor,receipt]), hashlib.sha256).hexdigest()


def protocol_allows(db, term, key=None, keys=None):
    barrier_exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='upgrade_barrier'").fetchone()
    receipt_exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='upgrade_receipt'").fetchone()
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='protocol_upgrade'").fetchone():
        return not (barrier_exists or receipt_exists)  # legacy reference until explicit offline migration
    policy = db.execute('SELECT version,min_term FROM protocol_upgrade WHERE id=1').fetchone()
    if not (policy and policy[0] == 2 and type(policy[1]) is int and 1 <= policy[1] <= MAX and term >= policy[1]):
        return False
    if barrier_exists or receipt_exists:
        if not (barrier_exists and receipt_exists): return False
        barrier = db.execute('SELECT plan,floor,released FROM upgrade_barrier WHERE id=1').fetchone()
        row = db.execute('SELECT receipt,seal FROM upgrade_receipt WHERE id=1').fetchone()
        scope, member = db.execute('SELECT scope,member FROM meta').fetchone()
        local = keys.get(member) if keys is not None else key
        if not barrier or barrier[1:] != (policy[1],1) or not row or type(local) is not bytes or len(local)<32:
            return False
        receipt, seal = row
        if type(receipt) is not str or len(receipt)>512 or type(seal) is not str or not seal.isascii() or len(seal)!=64:
            return False
        return hmac.compare_digest(seal,release_seal(local,member,scope,barrier[0],barrier[1],receipt))
    return True


def activate(db, keys, scope, term, leader, votes):
    if not certificate(keys,scope,term,leader,votes): return 'invalid'
    def body():
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='fresh_vote'").fetchone():
            return 'fresh-certificate-required'
        row=db.execute('SELECT scope,term,leader FROM meta').fetchone()
        if row[0]!=scope or term<row[1] or (term==row[1] and leader!=row[2]): return 'stale'
        if term==row[1]: return 'duplicate'
        db.execute('UPDATE meta SET term=?,leader=?',(term,leader)); return 'activated'
    return tx(db,body)


def append(db, key, scope, member, term, leader, index, parent, command, fault=False):
    checksum=entry(scope,term,leader,index,parent,command)
    if type(key) is not bytes or len(key)<32: raise ValueError('key')
    def body():
        if not protocol_allows(db,term,key=key): return None
        if db.execute('SELECT scope,member,term,leader FROM meta').fetchone()!=(scope,member,term,leader): return None
        existing=db.execute('SELECT term,leader,parent,command,digest FROM log WHERE idx=?',(index,)).fetchone()
        if existing:
            return checksum if existing==(term,leader,parent,command,checksum) else None
        last=db.execute('SELECT idx,digest FROM log ORDER BY idx DESC LIMIT 1').fetchone() or (0,ZERO)
        if (index-1,parent)!=last: return None
        db.execute('INSERT INTO log VALUES(?,?,?,?,?,?)',(index,term,leader,parent,command,checksum))
        if fault: raise RuntimeError('before durable append')
        return checksum
    result=tx(db,body)
    return (member,ack(key,member,scope,term,leader,index,result)) if result is not None else None


def commit(db, keys, scope, term, leader, index, checksum, records, fault=False):
    if type(index) is not int or not 1 <= index <= MAX or type(term) is not int or not 1 <= term <= MAX or leader not in MEMBERS or type(checksum) is not str or len(checksum)!=64 or not quorum(keys,scope,term,leader,index,checksum,records): return 'invalid'
    def body():
        if not protocol_allows(db,term,keys=keys): return 'stale-protocol'
        actual_scope,t,l,committed=db.execute('SELECT scope,term,leader,committed FROM meta').fetchone()
        if (actual_scope,t,l)!=(scope,term,leader): return 'stale'
        row=db.execute('SELECT term,leader,digest FROM log WHERE idx=?',(index,)).fetchone()
        if row!=(term,leader,checksum): return 'missing-or-conflict'
        if index<=committed: return 'duplicate'
        if index!=committed+1: return 'gap'
        db.execute('UPDATE meta SET committed=?',(index,))
        if fault: raise RuntimeError('before durable commit')
        return 'committed'
    return tx(db,body)


class Tests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.path=Path(temp.name); self.scope='cluster:actor:inc1'
        self.keys={v:bytes([i+1])*32 for i,v in enumerate(MEMBERS)}
        self.db={v:connect(self.path/('log-'+v),self.scope,v) for v in MEMBERS}
        for db in self.db.values(): self.addCleanup(db.close)
        self.elect(1,'a')
    def elect(self,term,leader):
        votes=[]
        for member in MEMBERS[:2]:
            db=voter_connect(self.path/('vote-'+member),self.scope,member)
            try: votes.append(vote(db,self.scope,member,self.keys[member],term,leader))
            finally: db.close()
        for db in self.db.values(): self.assertEqual(activate(db,self.keys,self.scope,term,leader,votes),'activated')
    def append(self,member,index=1,parent=ZERO,cmd='x',term=1,leader='a',fault=False):
        return append(self.db[member],self.keys[member],self.scope,member,term,leader,index,parent,cmd,fault)
    def test_majority_and_restart(self):
        records=[self.append(v) for v in ('a','b')]; checksum=entry(self.scope,1,'a',1,ZERO,'x')
        for bad in (records[:1],records[:1]*2,[records[0],('b','0'*64)]): self.assertEqual(commit(self.db['a'],self.keys,self.scope,1,'a',1,checksum,bad),'invalid')
        self.assertEqual(commit(self.db['c'],self.keys,self.scope,1,'a',1,checksum,records),'missing-or-conflict')
        self.assertEqual(commit(self.db['a'],self.keys,self.scope,1,'a',1,checksum,records),'committed')
        db=connect(self.path/'log-a',self.scope,'a')
        try: self.assertEqual(commit(db,self.keys,self.scope,1,'a',1,checksum,records),'duplicate')
        finally: db.close()
    def test_prefix_gap_conflict(self):
        first=entry(self.scope,1,'a',1,ZERO,'x'); self.assertIsNone(self.append('a',2,first))
        self.append('a'); self.assertIsNone(self.append('a',cmd='changed')); self.assertIsNone(self.append('a',2,ZERO))
        self.append('b'); records=[self.append(v,2,first,'y') for v in ('a','b')]
        second=entry(self.scope,1,'a',2,first,'y')
        self.assertEqual(commit(self.db['a'],self.keys,self.scope,1,'a',2,second,records),'gap')
    def test_faults(self):
        with self.assertRaises(RuntimeError): self.append('a',fault=True)
        self.assertEqual(self.db['a'].execute('SELECT count(*) FROM log').fetchone(),(0,))
        records=[self.append(v) for v in ('a','b')]; checksum=entry(self.scope,1,'a',1,ZERO,'x')
        with self.assertRaises(RuntimeError): commit(self.db['a'],self.keys,self.scope,1,'a',1,checksum,records,True)
        self.assertEqual(self.db['a'].execute('SELECT committed FROM meta').fetchone(),(0,))
    def test_stale_term(self):
        records=[self.append(v) for v in ('a','b')]; checksum=entry(self.scope,1,'a',1,ZERO,'x')
        self.elect(2,'b')
        self.assertIsNone(self.append('a',2,checksum))
        self.assertEqual(commit(self.db['a'],self.keys,self.scope,1,'a',1,checksum,records),'stale')
        self.assertIsNone(self.append('a',cmd='replacement',term=2,leader='b'))
    def test_scope_and_digest(self):
        records=[self.append(v) for v in ('a','b')]; checksum=entry(self.scope,1,'a',1,ZERO,'x')
        self.assertEqual(commit(self.db['a'],self.keys,'other',1,'a',1,checksum,records),'invalid')
        self.assertEqual(commit(self.db['a'],self.keys,self.scope,1,'a',1,ZERO,records),'invalid')
        with self.assertRaises(ValueError): connect(self.path/'log-a','other','a')

if __name__=='__main__': unittest.main(verbosity=2)
