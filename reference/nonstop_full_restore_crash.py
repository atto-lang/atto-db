"""Real child process exits during recovery; not device power-loss evidence."""
import multiprocessing as mp
import os
import tempfile
import unittest
from pathlib import Path
from nonstop_full_restore import connect, decode, digest, encode, restore


def child(path, raw, stage):
    db = connect(path)
    def trace(sql):
        if ((stage == 'receipt' and sql.startswith('INSERT INTO receipt')) or
            (stage == 'outbox' and sql.startswith('INSERT INTO outbox')) or
            (stage == 'commit' and sql == 'COMMIT')):
            os._exit(71)
    db.set_trace_callback(trace)
    result = restore(db, raw)
    os._exit(72 if result == 'installed' else 73)


class CrashTests(unittest.TestCase):
    def test_process_exit_and_recovery(self):
        ctx = mp.get_context('spawn')
        for stage in ('receipt', 'outbox', 'commit', 'after'):
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as temp:
                path = Path(temp)/'db'
                a = connect(path)
                first = encode(['a', 1, 'p', 1, [['x', 1, 1, 1]], ['x']])
                second = encode(['a', 2, 'b', 0, [['x', 1, 1, 1], ['y', -1, 2, 0]], ['x', 'y']])
                def authorize(raw):
                    actor,epoch,owner,_,rows,_ = decode(raw)
                    a.execute('INSERT OR REPLACE INTO authority VALUES(?,?,?,?,?)', (actor,epoch,owner,len(rows),digest(raw)))
                authorize(first)
                self.assertEqual(restore(a, first), 'installed')
                authorize(second)
                a.close()
                p = ctx.Process(target=child, args=(path,second,stage))
                p.start(); p.join(15)
                if p.is_alive():
                    p.kill(); p.join(); self.fail('child timeout')
                self.assertEqual(p.exitcode, 72 if stage == 'after' else 71)
                b = connect(path)
                try:
                    before = stage != 'after'
                    self.assertEqual(b.execute('SELECT epoch,version,value FROM projection').fetchone(), (1,1,1) if before else (2,2,0))
                    for table in ('receipt','outbox'):
                        self.assertEqual(b.execute('SELECT count(*) FROM '+table).fetchone(), (1 if before else 2,))
                    self.assertEqual(restore(b,second), 'installed' if before else 'duplicate')
                    self.assertEqual(b.execute('SELECT epoch,version,value FROM projection').fetchone(), (2,2,0))
                finally:
                    b.close()


if __name__ == '__main__':
    unittest.main(verbosity=2)
