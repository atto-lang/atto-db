"""Offline v1-to-v2 upgrade of a local replica. Old binaries must be stopped.
No mixed-binary rolling upgrade, network barrier, or hardware durability claim.
"""
import re
import tempfile
import unittest
from pathlib import Path
from nonstop_log import ZERO, connect, entry, append, tx, ack, commit
from nonstop_freshness import configure, cast, local_rows, validate
from nonstop_fresh_activation import activate
from nonstop_voter import MAX, MEMBERS


def migrate(db, scope, member, expected_term, fault=False, *, plan=None, target=None):
    if (plan is None) != (target is None) or (plan is not None and (type(plan) is not str or not re.fullmatch(r'[0-9a-f]{32}',plan) or type(target) is not int or not 1 <= target <= MAX)):
        return 'invalid-plan'
    if type(expected_term) is not int or not 0 <= expected_term <= MAX or member not in MEMBERS:
        return 'invalid'
    def body():
        row = db.execute('SELECT scope,member,term,leader,committed FROM meta').fetchone()
        if row is None or row[:2] != (scope,member):
            return 'wrong-store'
        _,_,current,_,committed = row
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='protocol_upgrade'").fetchone():
            policy=db.execute('SELECT version,min_term FROM protocol_upgrade WHERE id=1').fetchone()
            exists=db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='upgrade_barrier'").fetchone()
            barrier=db.execute('SELECT plan,floor FROM upgrade_barrier WHERE id=1').fetchone() if exists else None
            if (exists and barrier!=(plan,target)) or (not exists and plan is not None): return 'plan-conflict'
            return 'duplicate' if policy and policy[0]==2 and 1<=policy[1]<=MAX and current>=policy[1]-1 else 'invalid-policy'
        if current != expected_term:
            return 'stale'
        db.execute('CREATE TABLE protocol_upgrade(id INTEGER PRIMARY KEY CHECK(id=1),version INTEGER NOT NULL,min_term INTEGER NOT NULL)')
        configure(db)
        db.execute('CREATE TABLE IF NOT EXISTS fresh_activation(id INTEGER PRIMARY KEY CHECK(id=1),term INTEGER NOT NULL,candidate TEXT NOT NULL,length INTEGER NOT NULL,tip TEXT NOT NULL)')
        histories=local_rows(db)
        floor=max([current]+[r[0] for t in ('fresh_vote','fresh_activation') for r in db.execute('SELECT term FROM '+t)]+[r[1] for r in histories])
        # Raise to roll back even DDL on invalid pre-upgrade metadata.
        if floor>=MAX: raise ValueError('term exhausted')
        if not 0<=committed<=len(histories): raise ValueError('bad watermark')
        if target is not None and target<=floor: raise ValueError('unsafe target')
        minimum=target if target is not None else floor+1
        validate(scope,minimum,member,histories)
        db.execute('DELETE FROM fresh_vote')
        db.execute('DELETE FROM fresh_activation')
        db.execute("UPDATE meta SET term=?,leader=''",(minimum-1,))
        if fault: raise RuntimeError('before policy publication')
        db.execute('INSERT INTO protocol_upgrade VALUES(1,2,?)',(minimum,))
        if plan is not None:
            db.execute('CREATE TABLE upgrade_barrier(id INTEGER PRIMARY KEY CHECK(id=1),plan TEXT NOT NULL,floor INTEGER NOT NULL,released INTEGER NOT NULL CHECK(released IN (0,1)))')
            db.execute('INSERT INTO upgrade_barrier VALUES(1,?,?,0)',(plan,minimum))
            db.execute('CREATE TABLE upgrade_receipt(id INTEGER PRIMARY KEY CHECK(id=1),receipt TEXT NOT NULL,seal TEXT NOT NULL)')
        return 'migrated'
    try: return tx(db,body)
    except ValueError: return 'invalid-history-or-exhausted'


class Tests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name);self.scope='actor:inc1';self.keys={v:bytes([i+1])*32 for i,v in enumerate(MEMBERS)}
        self.dbs={v:connect(self.path/v,self.scope,v) for v in MEMBERS}
        d=entry(self.scope,1,'a',1,ZERO,'x');self.rows=[(1,1,'a',ZERO,'x',d)]
        for db in self.dbs.values():
            self.addCleanup(db.close);configure(db)
            db.execute("UPDATE meta SET term=1,leader='a',committed=1")
            db.execute('INSERT INTO log VALUES(?,?,?,?,?,?)',self.rows[0])
            db.execute('INSERT INTO fresh_vote VALUES(1,1,?,0,?)',('a',ZERO))
    def upgrade(self,v='a',fault=False,expected=1):
        return migrate(self.dbs[v],self.scope,v,expected,fault)
    def test_fence_and_preserve(self):
        db=self.dbs['a'];self.assertEqual(self.upgrade(),'migrated')
        self.assertEqual(db.execute('SELECT term,leader,committed FROM meta').fetchone(),(1,'',1))
        self.assertEqual(local_rows(db),self.rows)
        self.assertIsNone(append(db,self.keys['a'],self.scope,'a',1,'a',2,self.rows[0][-1],'y'))
        self.assertIsNone(cast(db,self.keys['a'],self.scope,'a',1,'a',[]))
        self.assertEqual(self.upgrade(),'duplicate')
    def test_re_election(self):
        for v in MEMBERS: self.assertEqual(self.upgrade(v),'migrated')
        votes=[cast(self.dbs[v],self.keys[v],self.scope,v,2,'b',self.rows) for v in ('a','b')]
        for v in MEMBERS: self.assertEqual(activate(self.dbs[v],self.keys,self.scope,2,'b',self.rows,votes),'activated')
        self.assertEqual(self.upgrade('a'),'duplicate')
        self.assertEqual(self.dbs['a'].execute('SELECT term,leader,committed FROM meta').fetchone(),(2,'b',1))
    def test_rollback_reopen(self):
        db=self.dbs['a']
        with self.assertRaises(RuntimeError): self.upgrade(fault=True)
        self.assertEqual(db.execute('SELECT term,leader FROM meta').fetchone(),(1,'a'))
        self.assertEqual(db.execute('SELECT count(*) FROM fresh_vote').fetchone(),(1,))
        self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='protocol_upgrade'").fetchone())
        reopened=connect(self.path/'a',self.scope,'a')
        try: self.assertEqual(migrate(reopened,self.scope,'a',1),'migrated')
        finally: reopened.close()
    def test_reject_invalid(self):
        db=self.dbs['a'];self.assertEqual(self.upgrade(expected=0),'stale')
        db.execute('UPDATE meta SET term=?',(MAX,));self.assertEqual(self.upgrade(expected=MAX),'invalid-history-or-exhausted')
        db.execute('UPDATE meta SET term=1');db.execute("UPDATE log SET digest='bad'")
        self.assertEqual(self.upgrade(),'invalid-history-or-exhausted')
        self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='protocol_upgrade'").fetchone())
    def test_empty_policy_fails_closed(self):
        db=self.dbs['a']
        db.execute('CREATE TABLE protocol_upgrade(id INTEGER PRIMARY KEY,version INTEGER,min_term INTEGER)')
        self.assertEqual(self.upgrade(),'invalid-policy')
        self.assertIsNone(append(db,self.keys['a'],self.scope,'a',1,'a',2,self.rows[0][-1],'y'))
        d=self.rows[0][-1]
        acks=[(v,ack(self.keys[v],v,self.scope,1,'a',1,d)) for v in ('a','b')]
        self.assertEqual(commit(db,self.keys,self.scope,1,'a',1,d,acks),'stale-protocol')
        self.assertIsNone(cast(db,self.keys['a'],self.scope,'a',2,'a',self.rows))
        # Even a valid certificate produced on other replicas is insufficient here.
        for v in ('b','c'): self.assertEqual(self.upgrade(v),'migrated')
        votes=[cast(self.dbs[v],self.keys[v],self.scope,v,2,'b',self.rows) for v in ('b','c')]
        self.assertEqual(activate(db,self.keys,self.scope,2,'b',self.rows,votes),'stale-protocol')

    def test_floor_includes_prior_vote(self):
        db=self.dbs['a'];db.execute('UPDATE fresh_vote SET term=7')
        self.assertEqual(self.upgrade(),'migrated')
        self.assertEqual(db.execute('SELECT version,min_term FROM protocol_upgrade').fetchone(),(2,8))
        self.assertIsNone(cast(db,self.keys['a'],self.scope,'a',7,'a',self.rows))
        self.assertIsNotNone(cast(db,self.keys['a'],self.scope,'a',8,'a',self.rows))

if __name__=='__main__': unittest.main(verbosity=2)
