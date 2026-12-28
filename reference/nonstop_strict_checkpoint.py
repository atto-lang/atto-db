"""Strict checkpoint reference: trusted digest and live authority, no restore."""
import hashlib
import hmac
import json
import re

LIMIT = 64
MAX_BYTES = 32768
MAX = (1 << 63) - 1


def integer(x, low, high):
    return type(x) is int and low <= x <= high


def ident(x):
    return type(x) is str and re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', x) is not None


def canonical(x):
    return json.dumps(x, ensure_ascii=True, separators=(',', ':')).encode('ascii')


def decode(raw, digest, actor, epoch, owner, min_version):
    if type(raw) is not bytes or len(raw) > MAX_BYTES or type(digest) is not str or not re.fullmatch(r'[0-9a-f]{64}', digest):
        raise ValueError('encoding or size')
    if not hmac.compare_digest(hashlib.sha256(raw).hexdigest(), digest):
        raise ValueError('digest')
    if not ident(actor) or not ident(owner) or not integer(epoch, 1, MAX) or not integer(min_version, 0, LIMIT):
        raise ValueError('authority')
    try:
        data = json.loads(raw.decode('ascii'))
        if type(data) is not list or len(data) != 4:
            raise ValueError('shape')
        scope, head, rows, outbox = data
        if type(head) is not list or len(head) != 4 or type(rows) is not list or type(outbox) is not list:
            raise ValueError('shape')
        e, o, version, value = head
        if scope != actor or not integer(e, 1, MAX) or e != epoch or o != owner or not integer(version, min_version, LIMIT) or not integer(value, -LIMIT, LIMIT):
            raise ValueError('identity or prefix')
        if len(rows) != version or len(outbox) != version:
            raise ValueError('count')
        seen = set()
        total = 0
        for i, row in enumerate(rows, 1):
            if type(row) is not list or len(row) != 4:
                raise ValueError('receipt shape')
            command, delta, v, result = row
            if not ident(command) or command in seen or not integer(delta, -1, 1) or delta == 0 or not integer(v, i, i):
                raise ValueError('receipt identity')
            seen.add(command)
            total += delta
            if not integer(result, total, total):
                raise ValueError('receipt value')
        if any(type(r) is not list or len(r) != 1 or not ident(r[0]) for r in outbox):
            raise ValueError('outbox shape')
        if total != value or outbox != [[x] for x in sorted(seen)] or canonical(data) != raw:
            raise ValueError('state or canonical encoding')
        return version
    except (UnicodeError, RecursionError, OverflowError, TypeError) as exc:
        raise ValueError('malformed checkpoint') from exc


def selftest():
    import copy
    good = ['a', [2, 'b', 1, 1], [['x', 1, 1, 1]], [['x']]]
    def check(raw, expected=True, **kw):
        args = dict(actor='a', epoch=2, owner='b', min_version=1)
        args.update(kw)
        try:
            result = decode(raw, hashlib.sha256(raw).hexdigest(), **args)
        except ValueError:
            if expected:
                raise
        else:
            if not expected or result != 1:
                raise AssertionError('unexpected admission')
    check(canonical(good))
    count = 0
    for path, bads in [((1,0), [True, 2.0, 1, 3, MAX+1]), ((1,1), ['p', '', 3]), ((1,2), [True, 1.0, 0, 65]), ((1,3), [True, 1.0, 2]), ((2,0,0), ['', 'x'*129, [], 'x\n']), ((2,0,1), [True, 1.0, 0, 2]), ((2,0,2), [True, 1.0, 2]), ((2,0,3), [True, 1.0, 2]), ((3,0), [[], ['x','y'], ['y'], 'x'])]:
        for bad in bads:
            data = copy.deepcopy(good)
            obj = data
            for p in path[:-1]:
                obj = obj[p]
            obj[path[-1]] = bad
            check(canonical(data), False)
            count += 1
    for raw in [b' '*32769, b'['*2000+b']'*2000, b'null', b'\xff', canonical(good)+b' ', canonical(good)[:-1], b'{"x":1,"x":2}']:
        check(raw, False)
        count += 1
    for kw in [dict(actor='other'), dict(owner='p'), dict(epoch=1), dict(epoch=True), dict(min_version=2)]:
        check(canonical(good), False, **kw)
        count += 1
    try:
        decode(canonical(good), '0'*64, 'a', 2, 'b', 1)
    except ValueError:
        count += 1
    else:
        raise AssertionError('bad digest accepted')
    print(json.dumps({'valid': 1, 'rejected': count}))


if __name__ == '__main__':
    selftest()
