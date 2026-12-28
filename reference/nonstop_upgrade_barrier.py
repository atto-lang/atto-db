"""All-member offline upgrade barrier. Old processes must be stopped externally.
Trusted coordinator supplies a unique plan per scope/incarnation, with distinct keys.
"""
import hashlib
import hmac
import re
import tempfile
import unittest
from pathlib import Path
from nonstop_log import canonical, connect, tx, append, commit, ZERO, entry, release_seal, protocol_allows
from nonstop_freshness import cast, configure, local_rows
from nonstop_fresh_activation import activate
from nonstop_protocol_upgrade import migrate
from nonstop_voter import MEMBERS, MAX

DOMAIN = b'atto/nonstop/upgrade-barrier/v1\x00'


def mac(key, member, scope, plan, floor):
    return hmac.new(key, DOMAIN+canonical([member,scope,plan,2,floor]), hashlib.sha256).hexdigest()


def valid_plan(scope, plan, floor):
    return type(scope) is str and 1 <= len(scope) <= 128 and type(plan) is str and re.fullmatch(r'[0-9a-f]{32}',plan) is not None and type(floor) is int and 1 <= floor <= MAX


def configured(db):
    return db.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name IN ('protocol_upgrade','upgrade_barrier','upgrade_receipt')").fetchone()==(3,)


def pending(db, scope, plan, floor):
    if not configured(db): return None
    meta=db.execute('SELECT scope,member,term,leader,committed FROM meta').fetchone()
    policy=db.execute('SELECT version,min_term FROM protocol_upgrade WHERE id=1').fetchone()
    barrier=db.execute('SELECT plan,floor,released FROM upgrade_barrier WHERE id=1').fetchone()
    if not meta or meta[0]!=scope or policy!=(2,floor) or barrier!=(plan,floor,0) or meta[2:4]!=(floor-1,''):
        return None
    return meta[1]


def acknowledge(db, key, scope, member, plan, floor):
    if not valid_plan(scope,plan,floor) or type(key) is not bytes or len(key)<32 or member not in MEMBERS:
        return None
    result=tx(db,lambda: pending(db,scope,plan,floor)==member)
    return (member,mac(key,member,scope,plan,floor)) if result else None


def release(db, keys, scope, plan, floor, records, fault=False):
    if not valid_plan(scope,plan,floor) or set(keys)!=set(MEMBERS) or any(type(k) is not bytes or len(k)<32 for k in keys.values()) or len(set(keys.values()))!=3 or type(records) not in (list,tuple) or len(records)!=3:
        return 'invalid'
    seen=set()
    for r in records:
        if type(r) not in (list,tuple) or len(r)!=2: return 'invalid'
        member,tag=r
        if type(member) is not str or member not in MEMBERS or member in seen or type(tag) is not str or not tag.isascii() or len(tag)!=64 or not hmac.compare_digest(tag,mac(keys[member],member,scope,plan,floor)):
            return 'invalid'
        seen.add(member)
    receipt=canonical(sorted(tuple(r) for r in records)).decode('ascii')
    def body():
        if not configured(db): return 'stale'
        if pending(db,scope,plan,floor) is None:
            existing=db.execute('SELECT plan,floor,released FROM upgrade_barrier WHERE id=1').fetchone()
            actual=db.execute('SELECT scope FROM meta').fetchone()
            policy=db.execute('SELECT version,min_term FROM protocol_upgrade WHERE id=1').fetchone()
            return 'duplicate' if existing==(plan,floor,1) and actual==(scope,) and policy==(2,floor) and protocol_allows(db,floor,keys=keys) else 'stale'
        member=db.execute('SELECT member FROM meta').fetchone()[0]
        db.execute('INSERT INTO upgrade_receipt VALUES(1,?,?)',(receipt,release_seal(keys[member],member,scope,plan,floor,receipt)))
        db.execute('UPDATE upgrade_barrier SET released=1 WHERE id=1')
        if fault: raise RuntimeError('before release commit')
        return 'released'
    return tx(db,body)


class Tests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.path=Path(temp.name); self.scope='actor:inc1'; self.plan='1'*32; self.floor=3
        self.keys={v:bytes([i+1])*32 for i,v in enumerate(MEMBERS)}
        self.dbs={v:connect(self.path/v,self.scope,v) for v in MEMBERS}
        for db in self.dbs.values():
            self.addCleanup(db.close); configure(db)
            db.execute("UPDATE meta SET term=1,leader='a'")
    def migrate(self,v,**kw):
        args=dict(plan=self.plan,target=self.floor);args.update(kw)
        return migrate(self.dbs[v],self.scope,v,1,**args)
    def ack(self,v): return acknowledge(self.dbs[v],self.keys[v],self.scope,v,self.plan,self.floor)
    def release(self,v,records,**kw): return release(self.dbs[v],self.keys,self.scope,self.plan,self.floor,records,**kw)
    def all(self):
        for v in MEMBERS: self.assertEqual(self.migrate(v),'migrated')
        return [self.ack(v) for v in MEMBERS]
    def test_all_members_and_gate(self):
        records=self.all()
        self.assertEqual(self.release('a',records[:2]),'invalid')
        self.assertEqual(self.release('a',[records[0]]*3),'invalid')
        self.assertIsNone(cast(self.dbs['a'],self.keys['a'],self.scope,'a',3,'a',[]))
        for v in MEMBERS: self.assertEqual(self.release(v,records),'released')
        votes=[cast(self.dbs[v],self.keys[v],self.scope,v,3,'a',[]) for v in ('a','b')]
        self.assertEqual(activate(self.dbs['a'],self.keys,self.scope,3,'a',[],votes),'activated')
        self.assertEqual(self.release('a',records),'duplicate')
    def test_persisted_receipt(self):
        records=self.all()
        self.assertEqual(self.release('a',records),'released')
        db=self.dbs['a']
        receipt,seal=db.execute('SELECT receipt,seal FROM upgrade_receipt').fetchone()
        self.assertTrue(protocol_allows(db,3,key=self.keys['a']))
        self.assertFalse(protocol_allows(db,3,key=self.keys['b']))
        db.execute("UPDATE upgrade_receipt SET receipt='tampered'")
        self.assertFalse(protocol_allows(db,3,key=self.keys['a']))
        self.assertEqual(self.release('a',records),'stale')
        db.execute('UPDATE upgrade_receipt SET receipt=?,seal=?',(receipt,seal))
        self.assertTrue(protocol_allows(db,3,keys=self.keys))
        db.execute('DELETE FROM upgrade_receipt')
        self.assertFalse(protocol_allows(db,3,key=self.keys['a']))
        db.execute('DROP TABLE upgrade_barrier')
        self.assertFalse(protocol_allows(db,3,key=self.keys['a']))
    def test_binding(self):
        records=self.all()
        for args in [(self.scope,'2'*32,self.floor),('other',self.plan,self.floor),(self.scope,self.plan,4)]:
            self.assertEqual(release(self.dbs['a'],self.keys,*args,records),'invalid')
        self.assertEqual(self.migrate('a',plan='2'*32),'plan-conflict')
        self.assertEqual(self.migrate('a',plan=None,target=None),'plan-conflict')
    def test_rollback_restart(self):
        with self.assertRaises(RuntimeError): self.migrate('a',fault=True)
        self.assertIsNone(self.dbs['a'].execute("SELECT name FROM sqlite_master WHERE name='upgrade_barrier'").fetchone())
        records=self.all()
        with self.assertRaises(RuntimeError): self.release('a',records,fault=True)
        db=connect(self.path/'a',self.scope,'a')
        try:
            self.assertEqual(acknowledge(db,self.keys['a'],self.scope,'a',self.plan,self.floor),records[0])
            self.assertIsNone(cast(db,self.keys['a'],self.scope,'a',3,'a',[]))
            self.assertEqual(release(db,self.keys,self.scope,self.plan,self.floor,records),'released')
        finally: db.close()
    def test_floor_and_missing_policy(self):
        self.assertIsNone(self.ack('a'))
        forged=[(v,mac(self.keys[v],v,self.scope,self.plan,self.floor)) for v in MEMBERS]
        self.assertEqual(self.release('a',forged),'stale')
        self.assertEqual(release(self.dbs['a'],self.keys,self.scope,self.plan,True,forged),'invalid')
        self.assertEqual(self.migrate('a',target=1),'invalid-history-or-exhausted')
        self.assertEqual(self.migrate('a'),'migrated')
        self.dbs['a'].execute('DELETE FROM upgrade_barrier')
        self.assertIsNone(cast(self.dbs['a'],self.keys['a'],self.scope,'a',3,'a',[]))

if __name__=='__main__': unittest.main(verbosity=2)
