"""Election certificate -> local storage fence. Not replicated commit or Raft.
Trusted service owns keys and SQLite handles; scope is the canonical actor/incarnation ID.
"""
import tempfile
import unittest
from pathlib import Path
from nonstop_fenced_store import MAX, apply, connect, tx
from nonstop_voter import MEMBERS, certificate, connect as voter_connect, vote


def provision(db, scope):
    db.execute('CREATE TABLE IF NOT EXISTS election(actor TEXT PRIMARY KEY, term INTEGER NOT NULL)')
    def init():
        db.execute('INSERT INTO actor VALUES(?,0,?,0,0)', (scope, ''))
        db.execute('INSERT INTO election VALUES(?,0)', (scope,))
    tx(db, init)


def activate(db, keys, scope, expected_term, expected_epoch, term, candidate, votes, fault=False):
    if any(type(x) is not int or not 0 <= x <= MAX for x in (expected_term, expected_epoch, term)) or term == 0:
        return 'invalid'
    try:
        if not certificate(keys, scope, term, candidate, votes):
            return 'invalid'
    except (ValueError, TypeError):
        return 'invalid'
    def body():
        row = db.execute('SELECT e.term,a.epoch,a.owner FROM election e JOIN actor a ON e.actor=a.id WHERE a.id=?', (scope,)).fetchone()
        if row is None:
            return 'unknown'
        old_term, epoch, owner = row
        if term == old_term and candidate == owner:
            return 'duplicate'
        if term <= old_term or (old_term, epoch) != (expected_term, expected_epoch):
            return 'stale'
        if epoch == MAX:
            return 'exhausted'
        db.execute('UPDATE election SET term=? WHERE actor=?', (term, scope))
        if fault:
            raise RuntimeError('injected between term and fence')
        db.execute('UPDATE actor SET epoch=epoch+1,owner=? WHERE id=?', (candidate, scope))
        return 'activated'
    return tx(db, body)


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.db = connect(self.path/'actor')
        self.addCleanup(self.db.close)
        self.scope = 'cluster:tenant:actor:inc1'
        self.keys = {v: bytes([i+1])*32 for i,v in enumerate(MEMBERS)}
        provision(self.db,self.scope)

    def cert(self, term, candidate, members=('a','b'), scope=None):
        scope = self.scope if scope is None else scope
        out = []
        for voter in members:
            db = voter_connect(self.path/(scope.replace(':','_')+'-'+voter),scope,voter)
            try:
                out.append(vote(db,scope,voter,self.keys[voter],term,candidate))
            finally:
                db.close()
        return out

    def activate(self, old_term, epoch, term, owner, votes, fault=False):
        return activate(self.db,self.keys,self.scope,old_term,epoch,term,owner,votes,fault)

    def test_certificate_and_scope(self):
        votes = self.cert(1,'a')
        for bad in (votes[:1], [votes[0]]*2, self.cert(1,'a',scope='other')):
            self.assertEqual(self.activate(0,0,1,'a',bad),'invalid')
        self.assertEqual(apply(self.db,self.scope,1,'a','x',1),('stale',))
        self.assertEqual(self.activate(0,0,1,'a',votes),'activated')
        self.assertEqual(self.activate(0,0,1,'a',votes),'duplicate')

    def test_fence_across_terms(self):
        old = self.cert(1,'a')
        self.assertEqual(self.activate(0,0,1,'a',old),'activated')
        self.assertEqual(apply(self.db,self.scope,1,'a','x',1),('committed',1,1))
        new = self.cert(7,'b',('b','c'))
        self.assertEqual(self.activate(0,0,7,'b',new),'stale')
        self.assertEqual(self.activate(1,1,7,'b',new),'activated')
        self.assertEqual(self.activate(7,2,1,'a',old),'stale')
        self.assertEqual(apply(self.db,self.scope,1,'a','y',1),('stale',))
        self.assertEqual(apply(self.db,self.scope,7,'b','y',1),('stale',))
        self.assertEqual(apply(self.db,self.scope,2,'b','x',1),('duplicate',1,1))
        self.assertEqual(apply(self.db,self.scope,2,'b','y',1),('committed',2,2))
        self.assertEqual(self.db.execute('SELECT count(*) FROM outbox').fetchone(),(2,))

    def test_atomic_rollback_and_reopen(self):
        votes = self.cert(1,'a')
        with self.assertRaises(RuntimeError):
            self.activate(0,0,1,'a',votes,True)
        db = connect(self.path/'actor')
        try:
            self.assertEqual(db.execute('SELECT term FROM election').fetchone(),(0,))
            self.assertEqual(db.execute('SELECT epoch,owner FROM actor').fetchone(),(0,''))
            self.assertEqual(activate(db,self.keys,self.scope,0,0,1,'a',votes),'activated')
            self.assertEqual(self.activate(0,0,1,'a',votes),'duplicate')
        finally:
            db.close()

    def test_epoch_exhaustion(self):
        self.db.execute('UPDATE actor SET epoch=?',(MAX,))
        self.assertEqual(self.activate(0,MAX,1,'a',self.cert(1,'a')),'exhausted')
        self.assertEqual(self.db.execute('SELECT term FROM election').fetchone(),(0,))


if __name__ == '__main__':
    unittest.main(verbosity=2)
