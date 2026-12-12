"""Bounded abstract protocol model plus exhaustive real SQLite comparisons."""
from collections import deque
from itertools import product
import sqlite3
import unittest
from contextlib import closing
import test_sqlite_schema_migration as fixture
from test_sqlite_schema_migration import field, schema
from reference.sqlite_schema_migration import apply, inspect, normalize, plan


def explore(mutation=None):
    # (actual revision, verified baseline, writer, phase, two approved bases)
    initial = (0, 0, -1, 0, (-1, -1))
    seen = {initial}
    queue = deque([initial])
    edges = 0
    while queue:
        state = queue.popleft()
        a, b, owner, phase, approvals = state
        moves = []
        if owner == -1:
            if a < 3:
                moves.append(("drift", (a+1,b,-1,0,approvals)))
            for client in range(2):
                if a == b and a < 3:
                    new = list(approvals)
                    new[client] = a
                    moves.append(("plan", (a,b,-1,0,tuple(new))))
                if approvals[client] >= 0 and a < 3 and (approvals[client] == a == b or mutation == "stale"):
                    moves.append(("lock", (a,b,client,1,approvals)))
        else:
            if phase == 1:
                moves.append(("verify", (a,b,owner,2,approvals)))
            if phase == 2 or mutation == "unverified":
                moves.append(("commit", (a+1,a+1,-1,0,approvals)))
            moves.append(("abort", (a,a+1 if mutation == "abort_advance" else b,-1,0,approvals)))
        for action, nxt in moves:
            edges += 1
            if action == "commit" and not (owner >= 0 and phase == 2 and approvals[owner] == a == b and nxt[:2] == (a+1,a+1)):
                raise ValueError("invalid commit")
            if action not in ("commit", "drift") and nxt[:2] != state[:2]:
                raise ValueError("uncommitted state changed")
            if action == "drift" and not (owner == -1 and nxt[1] == b):
                raise ValueError("drift advanced baseline")
            if not (0 <= nxt[1] <= nxt[0] <= 3 and ((nxt[2] == -1) == (nxt[3] == 0))):
                raise ValueError("invalid state")
            if nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    return len(seen), edges


class ModelTests(unittest.TestCase):
    def test_bounded_protocol(self):
        states, edges = explore()
        self.assertGreater(states, 20)
        self.assertGreater(edges, states)
        for mutation in ("stale", "unverified", "abort_advance"):
            with self.assertRaises(ValueError):
                explore(mutation)
        print("model states/edges:", states, edges, "3 mutations rejected")

    def test_all_small_evolutions(self):
        accepted = rejected = 0
        for rename, add, nullable, remove, change_type in product((False, True), repeat=5):
            b = schema([field("id","id","i64"),field("name","name")])
            fields = [field("id","id","string" if change_type else "i64")]
            if not remove:
                fields.append(field("name","display_name" if rename else "name"))
            if add:
                fields.append(field("extra","extra","string",nullable))
            d = schema(fields)
            with closing(sqlite3.connect(":memory:")) as c:
                fixture.MigrationTests.seed(c)
                if remove or change_type or (add and not nullable):
                    with self.assertRaises(ValueError):
                        plan(b,inspect(c,b),d,"test")
                    self.assertEqual(inspect(c,b),normalize(b))
                    rejected += 1
                else:
                    p = plan(b,inspect(c,b),d,"test")
                    apply(c,b,d,"test",p)
                    self.assertEqual(inspect(c,d),normalize(d))
                    self.assertEqual(plan(d,inspect(c,d),d,"test")["sql"],[])
                    name = "display_name" if rename else "name"
                    self.assertEqual(c.execute("SELECT id,"+name+" FROM users ORDER BY id").fetchall(),[(1,"Ada"),(2,"Grace")])
                    accepted += 1

        self.assertEqual((accepted,rejected),(6,26))
        print("real SQLite evolutions:", accepted, "accepted;", rejected, "rejected")
