"""Atomic recovery installation into a local SQLite projection; trusted authority only."""
import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

LIMIT = 32768
MAX = (1 << 63) - 1


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def image(actor, epoch, version, value):
    return json.dumps([actor, epoch, version, value], separators=(',', ':')).encode('ascii')


def open_db(path):
    db = sqlite3.connect(path, isolation_level=None, timeout=5)
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('PRAGMA synchronous=FULL')
    db.executescript('''CREATE TABLE IF NOT EXISTS authority(actor TEXT PRIMARY KEY, epoch INTEGER NOT NULL, version INTEGER NOT NULL, digest TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS projection(actor TEXT PRIMARY KEY, epoch INTEGER NOT NULL, version INTEGER NOT NULL, image BLOB NOT NULL);''')
    return db


def install(db, actor, epoch, version, raw, fault=False):
    if type(raw) is not bytes or len(raw) > LIMIT or type(actor) is not str or not actor or len(actor) > 128:
        return 'invalid'
    if type(epoch) is not int or not 1 <= epoch <= MAX or type(version) is not int or not 0 <= version <= MAX:
        return 'invalid'
    try:
        fields = json.loads(raw.decode('ascii'))
        if type(fields) is not list or len(fields) != 4:
            return 'invalid'
        a, e, v, value = fields
        if a != actor or type(e) is not int or e != epoch or type(v) is not int or v != version or type(value) is not int or not -MAX <= value <= MAX:
            return 'invalid'
        if image(a, e, v, value) != raw:
            return 'invalid'
    except (ValueError, UnicodeError, RecursionError, OverflowError, TypeError):
        return 'invalid'
    db.execute('BEGIN IMMEDIATE')
    try:
        expected = db.execute('SELECT epoch,version,digest FROM authority WHERE actor=?', (actor,)).fetchone()
        old = db.execute('SELECT epoch,version,image FROM projection WHERE actor=?', (actor,)).fetchone()
        if expected != (epoch, version, digest(raw)):
            result = 'stale-or-untrusted'
        elif old and (old[0] > epoch or old[1] > version):
            result = 'rollback'
        elif old and old[:2] == (epoch, version):
            result = 'duplicate' if old[2] == raw else 'conflict'
        else:
            db.execute('INSERT INTO projection VALUES(?,?,?,?) ON CONFLICT(actor) DO UPDATE SET epoch=excluded.epoch,version=excluded.version,image=excluded.image', (actor, epoch, version, raw))
            if fault:
                raise RuntimeError('injected before commit')
            result = 'installed'
        db.execute('COMMIT')
        return result
    except BaseException:
        if db.in_transaction:
            db.execute('ROLLBACK')
        raise


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'db'
        self.a = open_db(self.path)
        self.b = open_db(self.path)
        self.addCleanup(self.a.close)
        self.addCleanup(self.b.close)
        self.raw = image('a', 2, 3, 7)
        self.a.execute('INSERT INTO authority VALUES(?,?,?,?)', ('a', 2, 3, digest(self.raw)))

    def state(self):
        return self.b.execute('SELECT epoch,version,image FROM projection WHERE actor=?', ('a',)).fetchone()

    def test_commit_duplicate(self):
        self.assertEqual(install(self.a, 'a', 2, 3, self.raw), 'installed')
        self.assertEqual(install(self.b, 'a', 2, 3, self.raw), 'duplicate')
        self.assertEqual(self.state(), (2, 3, self.raw))

    def test_stale_and_tampered(self):
        for e, v, raw in [(1, 3, image('a', 1, 3, 7)), (2, 2, image('a', 2, 2, 7)), (2, 3, image('a', 2, 3, 8))]:
            self.assertEqual(install(self.a, 'a', e, v, raw), 'stale-or-untrusted')
        self.assertIsNone(self.state())

    def test_rollback_and_reopen(self):
        with self.assertRaises(RuntimeError):
            install(self.a, 'a', 2, 3, self.raw, True)
        self.assertIsNone(self.state())
        self.assertEqual(install(self.b, 'a', 2, 3, self.raw), 'installed')
        db = open_db(self.path)
        try:
            self.assertEqual(install(db, 'a', 2, 3, self.raw), 'duplicate')
        finally:
            db.close()

    def test_authority_advance(self):
        self.assertEqual(install(self.a, 'a', 2, 3, self.raw), 'installed')
        raw = image('a', 3, 4, 8)
        self.b.execute('UPDATE authority SET epoch=3,version=4,digest=? WHERE actor=?', (digest(raw), 'a'))
        self.assertEqual(install(self.a, 'a', 2, 3, self.raw), 'stale-or-untrusted')
        self.assertEqual(install(self.a, 'a', 3, 4, raw), 'installed')
        self.assertEqual(self.state(), (3, 4, raw))

    def test_malformed_and_local_rollback(self):
        for raw in [b'null', b'['*2000+b']'*2000, b'x'*(LIMIT+1), b'["a",2,3,true]', self.raw+b' ']:
            self.assertEqual(install(self.a, 'a', 2, 3, raw), 'invalid')
        self.a.execute('INSERT INTO projection VALUES(?,?,?,?)', ('a', 3, 4, image('a', 3, 4, 8)))
        self.assertEqual(install(self.b, 'a', 2, 3, self.raw), 'rollback')
        self.assertEqual(self.state()[:2], (3, 4))


if __name__ == '__main__':
    unittest.main(verbosity=2)
