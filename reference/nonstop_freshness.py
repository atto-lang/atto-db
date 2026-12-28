"""Conservative full-prefix election gate, candidate self-attestation; not Raft or remote hardware proof."""
import hashlib
import hmac
import tempfile
import unittest
from pathlib import Path
from nonstop_log import ZERO, canonical, connect, entry, tx, protocol_allows
from nonstop_voter import MAX, MEMBERS

LIMIT = 64
DOMAIN = b'atto/nonstop/fresh-vote/v2\x00'


def validate(scope, term, candidate, rows):
    if type(term) is not int or not 1 <= term <= MAX or candidate not in MEMBERS or type(rows) not in (list, tuple) or len(rows) > LIMIT:
        raise ValueError('ballot')
    parent, last_term = ZERO, 0
    for i, row in enumerate(rows, 1):
        if type(row) not in (list, tuple) or len(row) != 6:
            raise ValueError('row')
        index, t, leader, prev, command, checksum = row
        if type(index) is not int or index != i or type(t) is not int or not last_term <= t < term or prev != parent or checksum != entry(scope,t,leader,index,prev,command):
            raise ValueError('chain')
        parent, last_term = checksum, t
    return len(rows), parent


def sign(key, voter, scope, term, candidate, tip):
    return hmac.new(key, DOMAIN + canonical([voter,scope,term,candidate,*tip]), hashlib.sha256).hexdigest()


def local_rows(db):
    return db.execute('SELECT idx,term,leader,parent,command,digest FROM log ORDER BY idx LIMIT ?', (LIMIT+1,)).fetchall()


def configure(db):
    db.execute('CREATE TABLE IF NOT EXISTS fresh_vote(id INTEGER PRIMARY KEY CHECK(id=1), term INTEGER NOT NULL, candidate TEXT NOT NULL, length INTEGER NOT NULL, tip TEXT NOT NULL)')


def cast(db, key, scope, voter, term, candidate, rows, fault=False):
    if voter not in MEMBERS or type(key) is not bytes or len(key) < 32:
        return None
    try:
        if type(rows) not in (list, tuple) or len(rows) > LIMIT:
            return None
        candidate_rows = [tuple(r) for r in rows]
        tip = validate(scope,term,candidate,candidate_rows)
    except (ValueError, TypeError):
        return None
    def body():
        if not protocol_allows(db,term,key=key):
            return False
        s,v,current,leader,committed = db.execute('SELECT scope,member,term,leader,committed FROM meta').fetchone()
        prior = db.execute('SELECT term,candidate,length,tip FROM fresh_vote').fetchone()
        own = local_rows(db)
        ballot = (term,candidate,*tip)
        if (s,v) != (scope,voter) or term < current or not 0 <= committed <= len(own) <= LIMIT or own != candidate_rows[:len(own)]:
            return False
        if voter == candidate and own != candidate_rows:
            return False
        if prior and (term < prior[0] or (term == prior[0] and prior != ballot)):
            return False
        if term == current and prior != ballot:
            return False
        db.execute('INSERT OR REPLACE INTO fresh_vote VALUES(1,?,?,?,?)',ballot)
        if term > current:
            db.execute("UPDATE meta SET term=?,leader=''",(term,))
        if fault:
            raise RuntimeError('before vote commit')
        return True
    return (voter,sign(key,voter,scope,term,candidate,tip)) if tx(db,body) else None


def certificate(keys, scope, term, candidate, rows, votes):
    try:
        tip = validate(scope,term,candidate,rows)
        if set(keys) != set(MEMBERS) or any(type(k) is not bytes or len(k)<32 for k in keys.values()) or len(set(keys.values())) != 3 or type(votes) not in (list,tuple) or not 2 <= len(votes) <= 3:
            return False
        seen = set()
        for voter,tag in votes:
            if voter not in MEMBERS or voter in seen or type(tag) is not str or not tag.isascii() or len(tag)!=64 or not hmac.compare_digest(tag,sign(keys[voter],voter,scope,term,candidate,tip)):
                return False
            seen.add(voter)
        return candidate in seen
    except (ValueError, TypeError):
        return False


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name); self.scope='scope'; self.key=b'a'*32
        self.db=connect(self.path/'a',self.scope,'a'); self.addCleanup(self.db.close)
        configure(self.db)
        self.db.execute("UPDATE meta SET term=1,leader='a',committed=1")
        d=entry(self.scope,1,'a',1,ZERO,'x'); self.rows=[(1,1,'a',ZERO,'x',d)]
        self.db.execute('INSERT INTO log VALUES(?,?,?,?,?,?)',self.rows[0])
    def cast(self,rows,term=2,candidate='b',fault=False):
        return cast(self.db,self.key,self.scope,'a',term,candidate,rows,fault)
    def test_stale_conflict_and_extension(self):
        self.assertIsNone(self.cast([]))
        other=entry(self.scope,1,'a',1,ZERO,'y')
        self.assertIsNone(self.cast([(1,1,'a',ZERO,'y',other)]))
        d=self.rows[0][-1]; e=entry(self.scope,1,'a',2,d,'z')
        self.assertIsNotNone(self.cast(self.rows+[(2,1,'a',d,'z',e)]))
        self.assertEqual(self.db.execute('SELECT term,leader FROM meta').fetchone(),(2,''))
    def test_vote_binding_and_restart(self):
        receipt=self.cast(self.rows); self.assertIsNotNone(receipt)
        self.assertIsNone(self.cast(self.rows,candidate='c'))
        d=self.rows[0][-1]; e=entry(self.scope,1,'a',2,d,'z')
        self.assertIsNone(self.cast(self.rows+[(2,1,'a',d,'z',e)]))
        db=connect(self.path/'a',self.scope,'a')
        try: self.assertEqual(cast(db,self.key,self.scope,'a',2,'b',self.rows),receipt)
        finally: db.close()
    def test_fault_atomicity(self):
        with self.assertRaises(RuntimeError): self.cast(self.rows,fault=True)
        self.assertEqual(self.db.execute('SELECT term,leader FROM meta').fetchone(),(1,'a'))
        self.assertEqual(self.db.execute('SELECT count(*) FROM fresh_vote').fetchone(),(0,))
        self.assertIsNotNone(self.cast(self.rows,candidate='c'))
    def test_candidate_must_persist_exact_history(self):
        candidate = connect(self.path/'b',self.scope,'b')
        self.addCleanup(candidate.close)
        configure(candidate)
        keys={v:bytes([i+1])*32 for i,v in enumerate(MEMBERS)}
        a=cast(self.db,keys['a'],self.scope,'a',2,'b',self.rows)
        self.assertIsNotNone(a)
        self.assertIsNone(cast(candidate,keys['b'],self.scope,'b',2,'b',self.rows))
        self.assertEqual(candidate.execute('SELECT term FROM meta').fetchone(),(0,))
        candidate.execute('INSERT INTO log VALUES(?,?,?,?,?,?)',self.rows[0])
        b=cast(candidate,keys['b'],self.scope,'b',2,'b',self.rows)
        self.assertTrue(certificate(keys,self.scope,2,'b',self.rows,[a,b]))
        tip=validate(self.scope,2,'b',self.rows)
        c=('c',sign(keys['c'],'c',self.scope,2,'b',tip))
        self.assertFalse(certificate(keys,self.scope,2,'b',self.rows,[a,c]))
        old=[(v,hmac.new(keys[v],b'atto/nonstop/fresh-vote/v1\x00'+canonical([v,self.scope,2,'b',*tip]),hashlib.sha256).hexdigest()) for v in ('a','b')]
        self.assertFalse(certificate(keys,self.scope,2,'b',self.rows,old))
        candidate.close()
        reopened=connect(self.path/'b',self.scope,'b')
        try: self.assertEqual(cast(reopened,keys['b'],self.scope,'b',2,'b',self.rows),b)
        finally: reopened.close()

    def test_malformed_and_certificate(self):
        for bad in ([self.rows[0]]*65, [(True,*self.rows[0][1:])], [(*self.rows[0][:-1],ZERO)]): self.assertIsNone(self.cast(bad))
        keys={v:bytes([i+1])*32 for i,v in enumerate(MEMBERS)}
        tip=validate(self.scope,2,'b',self.rows)
        records=[(v,sign(keys[v],v,self.scope,2,'b',tip)) for v in ('a','b')]
        self.assertTrue(certificate(keys,self.scope,2,'b',self.rows,records))
        self.assertFalse(certificate(keys,self.scope,2,'b',[],records))
        self.assertFalse(certificate(keys,self.scope,2,'b',self.rows,[records[0]]*2))


if __name__=='__main__': unittest.main(verbosity=2)
