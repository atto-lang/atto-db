"""SQLite host reference for snapshot/changefeed semantics, not a guest API."""
import itertools
import sqlite3
import tempfile
import unittest
from pathlib import Path

SCHEMA = """
CREATE TABLE orders(id INTEGER PRIMARY KEY, amount INTEGER NOT NULL CHECK(amount >= 0));
CREATE TABLE changes(seq INTEGER PRIMARY KEY AUTOINCREMENT, id INTEGER NOT NULL, amount INTEGER);
CREATE TRIGGER inserted AFTER INSERT ON orders BEGIN
 INSERT INTO changes(id,amount) VALUES(new.id,new.amount); END;
CREATE TRIGGER updated AFTER UPDATE ON orders BEGIN
 INSERT INTO changes(id,amount) VALUES(new.id,new.amount); END;
CREATE TRIGGER deleted AFTER DELETE ON orders BEGIN
 INSERT INTO changes(id,amount) VALUES(old.id,NULL); END;
"""


def view(db):
    return dict(db.execute('SELECT id,amount FROM orders WHERE amount >= 10 ORDER BY id'))


def cut(db, after_rows=lambda: None):
    db.execute('BEGIN')
    try:
        rows = view(db)
        after_rows()
        seq = db.execute('SELECT COALESCE(MAX(seq),0) FROM changes').fetchone()[0]
        return rows, seq
    finally:
        db.execute('ROLLBACK')


def advance(rows, seq, batch):
    candidate = dict(rows)
    for next_seq, key, amount in batch:
        if next_seq != seq + 1:
            raise ValueError('resnapshot required')
        if amount is None or amount < 10:
            candidate.pop(key, None)
        else:
            candidate[key] = amount
        seq = next_seq
    return candidate, seq


def page(db, seq, limit):
    if not 1 <= limit <= 16:
        raise ValueError('invalid page limit')
    return db.execute('SELECT seq,id,amount FROM changes WHERE seq>? ORDER BY seq LIMIT ?',
                      (seq, limit)).fetchall()


class LiveCursorReference(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        path = Path(self.tmp.name) / 'test.sqlite'
        self.writer = sqlite3.connect(path, isolation_level=None)
        self.reader = sqlite3.connect(path, isolation_level=None)
        self.addCleanup(self.writer.close)
        self.addCleanup(self.reader.close)
        self.writer.execute('PRAGMA journal_mode=WAL')
        self.writer.executescript(SCHEMA)

    def change(self, key, amount, commit=True):
        self.writer.execute('BEGIN IMMEDIATE')
        if amount is None:
            self.writer.execute('DELETE FROM orders WHERE id=?', (key,))
        else:
            self.writer.execute('INSERT INTO orders VALUES(?,?) ON CONFLICT(id) DO UPDATE SET amount=excluded.amount', (key, amount))
        self.writer.execute('COMMIT' if commit else 'ROLLBACK')

    def test_consistent_cut_during_concurrent_commit(self):
        self.change(1, 10)
        rows, seq = cut(self.reader, lambda: self.change(2, 20))
        self.assertEqual((rows, seq), ({1: 10}, 1))
        self.assertEqual(advance(rows, seq, page(self.reader, seq, 1)), ({1: 10, 2: 20}, 2))

    def test_rollback_and_gap_fail_closed(self):
        self.change(1, 10)
        rows, seq = cut(self.reader)
        self.change(1, 20, False)
        self.assertEqual(page(self.reader, seq, 16), [])
        self.change(2, 20)
        self.change(3, 30)
        with self.assertRaisesRegex(ValueError, 'resnapshot'):
            advance(rows, seq, page(self.reader, seq + 1, 16))
        self.assertEqual(rows, {1: 10})
        for limit in (0, -1, 17):
            with self.assertRaises(ValueError):
                page(self.reader, seq, limit)

    def test_bounded_histories(self):
        actions = [(key, amount, commit) for key in (1, 2)
                   for amount in (None, 5, 10, 20) for commit in (False, True)]
        for history in itertools.product(actions, repeat=3):
            self.writer.execute('DELETE FROM orders')
            rows, seq = cut(self.reader)
            for action in history:
                self.change(*action)
                while batch := page(self.reader, seq, 1):
                    rows, seq = advance(rows, seq, batch)
                self.assertEqual(rows, view(self.reader), history)
                self.assertEqual((rows, seq), cut(self.reader), history)
        print('PASS: 4096 histories, 12288 mutation/rollback steps, 24576 comparisons')


if __name__ == '__main__':
    unittest.main()
