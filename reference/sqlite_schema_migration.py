"""Disposable in-memory SQLite reference; not a shipping migration engine."""
import hashlib
import json
import re

KINDS = {"string": "TEXT", "i64": "INTEGER", "bytes": "BLOB"}


def ident(value):
    if type(value) is not str or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", value) or value.startswith("sqlite_"):
        raise ValueError("invalid identifier")
    return value


def quote(value):
    return '"' + ident(value) + '"'


def normalize(schema):
    if type(schema) is not dict or set(schema) != {"schema", "profile", "objects"} or schema["schema"] != "atto.schema-ir.scalar.v1" or schema["profile"] != "sqlite":
        raise ValueError("unsupported schema")
    objects = schema["objects"]
    if type(objects) is not list or len(objects) != 1:
        raise ValueError("exactly one table required")
    o = objects[0]
    if type(o) is not dict or set(o) != {"id", "name", "kind", "fields"} or o["kind"] != "table":
        raise ValueError("unsupported object")
    if type(o["fields"]) is not list or not 1 <= len(o["fields"]) <= 256:
        raise ValueError("unsupported field count")
    fields = []
    for f in o["fields"]:
        if type(f) is not dict or set(f) != {"id", "name", "type", "required", "nullable"} or f["required"] is not True or type(f["nullable"]) is not bool or type(f["type"]) is not str or f["type"] not in KINDS:
            raise ValueError("unsupported field")
        fields.append(dict(id=ident(f["id"]), name=ident(f["name"]), type=f["type"], required=True, nullable=f["nullable"]))
    for key in ("id", "name"):
        if len({f[key] for f in fields}) != len(fields):
            raise ValueError("duplicate field")
    return dict(schema=schema["schema"], profile="sqlite", objects=[dict(id=ident(o["id"]), name=ident(o["name"]), kind="table", fields=sorted(fields, key=lambda f: f["id"]))])


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")).hexdigest()


def column(f):
    return quote(f["name"]) + " " + KINDS[f["type"]] + ("" if f["nullable"] else " NOT NULL")


def require_disposable(conn):
    if any(name not in ("main", "temp") or path for _, name, path in conn.execute("PRAGMA database_list")) or conn.execute("SELECT count(*) FROM temp.sqlite_schema").fetchone()[0]:
        raise ValueError("only disposable pathless databases supported")


def inspect(conn, identities):
    """Read only; external identity map is explicit, never guessed from names."""
    require_disposable(conn)
    expected = normalize(identities)
    o = expected["objects"][0]
    entries = conn.execute("SELECT type,name,sql FROM main.sqlite_schema ORDER BY name").fetchall()
    if len(entries) != 1 or entries[0][:2] != ("table", o["name"]):
        raise ValueError("unmanaged or missing database objects")
    by_name = {f["name"]: f for f in o["fields"]}
    actual = []
    reverse = {v: k for k, v in KINDS.items()}
    for cid, name, typ, notnull, default, pk, hidden in conn.execute("SELECT * FROM pragma_table_xinfo(?) ORDER BY cid", (o["name"],)):
        if name not in by_name or typ not in reverse or default is not None or pk or hidden:
            raise ValueError("unsupported or unmapped column")
        actual.append(dict(id=by_name[name]["id"], name=name, type=reverse[typ], required=True, nullable=not bool(notnull)))
    ddl = "CREATE TABLE " + quote(o["name"]) + " (" + ", ".join(map(column, actual)) + ")"
    if entries[0][2] != ddl:
        raise ValueError("unsupported or noncanonical DDL")
    return normalize(dict(schema=expected["schema"], profile="sqlite", objects=[dict(o, fields=actual)]))


def plan(baseline, actual, desired, environment):
    b, a, d = map(normalize, (baseline, actual, desired))
    if b != a:
        raise ValueError("unexpected schema drift")
    old, new = a["objects"][0], d["objects"][0]
    if (old["id"], old["name"]) != (new["id"], new["name"]):
        raise ValueError("table evolution unsupported")
    before = {f["id"]: f for f in old["fields"]}
    after = {f["id"]: f for f in new["fields"]}
    occupied = {f["name"] for f in before.values()}
    if before.keys() - after.keys():
        raise ValueError("destructive change denied")
    sql = []
    prefix = "ALTER TABLE " + quote(old["name"])
    for key, f in after.items():
        p = before.get(key)
        if p is None:
            if not f["nullable"] or f["name"] in occupied:
                raise ValueError("addition requires explicit evolution")
            sql.append(prefix + " ADD COLUMN " + column(f))
        elif (p["type"], p["nullable"]) != (f["type"], f["nullable"]):
            raise ValueError("conversion requires explicit evolution")
        elif p["name"] != f["name"]:
            if f["name"] in occupied:
                raise ValueError("rename collision")
            sql.append(prefix + " RENAME COLUMN " + quote(p["name"]) + " TO " + quote(f["name"]))
    payload = dict(version=1, environment=ident(environment), baseline=digest(b), actual=digest(a), desired=digest(d), sql=sql)
    return dict(payload, plan_hash=digest(payload))


def apply(conn, baseline, desired, environment, approved):
    """Execute only regenerated SQL under an exclusive writer transaction."""
    if conn.in_transaction:
        raise ValueError("caller already in transaction")
    require_disposable(conn)
    conn.execute("BEGIN IMMEDIATE")
    try:
        actual = inspect(conn, baseline)
        fresh = plan(baseline, actual, desired, environment)
        if type(approved) is not dict or approved != fresh:
            raise ValueError("stale, altered or wrong-environment plan")
        for stmt in fresh["sql"]:
            conn.execute(stmt)
        if inspect(conn, desired) != normalize(desired):
            raise ValueError("postcondition failed")
        conn.execute("COMMIT")
        return dict(plan_hash=fresh["plan_hash"], verified_schema=fresh["desired"])
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
