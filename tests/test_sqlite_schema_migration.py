import copy
import sqlite3
import unittest
from reference.sqlite_schema_migration import apply, digest, inspect, normalize, plan


def field(i, name, kind="string", nullable=False):
    return dict(id=i, name=name, type=kind, required=True, nullable=nullable)


def schema(fields):
    return dict(schema="atto.schema-ir.scalar.v1", profile="sqlite", objects=[dict(id="users", name="users", kind="table", fields=fields)])


class FailSecondAlter(sqlite3.Connection):
    count = 0

    def execute(self, sql, parameters=()):
        if sql.startswith("ALTER TABLE"):
            self.count += 1
            if self.count == 2:
                raise sqlite3.OperationalError("injected failure")
        return super().execute(sql, parameters)


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.b = schema([field("id", "id", "i64"), field("name", "name")])
        self.d = schema([field("id", "id", "i64"), field("name", "display_name"), field("age", "age", "i64", True)])
        self.c = sqlite3.connect(":memory:")
        self.addCleanup(self.c.close)
        self.seed(self.c)

    @staticmethod
    def seed(c):
        c.execute('CREATE TABLE "users" ("id" INTEGER NOT NULL, "name" TEXT NOT NULL)')
        c.executemany('INSERT INTO users VALUES (?,?)', [(1,"Ada"), (2,"Grace")])
        c.commit()

    def make_plan(self):
        return plan(self.b, inspect(self.c, self.b), self.d, "test")

    def test_roundtrip_and_data_preservation(self):
        p = self.make_plan()
        self.assertEqual(len(p["sql"]), 2)
        receipt = apply(self.c, self.b, self.d, "test", p)
        self.assertEqual(receipt["plan_hash"], p["plan_hash"])
        self.assertEqual(inspect(self.c, self.d), normalize(self.d))
        self.assertEqual(self.c.execute('SELECT id,display_name,age FROM users ORDER BY id').fetchall(), [(1,"Ada",None),(2,"Grace",None)])
        self.assertEqual(plan(self.d, inspect(self.c,self.d), self.d,"test")["sql"], [])

    def test_deterministic_plan(self):
        d = copy.deepcopy(self.d)
        d["objects"][0]["fields"].reverse()
        self.assertEqual(self.make_plan(), plan(self.b,self.b,d,"test"))
        self.assertNotEqual(digest(normalize(self.b)), digest(normalize(self.d)))

    def test_canonical_hash_vectors(self):
        self.assertEqual(digest(normalize(self.b)), "bddde3ffb2851adb041a2e16f931af542f01569d2963ec1cba1c46b240d100be")
        self.assertEqual(digest(normalize(self.d)), "8a70ffa25d72a0e1fc940516fbe0adfa4942ea0577f3386aaf15291019a111f4")

    def test_explicit_autocommit_mode(self):
        if not hasattr(sqlite3, "LEGACY_TRANSACTION_CONTROL"):
            self.skipTest("requires Python 3.12 or later")
        c = sqlite3.connect(":memory:", autocommit=True)
        self.addCleanup(c.close)
        self.seed(c)
        p = plan(self.b, inspect(c,self.b),self.d,"test")
        apply(c,self.b,self.d,"test",p)
        self.assertFalse(c.in_transaction)
        self.assertEqual(inspect(c,self.d),normalize(self.d))

    def test_wrong_environment_and_tampering(self):
        p = self.make_plan()
        with self.assertRaises(ValueError):
            apply(self.c,self.b,self.d,"other",p)
        p["sql"] = ["DROP TABLE users"]
        with self.assertRaises(ValueError):
            apply(self.c,self.b,self.d,"test",p)
        self.assertEqual(inspect(self.c,self.b),normalize(self.b))

    def test_stale_schema(self):
        p = self.make_plan()
        self.c.execute('ALTER TABLE users ADD COLUMN drift TEXT')
        with self.assertRaises(ValueError):
            apply(self.c,self.b,self.d,"test",p)
        self.assertIn("drift", [r[1] for r in self.c.execute('PRAGMA table_info(users)')])

    def test_destructive_and_type_changes(self):
        for d in [schema([field("id","id","i64")]), schema([field("id","id","string"),field("name","name")]), schema([*self.b["objects"][0]["fields"],field("new","new")])]:
            with self.assertRaises(ValueError):
                plan(self.b,self.b,d,"test")

    def test_hidden_semantics_reject(self):
        self.c.execute('CREATE INDEX extra ON users(name)')
        with self.assertRaises(ValueError):
            inspect(self.c,self.b)
        self.c.execute('DROP INDEX extra')
        self.c.execute('DROP TABLE users')
        self.c.execute('CREATE TABLE "users" ("id" INTEGER NOT NULL, "name" TEXT NOT NULL CHECK(length(name)>0))')
        with self.assertRaises(ValueError):
            inspect(self.c,self.b)

    def test_rollback_on_failure(self):
        c = sqlite3.connect(":memory:", factory=FailSecondAlter)
        self.addCleanup(c.close)
        self.seed(c)
        with self.assertRaises(sqlite3.OperationalError):
            apply(c,self.b,self.d,"test",self.make_plan())
        self.assertEqual(inspect(c,self.b),normalize(self.b))
        self.assertEqual(c.execute('SELECT * FROM users ORDER BY id').fetchall(),[(1,"Ada"),(2,"Grace")])

    def test_reject_existing_transaction(self):
        self.c.execute('BEGIN')
        with self.assertRaises(ValueError):
            apply(self.c,self.b,self.d,"test",self.make_plan())
        self.assertTrue(self.c.in_transaction)
        self.c.rollback()


if __name__ == "__main__":
    unittest.main()
