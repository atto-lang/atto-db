"""Strict local activation with a full-prefix majority; no network consensus."""
import tempfile
import unittest
from pathlib import Path
from nonstop_freshness import cast, certificate, configure, local_rows, validate
from nonstop_log import ZERO, activate as legacy, append, commit, connect, entry, tx, protocol_allows
from nonstop_voter import MEMBERS, connect as voter_connect, vote


def enable(db):
    def body():
        existing = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='fresh_activation'").fetchone()
        configure(db)
        db.execute('CREATE TABLE IF NOT EXISTS fresh_activation(id INTEGER PRIMARY KEY CHECK(id=1), term INTEGER NOT NULL, candidate TEXT NOT NULL, length INTEGER NOT NULL, tip TEXT NOT NULL)')
        if not existing:
            db.execute("UPDATE meta SET leader=''")
    tx(db, body)


def activate(db, keys, scope, term, candidate, rows, votes, fault=False):
    try:
        if type(rows) not in (list, tuple) or len(rows) > 64:
            return 'invalid'
        rows = tuple(tuple(r) for r in rows)
        tip = validate(scope, term, candidate, rows)
        if not certificate(keys, scope, term, candidate, rows, votes):
            return 'invalid'
    except (ValueError, TypeError):
        return 'invalid'
    ballot = (term, candidate, *tip)
    def body():
        if not protocol_allows(db,term,keys=keys):
            return 'stale-protocol'
        s, member, current, leader, committed = db.execute('SELECT scope,member,term,leader,committed FROM meta').fetchone()
        if s != scope or term < current:
            return 'stale'
        prior = db.execute('SELECT term,candidate,length,tip FROM fresh_activation').fetchone()
        if term == current and leader:
            return 'duplicate' if leader == candidate and prior == ballot else 'conflict'
        local_vote = db.execute('SELECT term,candidate,length,tip FROM fresh_vote').fetchone()
        if local_vote and (local_vote[0] > term or (local_vote[0] == term and local_vote != ballot)):
            return 'conflict'
        # No remote claim can substitute for the exact persisted local history.
        if tuple(local_rows(db)) != rows or not 0 <= committed <= len(rows):
            return 'missing-history'
        db.execute('INSERT OR REPLACE INTO fresh_activation VALUES(1,?,?,?,?)', ballot)
        if fault:
            raise RuntimeError('before publication')
        db.execute('UPDATE meta SET term=?,leader=?', (term,candidate))
        return 'activated'
    return tx(db, body)


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name); self.scope = 'actor:inc1'
        self.keys = {v: bytes([i+1])*32 for i,v in enumerate(MEMBERS)}
        self.dbs = {v: connect(self.path/v,self.scope,v) for v in MEMBERS}
        for db in self.dbs.values():
            self.addCleanup(db.close); enable(db)
    def ballot(self, term, owner, rows, voters=('a','b')):
        return [cast(self.dbs[v],self.keys[v],self.scope,v,term,owner,rows) for v in voters]
    def activate(self, member, term, owner, rows, votes, fault=False):
        return activate(self.dbs[member],self.keys,self.scope,term,owner,rows,votes,fault)
    def test_legacy_bypass_and_minority(self):
        old=[]
        for v in ('a','b'):
            db=voter_connect(self.path/('vote-'+v),self.scope,v)
            try: old.append(vote(db,self.scope,v,self.keys[v],1,'a'))
            finally: db.close()
        self.assertEqual(legacy(self.dbs['a'],self.keys,self.scope,1,'a',old),'fresh-certificate-required')
        votes=self.ballot(1,'a',[])
        self.assertEqual(self.activate('a',1,'a',[],votes[:1]),'invalid')
        self.assertEqual(self.activate('a',1,'a',[],votes),'activated')
        self.assertEqual(self.activate('a',1,'a',[],votes),'duplicate')
    def test_fresh_failover(self):
        votes=self.ballot(1,'a',[])
        for v in MEMBERS: self.assertEqual(self.activate(v,1,'a',[],votes),'activated')
        d=entry(self.scope,1,'a',1,ZERO,'x'); rows=[(1,1,'a',ZERO,'x',d)]
        acks=[append(self.dbs[v],self.keys[v],self.scope,v,1,'a',1,ZERO,'x') for v in ('a','b')]
        self.assertEqual(commit(self.dbs['a'],self.keys,self.scope,1,'a',1,d,acks),'committed')
        second=self.ballot(2,'b',rows)
        self.assertIsNone(append(self.dbs['a'],self.keys['a'],self.scope,'a',1,'a',2,d,'y'))
        self.assertEqual(self.activate('c',2,'b',rows,second),'missing-history')
        for v in ('a','b'): self.assertEqual(self.activate(v,2,'b',rows,second),'activated')
        self.assertEqual(self.activate('a',1,'a',[],votes),'stale')
        self.assertEqual(self.dbs['a'].execute('SELECT committed FROM meta').fetchone(),(1,))
    def test_transaction_and_restart(self):
        votes=self.ballot(1,'a',[])
        with self.assertRaises(RuntimeError): self.activate('a',1,'a',[],votes,True)
        self.assertEqual(self.dbs['a'].execute('SELECT count(*) FROM fresh_activation').fetchone(),(0,))
        self.assertEqual(self.dbs['a'].execute('SELECT term,leader FROM meta').fetchone(),(1,''))
        self.assertEqual(self.activate('a',1,'a',[],votes),'activated')
        db=connect(self.path/'a',self.scope,'a')
        try:
            enable(db)
            self.assertEqual(activate(db,self.keys,self.scope,1,'a',[],votes),'duplicate')
        finally: db.close()

if __name__=='__main__': unittest.main(verbosity=2)
