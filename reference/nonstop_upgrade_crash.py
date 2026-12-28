"""Process-exit migration tests, not device power loss or rolling upgrade evidence."""
import multiprocessing as mp
import os
import tempfile
import unittest
from pathlib import Path
from nonstop_log import ZERO, connect, entry
from nonstop_freshness import configure, local_rows
from nonstop_protocol_upgrade import migrate

SCOPE = 'actor:inc1'
STAGES = ('DELETE FROM fresh_vote', 'UPDATE meta SET term=', 'INSERT INTO protocol_upgrade', 'COMMIT', 'after')


def child(path, stage):
    db = connect(path, SCOPE, 'a')
    def trace(sql):
        if stage != 'after' and sql.startswith(stage):
            os._exit(71)
    db.set_trace_callback(trace)
    os._exit(72 if migrate(db, SCOPE, 'a', 1) == 'migrated' else 73)


class CrashTests(unittest.TestCase):
    def test_upgrade_process_exit(self):
        ctx = mp.get_context('spawn')
        for stage in STAGES:
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp)/'replica'
                db = connect(path,SCOPE,'a')
                configure(db)
                row = (1,1,'a',ZERO,'x',entry(SCOPE,1,'a',1,ZERO,'x'))
                db.execute('INSERT INTO log VALUES(?,?,?,?,?,?)',row)
                db.execute("UPDATE meta SET term=1,leader='a',committed=1")
                db.execute("INSERT INTO fresh_vote VALUES(1,1,'a',0,?)",(ZERO,))
                db.close()
                p = ctx.Process(target=child,args=(path,stage))
                p.start(); p.join(15)
                if p.is_alive():
                    p.kill(); p.join(); self.fail('child timeout')
                self.assertEqual(p.exitcode,72 if stage=='after' else 71)
                db = connect(path,SCOPE,'a')
                try:
                    committed = stage=='after'
                    self.assertEqual(local_rows(db),[row])
                    self.assertEqual(db.execute('SELECT term,leader,committed FROM meta').fetchone(),(1,'' if committed else 'a',1))
                    self.assertEqual(db.execute('SELECT count(*) FROM fresh_vote').fetchone(),(0 if committed else 1,))
                    policy = db.execute("SELECT name FROM sqlite_master WHERE name='protocol_upgrade'").fetchone()
                    self.assertEqual(bool(policy),committed)
                    self.assertEqual(migrate(db,SCOPE,'a',1),'duplicate' if committed else 'migrated')
                    self.assertEqual(db.execute('SELECT version,min_term FROM protocol_upgrade').fetchone(),(2,2))
                    self.assertEqual(local_rows(db),[row])
                finally:
                    db.close()


if __name__=='__main__': unittest.main(verbosity=2)
