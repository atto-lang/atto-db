"""Local SQLite witness of durable read reservation and incarnation fencing.

This is a single trusted authority/store, not a distributed lock or Atto runtime.
Every application read and write must pass through this gate.
"""
import os
import signal
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier

from test_live_cursor_theatre_independent import atomic, connect, provision

DDL = """
CREATE TABLE authority(slot INTEGER PRIMARY KEY CHECK(slot=1), epoch INTEGER NOT NULL CHECK(epoch>0)) STRICT;
INSERT INTO authority VALUES(1,1);
CREATE TABLE balance(id INTEGER PRIMARY KEY, amount INTEGER NOT NULL CHECK(amount>=0)) STRICT;
INSERT INTO balance VALUES(1,100),(2,0);
CREATE TABLE reads(id TEXT PRIMARY KEY, owner INTEGER NOT NULL, phase TEXT NOT NULL
 CHECK(phase IN ('active','done','abort')), a INTEGER, b INTEGER) STRICT;
CREATE UNIQUE INDEX one_active ON reads(phase) WHERE phase='active';
CREATE TABLE published(id TEXT PRIMARY KEY REFERENCES reads(id), a INTEGER NOT NULL,b INTEGER NOT NULL,epoch INTEGER NOT NULL) STRICT;
"""

def epoch(db):
    return db.execute("SELECT epoch FROM authority WHERE slot=1").fetchone()[0]

def row(db, rid):
    return db.execute("SELECT owner,phase,a,b FROM reads WHERE id=?", (rid,)).fetchone()

def active(db):
    return db.execute("SELECT 1 FROM reads WHERE phase='active'").fetchone() is not None

def operation(path, verb, rid="r", owner=1, cut=lambda _: None):
    def apply(db):
        current=epoch(db)
        r=row(db,rid)
        if verb=="restart":
            if current!=owner: return "fenced"
            if current==2**63-1: return "exhausted"
            db.execute("UPDATE authority SET epoch=epoch+1 WHERE slot=1")
            return "restarted"
        if current!=owner: return "fenced"
        if verb=="begin":
            if r is not None:
                return r[1] if r[0]==owner else "fenced"
            if active(db): return "busy"
            db.execute("INSERT INTO reads VALUES(?,?,'active',NULL,NULL)",(rid,owner))
            return "active"
        if verb=="write":
            if active(db): return "busy"
            a,b=[x[0] for x in db.execute("SELECT amount FROM balance ORDER BY id")]
            if a<60: return "insufficient"
            db.execute("UPDATE balance SET amount=CASE id WHEN 1 THEN ? ELSE ? END",(a-60,b+60))
            return "written"
        if r is None: return "missing"
        if verb=="adopt":
            if r[1]!="active": return r[1]
            db.execute("UPDATE reads SET owner=? WHERE id=?",(owner,rid))
            return "active"
        if r[0]!=owner: return "fenced"
        if r[1]!="active": return r[1]
        if verb in ("first","second"):
            if verb=="second" and r[2] is None: return "missing_first"
            index=1 if verb=="first" else 2
            amount=db.execute("SELECT amount FROM balance WHERE id=?",(index,)).fetchone()[0]
            column="a" if index==1 else "b"
            db.execute("UPDATE reads SET "+column+"=? WHERE id=?",(amount,rid))
            return "sampled"
        if verb=="finish":
            if r[2] is None or r[3] is None: return "incomplete"
            db.execute("INSERT INTO published VALUES(?,?,?,?)",(rid,r[2],r[3],owner))
            db.execute("UPDATE reads SET phase='done' WHERE id=?",(rid,))
            return "done"
        if verb=="abort":
            db.execute("UPDATE reads SET phase='abort' WHERE id=?",(rid,))
            return "abort"
        raise ValueError("unknown operation")
    return atomic(path,apply,cut)

def inspect(path):
    with closing(connect(path)) as db:
        return (epoch(db),row(db,"r"),tuple(db.execute("SELECT a,b,epoch FROM published")),
                tuple(x[0] for x in db.execute("SELECT amount FROM balance ORDER BY id")))

class ReaderRecovery(unittest.TestCase):
    def run_cut(self,path,verb,owner,where):
        p=subprocess.run([sys.executable,__file__,"child",str(path),verb,str(owner),where],
                         capture_output=True,timeout=15)
        self.assertEqual(p.returncode,-signal.SIGKILL,p.stderr.decode())

    def test_actual_process_kill_boundaries(self):
        for verb in ("begin","first","second","restart","adopt","finish","abort"):
            for where in ("before","after"):
                with self.subTest(verb=verb,where=where), tempfile.TemporaryDirectory() as tmp:
                    path=Path(tmp)/"reader.sqlite"
                    provision(path,DDL)
                    if verb!="begin": self.assertEqual(operation(path,"begin"),"active")
                    if verb in ("second","restart","adopt","finish","abort"):
                        self.assertEqual(operation(path,"first"),"sampled")
                    if verb in ("finish","abort"):
                        self.assertEqual(operation(path,"second"),"sampled")
                    if verb in ("adopt","finish","abort"):
                        self.assertEqual(operation(path,"restart"),"restarted")
                    if verb in ("finish","abort"):
                        self.assertEqual(operation(path,"adopt",owner=2),"active")
                    owner=2 if verb in ("adopt","finish","abort") else 1
                    before=inspect(path)
                    self.run_cut(path,verb,owner,where)
                    after=inspect(path)
                    if where=="before": self.assertEqual(before,after)
                    else: self.assertNotEqual(before,after)
                    current=after[0]
                    if after[1] is None:
                        self.assertEqual(operation(path,"begin",owner=current),"active")
                    if current==2:
                        self.assertEqual(operation(path,"finish",owner=1),"fenced")
                    if inspect(path)[1][1]=="active":
                        self.assertEqual(operation(path,"write",owner=current),"busy")
                        self.assertEqual(operation(path,"adopt",owner=current),"active")
                        self.assertEqual(operation(path,"first",owner=current),"sampled")
                        self.assertEqual(operation(path,"second",owner=current),"sampled")
                        self.assertEqual(operation(path,"finish",owner=current),"done")
                    terminal=inspect(path)
                    self.assertIn(terminal[1][1],("done","abort"))
                    self.assertEqual(terminal[2],((100,0,current),) if terminal[1][1]=="done" else ())
                    self.assertEqual(operation(path,"finish",owner=current),terminal[1][1])
                    self.assertEqual(operation(path,"write",owner=current),"written")
                    self.assertEqual(inspect(path)[3],(40,60))

    def test_concurrent_begin_write_and_replay(self):
        for _ in range(24):
            with tempfile.TemporaryDirectory() as tmp:
                path=Path(tmp)/"reader.sqlite"
                provision(path,DDL)
                gate=Barrier(2)
                def run(verb):
                    gate.wait(timeout=5)
                    return operation(path,verb)
                with ThreadPoolExecutor(max_workers=2) as pool:
                    a=pool.submit(run,"begin"); b=pool.submit(run,"write")
                    self.assertEqual(a.result(timeout=10),"active")
                    written=b.result(timeout=10)
                self.assertIn(written,("written","busy"))
                self.assertEqual(operation(path,"begin",rid="other"),"busy")
                self.assertEqual(operation(path,"second"),"missing_first")
                self.assertEqual(operation(path,"finish"),"incomplete")
                self.assertEqual(operation(path,"first"),"sampled")
                self.assertEqual(operation(path,"second"),"sampled")
                self.assertEqual(operation(path,"restart"),"restarted")
                self.assertEqual(operation(path,"finish",owner=1),"fenced")
                self.assertEqual(operation(path,"finish",owner=2),"fenced")
                self.assertEqual(operation(path,"adopt",owner=2),"active")
                self.assertEqual(operation(path,"finish",owner=2),"done")
                self.assertEqual(operation(path,"finish",owner=2),"done")
                self.assertEqual(inspect(path)[2],((40,60,2),) if written=="written" else ((100,0,2),))
        print("SQLITE_READ_RESERVATION_PASS contention=24 crash_cuts=14 guest_atto=0")

if __name__=="__main__":
    if len(sys.argv)>1 and sys.argv[1]=="child":
        _,_,p,verb,owner,where=sys.argv
        def cut(point):
            if point==where: os.kill(os.getpid(),signal.SIGKILL)
        operation(Path(p),verb,owner=int(owner),cut=cut)
        sys.exit(99)
    unittest.main()
