"""Independent SQLite resource reservations, with a trusted local coordinator.

No production locking service, authenticated transport, or consensus claim.
Resource and coordinator stores are separate files; every read/write uses this
gate. One reader and one writer per fixture, immutable scoped operation IDs.
"""
import os
import signal
import subprocess
import sys
import tempfile
import unittest
import itertools
import json
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier
from test_live_cursor_theatre_independent import atomic, connect, provision

COORD = """
CREATE TABLE roster(slot INTEGER PRIMARY KEY CHECK(slot=1), n INTEGER NOT NULL CHECK(n IN (2,3))) STRICT;
CREATE TABLE operation(id TEXT PRIMARY KEY, phase TEXT NOT NULL
 CHECK(phase IN ('acquire','active','commit','done','abort'))) STRICT;
INSERT INTO operation VALUES('r','acquire'),('w','acquire');
CREATE TABLE sample(i INTEGER PRIMARY KEY, value INTEGER NOT NULL) STRICT;
"""
RESOURCE = """
CREATE TABLE actor(slot INTEGER PRIMARY KEY CHECK(slot=1),value INTEGER NOT NULL) STRICT;
CREATE TABLE reservation(id TEXT PRIMARY KEY,phase TEXT NOT NULL CHECK(phase IN ('held','released'))) STRICT;
CREATE UNIQUE INDEX exclusive ON reservation(phase) WHERE phase='held';
CREATE TABLE applied(id TEXT PRIMARY KEY CHECK(id='w')) STRICT;
"""

def setup(root,n):
    if n not in (2,3): raise ValueError("fixture size")
    provision(root/"coordinator",COORD)
    atomic(root/"coordinator",lambda db:db.execute("INSERT INTO roster VALUES(1,?)",(n,)))
    for i in range(n):
        path=root/str(i)
        provision(path,RESOURCE)
        atomic(path,lambda db:db.execute("INSERT INTO actor VALUES(1,?)",(100 if i==0 else 0,)))

def participant_count(root):
    with closing(connect(root/"coordinator")) as db:
        row=db.execute("SELECT n FROM roster WHERE slot=1").fetchone()
        if row not in ((2,),(3,)):raise ValueError("invalid durable roster")
        return row[0]

def require_count(root,n):
    if type(n) is not int or n!=participant_count(root):raise ValueError("participant count mismatch")

def require_participant(root,i):
    if type(i) is not int or not 0<=i<participant_count(root):raise ValueError("participant outside roster")

def inspect(root,i):
    require_participant(root,i)
    with closing(connect(root/str(i))) as db:
        return (db.execute("SELECT value FROM actor").fetchone()[0],
                dict(db.execute("SELECT id,phase FROM reservation")),
                db.execute("SELECT count(*) FROM applied").fetchone()[0])

def phase(root,op):
    with closing(connect(root/"coordinator")) as db:
        return db.execute("SELECT phase FROM operation WHERE id=?",(op,)).fetchone()[0]

def local_claim(root,op,i,cut=lambda _:None):
    require_participant(root,i)
    # Represents a delayed already-authorized request. A released tombstone
    # prevents re-acquisition even when a stale request reaches this store.
    def f(db):
        old=db.execute("SELECT phase FROM reservation WHERE id=?",(op,)).fetchone()
        if old: return old[0]
        if db.execute("SELECT 1 FROM reservation WHERE phase='held'").fetchone(): return "busy"
        if db.execute("INSERT INTO reservation VALUES(?,'held')",(op,)).rowcount!=1 or db.execute("SELECT phase FROM reservation WHERE id=?",(op,)).fetchone()!=("held",):raise ValueError("claim not durable")
        return "held"
    return atomic(root/str(i),f,cut)

def claim(root,op,i,cut=lambda _:None):
    require_participant(root,i)
    if phase(root,op)!="acquire": return "decided"
    if any(inspect(root,j)[1].get(op)!="held" for j in range(i)):return "out_of_order"
    return local_claim(root,op,i,cut)

def transition(root,op,old,new,cut=lambda _:None):
    allowed={"r":{("acquire","active"),("acquire","abort")},
             "w":{("acquire","commit"),("acquire","abort"),("commit","done")}}
    if (old,new) not in allowed.get(op,set()):raise ValueError("invalid transition")
    def f(db):
        row=db.execute("SELECT phase FROM operation WHERE id=?",(op,)).fetchone()
        if row==(new,):return new
        if row!=(old,):return "blocked"
        if db.execute("UPDATE operation SET phase=? WHERE id=?",(new,op)).rowcount!=1 or db.execute("SELECT phase FROM operation WHERE id=?",(op,)).fetchone()!=(new,):raise ValueError("transition not durable")
        return new
    return atomic(root/"coordinator",f,cut)

def activate(root,op,n,cut=lambda _:None):
    require_count(root,n)
    if any(inspect(root,i)[1].get(op)!="held" for i in range(n)):return "blocked"
    return transition(root,op,"acquire","active" if op=="r" else "commit",cut)

def read_sample(root,i):
    require_participant(root,i)
    if phase(root,"r")!="active":return "blocked"
    # Reader holds an exclusive logical reservation until durable completion.
    def f(db):
        if db.execute("SELECT phase FROM reservation WHERE id='r'").fetchone()!=("held",):return None
        return db.execute("SELECT value FROM actor").fetchone()[0]
    v=atomic(root/str(i),f)
    if v is None:return "blocked"
    def persist(db):
        if db.execute("SELECT phase FROM operation WHERE id='r'").fetchone()!=("active",):return "blocked"
        old=db.execute("SELECT value FROM sample WHERE i=?",(i,)).fetchone()
        if old and old!=(v,):raise ValueError("sample changed")
        db.execute("INSERT OR IGNORE INTO sample VALUES(?,?)",(i,v))
        if db.execute("SELECT value FROM sample WHERE i=?",(i,)).fetchone()!=(v,):raise ValueError("sample not durable")
        return "sampled"
    return atomic(root/"coordinator",persist)

def finish_read(root,n,cut=lambda _:None):
    require_count(root,n)
    def f(db):
        state=db.execute("SELECT phase FROM operation WHERE id='r'").fetchone()
        if state not in (("active",),("done",)):return None
        rows=list(db.execute("SELECT i,value FROM sample ORDER BY i"))
        if [i for i,_ in rows]!=list(range(n)):
            if state==("done",):raise ValueError("completed read missing durable samples")
            return None
        if state==("done",):return tuple(v for _,v in rows)
        if db.execute("UPDATE operation SET phase='done' WHERE id='r'").rowcount!=1 or db.execute("SELECT phase FROM operation WHERE id='r'").fetchone()!=("done",):raise ValueError("read completion not durable")
        return tuple(v for _,v in rows)
    return atomic(root/"coordinator",f,cut)

def apply(root,i,cut=lambda _:None):
    require_participant(root,i)
    state=phase(root,"w")
    if state not in ("commit","done"):return "blocked"
    def f(db):
        if db.execute("SELECT 1 FROM applied WHERE id='w'").fetchone():return "applied"
        if state=="done":raise ValueError("completed write missing durable marker")
        if db.execute("SELECT phase FROM reservation WHERE id='w'").fetchone()!=("held",):return "blocked"
        before=db.execute("SELECT value FROM actor WHERE slot=1").fetchone()[0]
        delta=-7 if i==0 else 7 if i==1 else 0
        if db.execute("UPDATE actor SET value=value+? WHERE slot=1",(delta,)).rowcount!=1:raise ValueError("effect suppressed")
        if db.execute("INSERT INTO applied VALUES('w')").rowcount!=1:raise ValueError("marker suppressed")
        if db.execute("SELECT value FROM actor WHERE slot=1").fetchone()!=(before+delta,) or db.execute("SELECT id FROM applied WHERE id='w'").fetchone()!=("w",):raise ValueError("effect readback mismatch")
        return "applied"
    return atomic(root/str(i),f,cut)

def finish_write(root,n,cut=lambda _:None):
    require_count(root,n)
    if any(inspect(root,i)[2]!=1 for i in range(n)):
        if phase(root,"w")=="done":raise ValueError("completed write missing durable markers")
        return "blocked"
    return transition(root,"w","commit","done",cut)

def release(root,op,i,cut=lambda _:None):
    require_participant(root,i)
    if phase(root,op) not in ("done","abort"):return "blocked"
    # Tombstone even a resource that was never acquired.
    def f(db):
        if db.execute("INSERT INTO reservation VALUES(?,'released') ON CONFLICT(id) DO UPDATE SET phase='released'",(op,)).rowcount!=1 or db.execute("SELECT phase FROM reservation WHERE id=?",(op,)).fetchone()!=("released",):raise ValueError("release not durable")
        return "released"
    return atomic(root/str(i),f,cut)

def recover_decided(root,op,checkpoint=lambda _:None):
    """Recover existing durable authority, without making a new decision.

    One trusted recovery driver per operation, predecessor stopped.
    An acquiring operation needs a separate decision authority. Recovery
    never guesses whether to commit it, nor releases an undecided reservation.
    """
    if op not in ("r","w"):raise ValueError("unknown operation")
    n=participant_count(root)
    state=phase(root,op)
    def expect(actual,expected):
        if actual!=expected:raise ValueError(("inconsistent recovery",actual,expected))
    if state=="acquire":
        return {"state":"undecided","result":None}
    if state in ("active","commit"):
        expect(state,"active" if op=="r" else "commit")
        # Reject inconsistent durable state before undertaking new work.
        for i in range(n):expect(inspect(root,i)[1].get(op),"held")
        for i in range(n):
            if op=="r":
                expect(read_sample(root,i),"sampled")
                checkpoint("sample:"+str(i))
            else:
                expect(apply(root,i),"applied")
                checkpoint("apply:"+str(i))
        if op=="r":
            result=finish_read(root,n)
            if result is None:raise ValueError("read not durable")
        else:expect(finish_write(root,n),"done")
        checkpoint("done")
        state="done"
    result=None
    if state=="done":
        # Validate all terminal evidence before releasing ANY reservation.
        if op=="r":
            result=finish_read(root,n)
            if result is None:raise ValueError("read not durable")
        else:expect(finish_write(root,n),"done")
    elif state=="abort":
        if op=="w":
            for i in range(n):expect(inspect(root,i)[2],0)
        else:
            with closing(connect(root/"coordinator")) as db:
                expect(db.execute("SELECT count(*) FROM sample").fetchone(),(0,))
    else:raise ValueError("invalid operation state")
    for i in range(n):
        expect(release(root,op,i),"released")
        checkpoint("release:"+str(i))
    return {"state":state,"result":result}

def serial_history(read,write,final,n):
    # Independent sequential oracle: operation intervals constrain order;
    # samples and final balances must match execution of that order.
    initial=(100,)+(0,)*(n-1)
    expected=(93,7)+(0,)*(n-2)
    intervals={"r":read[:2],"w":write}
    if any(start>end for start,end in intervals.values()):return False
    for order in itertools.permutations(("r","w")):
        if intervals[order[1]][1]<intervals[order[0]][0]:continue
        state=initial
        valid=True
        for op in order:
            if op=="r":valid=valid and read[2]==state
            else:state=expected
        if valid and state==final:return True
    return False

def process_history(root,op,n):
    # One independent OS process performs each operation. There is no
    # process-shared mutex or inherited SQLite connection.
    def equal(actual,expected):
        if actual!=expected:raise RuntimeError((actual,expected))
    start=time.monotonic_ns()
    deadline=time.monotonic()+10
    for i in range(n):
        while True:
            result=claim(root,op,i)
            if result=="held":break
            if result!="busy" or time.monotonic()>deadline:
                raise RuntimeError("reservation progress: "+result)
            time.sleep(.001)
    equal(activate(root,op,n),"active" if op=="r" else "commit")
    if op=="r":
        for i in range(n):equal(read_sample(root,i),"sampled")
        value=finish_read(root,n)
        if value is None:raise RuntimeError("missing read result")
    else:
        for i in range(n):equal(apply(root,i),"applied")
        equal(finish_write(root,n),"done")
    for i in range(n):equal(release(root,op,i),"released")
    end=time.monotonic_ns()
    return [start,end,value] if op=="r" else [start,end]

class PartialReservations(unittest.TestCase):
    def test_independent_serial_history(self):
        for n in (2,3):
            initial=(100,)+(0,)*(n-1);final=(93,7)+(0,)*(n-2)
            self.assertTrue(serial_history((0,1,initial),(2,3),final,n))
            self.assertTrue(serial_history((2,3,final),(0,1),final,n))
            self.assertFalse(serial_history((0,3,(93,0)+(0,)*(n-2)),(1,2),final,n))
            self.assertFalse(serial_history((0,1,final),(2,3),final,n))
            self.assertFalse(serial_history((2,3,initial),(0,1),final,n))
            for _ in range(8):
                with tempfile.TemporaryDirectory() as tmp:
                    root=Path(tmp);setup(root,n);gate=Barrier(2)
                    def worker(op):
                        gate.wait(timeout=5)
                        start=time.monotonic_ns();deadline=time.monotonic()+10
                        for i in range(n):
                            while True:
                                result=claim(root,op,i)
                                if result=="held":break
                                if result!="busy" or time.monotonic()>deadline:
                                    raise RuntimeError("reservation progress: "+result)
                                time.sleep(.001)
                        self.assertEqual(activate(root,op,n),"active" if op=="r" else "commit")
                        if op=="r":
                            for i in range(n):self.assertEqual(read_sample(root,i),"sampled")
                            value=finish_read(root,n)
                        else:
                            for i in range(n):self.assertEqual(apply(root,i),"applied")
                            self.assertEqual(finish_write(root,n),"done")
                        for i in range(n):self.assertEqual(release(root,op,i),"released")
                        end=time.monotonic_ns()
                        return (start,end,value) if op=="r" else (start,end)
                    with ThreadPoolExecutor(max_workers=2) as pool:
                        r=pool.submit(worker,"r");w=pool.submit(worker,"w")
                        read=r.result(timeout=15);write=w.result(timeout=15)
                    observed=tuple(inspect(root,i)[0] for i in range(n))
                    self.assertTrue(serial_history(read,write,observed,n),(read,write,observed))
        print("PARTIAL_RESERVATION_HISTORY_PASS histories=16 configurations=2 negative_controls=6 guest_atto=0")

    def cut(self,root,verb,op,i,where):
        p=subprocess.run([sys.executable,__file__,"child",str(root),verb,op,str(i),where],capture_output=True,timeout=15)
        self.assertEqual(p.returncode,-signal.SIGKILL,p.stderr.decode())

    def test_process_history_and_coordinator_crash(self):
        for n in (2,3):
            for trial in range(4):
                with tempfile.TemporaryDirectory() as tmp:
                    root=Path(tmp);setup(root,n)
                    gate=Barrier(2)
                    def child(op):
                        gate.wait(timeout=5)
                        result=subprocess.run([sys.executable,__file__,"history",str(root),op,str(n)],
                                              capture_output=True,text=True,timeout=20,check=True)
                        return json.loads(result.stdout)
                    with ThreadPoolExecutor(max_workers=2) as pool:
                        read=pool.submit(child,"r");write=pool.submit(child,"w")
                        r=read.result(timeout=25);w=write.result(timeout=25)
                    final=tuple(inspect(root,i)[0] for i in range(n))
                    self.assertTrue(serial_history((r[0],r[1],tuple(r[2])),w,final,n))
            for where in ("before","after"):
                with tempfile.TemporaryDirectory() as tmp:
                    root=Path(tmp);setup(root,n)
                    for i in range(n):self.assertEqual(claim(root,"w",i),"held")
                    self.cut(root,"activate","w",n,where)
                    self.assertEqual(phase(root,"w"),"commit" if where=="after" else "acquire")
                    if where=="before":self.assertEqual(apply(root,0),"blocked")
                    self.assertEqual(activate(root,"w",n),"commit")
                    for i in range(n):
                        self.assertEqual(apply(root,i),"applied")
                        self.assertEqual(release(root,"w",i),"blocked")
                    self.cut(root,"finish_write","w",n,where)
                    self.assertEqual(phase(root,"w"),"done" if where=="after" else "commit")
                    if where=="before":self.assertEqual(release(root,"w",0),"blocked")
                    self.assertEqual(finish_write(root,n),"done")
                    for i in range(n):
                        self.assertEqual(release(root,"w",i),"released")
                        self.assertEqual(apply(root,i),"applied")
                        self.assertEqual(claim(root,"r",i),"held")
                    self.assertEqual(activate(root,"r",n),"active")
                    for i in range(n):self.assertEqual(read_sample(root,i),"sampled")
                    self.cut(root,"finish_read","r",n,where)
                    self.assertEqual(phase(root,"r"),"done" if where=="after" else "active")
                    if where=="before":self.assertEqual(release(root,"r",0),"blocked")
                    self.assertEqual(finish_read(root,n),(93,7)+(0,)*(n-2))
                    for i in range(n):self.assertEqual(release(root,"r",i),"released")
                    self.assertEqual(tuple(inspect(root,i)[0] for i in range(n)),(93,7)+(0,)*(n-2))
        print("PARTIAL_RESERVATION_PROCESS_PASS histories=8 coordinator_crash_cuts=12 guest_atto=0")

    def test_decided_recovery_driver_restarts(self):
        cuts=0
        def run(root,op,cut="none"):
            return subprocess.run([sys.executable,__file__,"recover",str(root),op,cut],
                                  capture_output=True,text=True,timeout=15)
        for n in (2,3):
            for op in ("w","r"):
                expected=(100,)+(0,)*(n-1)
                normal={"state":"done","result":list(expected) if op=="r" else None}
                cases=[("apply:" if op=="w" else "sample:")+str(i) for i in range(n)]
                cases+=["done"]+["release:"+str(i) for i in range(n)]
                for cut in cases:
                    with tempfile.TemporaryDirectory() as tmp:
                        root=Path(tmp);setup(root,n)
                        for i in range(n):self.assertEqual(claim(root,op,i),"held")
                        self.assertEqual(activate(root,op,n),"active" if op=="r" else "commit")
                        crashed=run(root,op,cut)
                        self.assertEqual(crashed.returncode,-signal.SIGKILL,crashed.stderr)
                        cuts+=1
                        for _ in range(2):
                            resumed=run(root,op)
                            self.assertEqual(resumed.returncode,0,resumed.stderr)
                            self.assertEqual(json.loads(resumed.stdout),normal)
                        for i in range(n):
                            value,reservations,applied=inspect(root,i)
                            self.assertEqual(reservations[op],"released")
                            self.assertEqual(applied,int(op=="w"))
                            self.assertEqual(local_claim(root,op,i),"released")
                            values=(93,7)+(0,)*(n-2) if op=="w" else expected
                            self.assertEqual(value,values[i])
            for i in range(n):
                with tempfile.TemporaryDirectory() as tmp:
                    root=Path(tmp);setup(root,n)
                    self.assertEqual(claim(root,"w",0),"held")
                    before=tuple(inspect(root,j) for j in range(n))
                    undecided=run(root,"w")
                    self.assertEqual(undecided.returncode,0,undecided.stderr)
                    self.assertEqual(json.loads(undecided.stdout),{"state":"undecided","result":None})
                    self.assertEqual(tuple(inspect(root,j) for j in range(n)),before)
                    self.assertEqual(phase(root,"w"),"acquire")
                    self.assertEqual(transition(root,"w","acquire","abort"),"abort")
                    crashed=run(root,"w","release:"+str(i))
                    self.assertEqual(crashed.returncode,-signal.SIGKILL,crashed.stderr)
                    cuts+=1
                    resumed=run(root,"w")
                    self.assertEqual(resumed.returncode,0,resumed.stderr)
                    self.assertEqual(json.loads(resumed.stdout),{"state":"abort","result":None})
                    for j in range(n):
                        self.assertEqual(local_claim(root,"w",j),"released")
                        self.assertEqual(inspect(root,j)[2],0)
        self.assertEqual(cuts,29)
        print("PARTIAL_RESERVATION_RECOVERY_PASS process_crash_cuts=29 undecided_preserved=5 guest_atto=0")

    def test_decided_recovery_driver_denies_incomplete_evidence(self):
        for op in ("r","w"):
            with tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);setup(root,3)
                for i in range(3):self.assertEqual(claim(root,op,i),"held")
                self.assertEqual(activate(root,op,3),"active" if op=="r" else "commit")
                # Missing reservation blocks before any new effect or sample.
                atomic(root/"2",lambda db:db.execute("DELETE FROM reservation WHERE id=?",(op,)))
                with self.assertRaises(ValueError):recover_decided(root,op)
                self.assertEqual(inspect(root,0)[2],0)
                with closing(connect(root/"coordinator")) as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM sample").fetchone(),(0,))
                atomic(root/"2",lambda db:db.execute("INSERT INTO reservation VALUES(?,'held')",(op,)))
                # Halt after durable completion but before release of any store.
                def halted(point):
                    if point=="done":raise RuntimeError("simulated lost response")
                with self.assertRaises(RuntimeError):recover_decided(root,op,halted)
                if op=="r":atomic(root/"coordinator",lambda db:db.execute("DELETE FROM sample WHERE i=2"))
                else:atomic(root/"2",lambda db:db.execute("DELETE FROM applied WHERE id='w'"))
                with self.assertRaises(ValueError):recover_decided(root,op)
                self.assertEqual(phase(root,op),"done")
                self.assertTrue(all(inspect(root,i)[1].get(op)=="held" for i in range(3)))
        print("PARTIAL_RESERVATION_RECOVERY_DENIAL_PASS missing_hold_or_evidence=4 guest_atto=0")

    def test_pinned_roster_and_terminal_retries(self):
        for n in (2,3):
            with tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);setup(root,n)
                self.assertEqual(claim(root,"r",0),"held")
                with self.assertRaises(ValueError):activate(root,"r",1)
                self.assertEqual(phase(root,"r"),"acquire")
                for i in range(1,n):self.assertEqual(claim(root,"r",i),"held")
                self.assertEqual(activate(root,"r",n),"active")
                for i in range(n):self.assertEqual(read_sample(root,i),"sampled")
                with self.assertRaises(ValueError):finish_read(root,1)
                expected=(100,)+(0,)*(n-1)
                self.assertEqual(finish_read(root,n),expected)
                for i in range(n):
                    self.assertEqual(release(root,"r",i),"released")
                    self.assertEqual(claim(root,"w",i),"held")
                self.assertEqual(activate(root,"w",n),"commit")
                self.assertEqual(apply(root,0),"applied")
                with self.assertRaises(ValueError):finish_write(root,1)
                self.assertEqual(release(root,"w",0),"blocked")
                for i in range(1,n):self.assertEqual(apply(root,i),"applied")
                self.assertEqual(finish_write(root,n),"done")
                for i in range(n):
                    self.assertEqual(release(root,"w",i),"released")
                    self.assertEqual(apply(root,i),"applied")
                self.assertEqual(finish_read(root,n),expected)
                self.assertEqual(finish_write(root,n),"done")
                for i in (-1,n,True):
                    with self.assertRaises(ValueError):claim(root,"w",i)
                self.assertEqual(tuple(inspect(root,i)[0] for i in range(n)),(93,7)+(0,)*(n-2))
        print("PARTIAL_RESERVATION_ROSTER_PASS configurations=2 terminal_retries=1 guest_atto=0")

    def test_terminal_state_is_monotone_and_recovery_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);setup(root,3)
            for i in range(3):self.assertEqual(claim(root,"r",i),"held")
            self.assertEqual(activate(root,"r",3),"active")
            for i in range(3):self.assertEqual(read_sample(root,i),"sampled")
            self.assertEqual(finish_read(root,3),(100,0,0))
            with self.assertRaises(ValueError):transition(root,"r","done","acquire")
            for i in range(3):
                self.assertEqual(release(root,"r",i),"released")
                self.assertEqual(claim(root,"w",i),"held")
            self.assertEqual(activate(root,"w",3),"commit")
            with self.assertRaises(ValueError):transition(root,"w","commit","abort")
            for i in range(3):self.assertEqual(apply(root,i),"applied")
            self.assertEqual(finish_write(root,3),"done")
            with self.assertRaises(ValueError):transition(root,"w","done","acquire")
            self.assertEqual(finish_read(root,3),(100,0,0))
            atomic(root/"coordinator",lambda db:db.execute("DELETE FROM sample WHERE i=2"))
            with self.assertRaises(ValueError):finish_read(root,3)
            atomic(root/"2",lambda db:db.execute("DELETE FROM applied WHERE id='w'"))
            with self.assertRaises(ValueError):finish_write(root,3)
            with self.assertRaises(ValueError):apply(root,2)
            self.assertEqual(phase(root,"w"),"done")
            self.assertEqual(inspect(root,2)[0],0)
        print("PARTIAL_RESERVATION_TERMINAL_PASS illegal_edges=3 missing_markers=2 guest_atto=0")

    def test_suppressed_and_rewritten_transitions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);setup(root,2)
            def fault(path,ddl,action,check):
                atomic(path,lambda db:db.execute(ddl))
                try:
                    with self.assertRaises(ValueError): action()
                    check()
                finally:atomic(path,lambda db:db.execute("DROP TRIGGER fault"))
            fault(root/"0","CREATE TRIGGER fault BEFORE INSERT ON reservation BEGIN SELECT RAISE(IGNORE); END",lambda:claim(root,"w",0),lambda:self.assertEqual(inspect(root,0)[1],{}))
            self.assertEqual(claim(root,"w",0),"held");self.assertEqual(claim(root,"w",1),"held")
            fault(root/"coordinator","CREATE TRIGGER fault BEFORE UPDATE ON operation BEGIN SELECT RAISE(IGNORE); END",lambda:activate(root,"w",2),lambda:self.assertEqual(phase(root,"w"),"acquire"))
            self.assertEqual(activate(root,"w",2),"commit")
            fault(root/"0","CREATE TRIGGER fault BEFORE INSERT ON applied BEGIN SELECT RAISE(IGNORE); END",lambda:apply(root,0),lambda:self.assertEqual(inspect(root,0)[::2],(100,0)))
            fault(root/"0","CREATE TRIGGER fault AFTER UPDATE ON actor BEGIN UPDATE actor SET value=99 WHERE slot=1; END",lambda:apply(root,0),lambda:self.assertEqual(inspect(root,0)[::2],(100,0)))
            self.assertEqual(apply(root,0),"applied");self.assertEqual(apply(root,1),"applied");self.assertEqual(finish_write(root,2),"done")
            fault(root/"0","CREATE TRIGGER fault BEFORE UPDATE ON reservation BEGIN SELECT RAISE(IGNORE); END",lambda:release(root,"w",0),lambda:self.assertEqual(inspect(root,0)[1]["w"],"held"))
            self.assertEqual(release(root,"w",0),"released")
        print("PARTIAL_RESERVATION_READBACK_PASS faults=5 guest_atto=0")

    def test_crash_acquire_apply_release(self):
        for n in (2,3):
            for where in ("before","after"):
                with tempfile.TemporaryDirectory() as tmp:
                    root=Path(tmp);setup(root,n)
                    self.assertEqual(claim(root,"w",1),"out_of_order")
                    self.cut(root,"claim","r",0,where)
                    self.assertEqual(inspect(root,0)[1].get("r"),"held" if where=="after" else None)
                    self.assertEqual(claim(root,"r",0),"held")
                    self.assertEqual(claim(root,"w",0),"busy")
                    self.assertEqual(activate(root,"r",n),"blocked")
                    self.assertEqual(read_sample(root,0),"blocked")
                    self.assertEqual(release(root,"r",0),"blocked")
                    for i in range(1,n):self.assertEqual(claim(root,"r",i),"held")
                    self.assertEqual(activate(root,"r",n),"active")
                    for i in range(n):self.assertEqual(read_sample(root,i),"sampled")
                    self.assertEqual(finish_read(root,n),(100,)+(0,)*(n-1))
                    self.cut(root,"release","r",0,where)
                    self.assertEqual(inspect(root,0)[1]["r"],"released" if where=="after" else "held")
                    self.assertEqual(release(root,"r",0),"released")
                    self.assertEqual(local_claim(root,"r",0),"released")
                    self.assertEqual(claim(root,"w",0),"held")
                    self.assertEqual(claim(root,"w",1),"busy")
                    for i in range(1,n):
                        self.assertEqual(release(root,"r",i),"released")
                        self.assertEqual(claim(root,"w",i),"held")
                    self.assertEqual(activate(root,"w",n),"commit")
                    self.cut(root,"apply","w",0,where)
                    self.assertEqual(inspect(root,0)[2],int(where=="after"))
                    self.assertEqual(apply(root,0),"applied")
                    self.assertEqual(finish_write(root,n),"blocked")
                    self.assertEqual(release(root,"w",0),"blocked")
                    for i in range(1,n):self.assertEqual(apply(root,i),"applied")
                    self.assertEqual(finish_write(root,n),"done")
                    for i in range(n):self.assertEqual(release(root,"w",i),"released")
                    self.assertEqual(tuple(inspect(root,i)[0] for i in range(n)),(93,7)+(0,)*(n-2))
                    self.assertTrue(all(inspect(root,i)[2]==1 for i in range(n)))
        print("PARTIAL_RESERVATION_CRASH_PASS cuts=12 configurations=2 guest_atto=0")
    def test_competing_first_acquisition_and_abort_tombstones(self):
        for _ in range(16):
            with tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);setup(root,3);gate=Barrier(2)
                def contend(op):
                    gate.wait(timeout=5)
                    return claim(root,op,0)
                with ThreadPoolExecutor(max_workers=2) as pool:
                    a=pool.submit(contend,"r");b=pool.submit(contend,"w")
                    results=[a.result(timeout=10),b.result(timeout=10)]
                self.assertEqual(sorted(results),["busy","held"])
                winner="r" if results[0]=="held" else "w";loser="w" if winner=="r" else "r"
                self.assertEqual(transition(root,winner,"acquire","abort"),"abort")
                for i in range(3):
                    self.assertEqual(release(root,winner,i),"released")
                    self.assertEqual(local_claim(root,winner,i),"released")
                    self.assertEqual(claim(root,loser,i),"held")
                self.assertEqual(activate(root,loser,3),"active" if loser=="r" else "commit")
        print("PARTIAL_RESERVATION_CONTENTION_PASS trials=16 guest_atto=0")

if __name__=="__main__":
    if len(sys.argv)>1 and sys.argv[1]=="child":
        _,_,p,verb,op,i,where=sys.argv
        def cut(point):
            if point==where:os.kill(os.getpid(),signal.SIGKILL)
        if verb=="claim":claim(Path(p),op,int(i),cut)
        elif verb=="release":release(Path(p),op,int(i),cut)
        elif verb=="apply":apply(Path(p),int(i),cut)
        elif verb=="activate":activate(Path(p),op,int(i),cut)
        elif verb=="finish_write":finish_write(Path(p),int(i),cut)
        elif verb=="finish_read":finish_read(Path(p),int(i),cut)
        sys.exit(99)
    if len(sys.argv)>1 and sys.argv[1]=="recover":
        _,_,p,op,wanted=sys.argv
        def checkpoint(point):
            if point==wanted:os.kill(os.getpid(),signal.SIGKILL)
        print(json.dumps(recover_decided(Path(p),op,checkpoint)))
        sys.exit(0)
    if len(sys.argv)>1 and sys.argv[1]=="history":
        _,_,p,op,n=sys.argv
        print(json.dumps(process_history(Path(p),op,int(n))))
        sys.exit(0)
    unittest.main()
