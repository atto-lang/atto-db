"""Real SQLite host reference: strict table shape admission and pinned read cut."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

EXPECTED = ((0, 'id', 'INTEGER', 1, 0, 0), (1, 'note', 'TEXT', 0, 0, 0),
            (2, 'active', 'INTEGER', 1, 0, 0), (3, 'total', 'REAL', 1, 0, 0))
DDL = 'CREATE TABLE orders(id INTEGER NOT NULL, note TEXT, active INTEGER NOT NULL, total REAL NOT NULL) STRICT'


def attest(db):
    if not db.in_transaction:
        raise ValueError('transaction required')
    if any(r[1] not in ('main', 'temp') for r in db.execute('PRAGMA database_list')):
        raise ValueError('attached schema')
    if db.execute('SELECT 1 FROM temp.sqlite_schema LIMIT 1').fetchone():
        raise ValueError('temporary schema')
    tables = [r for r in db.execute('PRAGMA main.table_list') if r[1] == 'orders']
    if tables != [('main', 'orders', 'table', 4, 0, 1)]:
        raise ValueError('table shape')
    rows = tuple((cid, name, kind, notnull, int(default is not None), hidden)
                 for cid, name, kind, notnull, default, pk, hidden in db.execute(
                     'SELECT cid,name,type,"notnull",dflt_value,pk,hidden FROM pragma_table_xinfo(?,\'main\') ORDER BY cid', ('orders',)))
    if rows != EXPECTED:
        raise ValueError('column shape')


def admitted_read(db):
    db.execute('BEGIN')
    try:
        attest(db)
        return db.execute('SELECT id,note,active,total FROM orders ORDER BY id').fetchall()
    finally:
        db.execute('ROLLBACK')


class PhysicalSchema(unittest.TestCase):
    def test_shape_matrix(self):
        variants = [
            DDL, DDL.removesuffix(' STRICT'), DDL.replace('note TEXT', 'note BLOB'),
            DDL.replace('note TEXT', 'note TEXT NOT NULL'), DDL.replace('id INTEGER NOT NULL', 'id INTEGER'),
            DDL.replace('note TEXT', 'note TEXT DEFAULT NULL'), DDL.replace('note TEXT', 'memo TEXT'),
            DDL.replace('note TEXT, active INTEGER NOT NULL', 'active INTEGER NOT NULL, note TEXT'),
            DDL.replace('total REAL NOT NULL', 'total REAL NOT NULL, extra TEXT'),
            DDL.replace('note TEXT', 'note TEXT GENERATED ALWAYS AS (\'x\') VIRTUAL'),
            DDL.replace('orders(', 'other('),
            'CREATE VIEW orders AS SELECT 1 id, NULL note, 1 active, 1.0 total',
            DDL.replace('id INTEGER NOT NULL', 'id INTEGER NOT NULL PRIMARY KEY').replace(' STRICT', ' STRICT, WITHOUT ROWID'),
        ]
        for i, ddl in enumerate(variants):
            with self.subTest(i=i), closing(sqlite3.connect(':memory:', isolation_level=None)) as db:
                db.execute(ddl)
                if i == 0:
                    self.assertEqual(admitted_read(db), [])
                else:
                    with self.assertRaises(ValueError):
                        admitted_read(db)
                self.assertFalse(db.in_transaction)
        print('PASS 13 physical schema variants (one admitted, twelve rejected)')

    def test_namespace_and_transaction(self):
        with closing(sqlite3.connect(':memory:', isolation_level=None)) as db:
            db.execute(DDL)
            with self.assertRaises(ValueError): attest(db)
            db.execute('CREATE TEMP TABLE orders(id INTEGER)')
            with self.assertRaisesRegex(ValueError, 'temporary'): admitted_read(db)
            db.execute('DROP TABLE temp.orders')
            db.execute("ATTACH DATABASE ':memory:' AS other")
            with self.assertRaisesRegex(ValueError, 'attached'): admitted_read(db)
            db.execute('DETACH DATABASE other')
            self.assertEqual(admitted_read(db), [])

    def test_pinned_wal_cut(self):
        with tempfile.TemporaryDirectory() as tmp, closing(sqlite3.connect(Path(tmp)/'db', isolation_level=None)) as reader, closing(sqlite3.connect(Path(tmp)/'db', isolation_level=None)) as writer:
            self.assertEqual(reader.execute('PRAGMA journal_mode=WAL').fetchone()[0], 'wal')
            writer.execute(DDL)
            writer.execute('INSERT INTO orders VALUES(1,NULL,1,9.5)')
            reader.execute('BEGIN')
            try:
                attest(reader)
                writer.execute('ALTER TABLE orders ADD COLUMN extra TEXT')
                writer.execute('INSERT INTO orders VALUES(2,\'new\',0,2.5,NULL)')
                self.assertEqual(reader.execute('SELECT * FROM orders').fetchall(), [(1,None,1,9.5)])
                attest(reader)
            finally:
                reader.execute('ROLLBACK')
            with self.assertRaises(ValueError): admitted_read(reader)
            self.assertFalse(reader.in_transaction)
            self.assertEqual(writer.execute('PRAGMA integrity_check').fetchone(), ('ok',))

if __name__ == '__main__': unittest.main()
