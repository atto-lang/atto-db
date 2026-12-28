"""Host differential test; optional live PG17 numeric_send oracle."""
import os
import random
import struct
from dto_pg_numeric import encode, decode, MAX_COEFF


def independent(coefficient, scale):
    # Decimal text partition, not the arithmetic group algorithm in encode.
    text = str(abs(coefficient)).zfill(scale + 1)
    whole = text[:-scale] if scale else text
    fraction = text[-scale:] if scale else ""
    whole = "0" * ((-len(whole)) % 4) + whole
    fraction += "0" * ((-len(fraction)) % 4)
    digits = whole + fraction
    groups = [int(digits[i:i+4]) for i in range(0, len(digits), 4)]
    weight = len(whole) // 4 - 1
    while groups and groups[0] == 0:
        groups.pop(0); weight -= 1
    while groups and groups[-1] == 0:
        groups.pop()
    if not groups:
        weight = 0
    return struct.pack(">hhHH", len(groups), weight, 0x4000 if coefficient < 0 else 0, scale) + b"".join(struct.pack(">H", n) for n in groups)


def vectors():
    rng = random.Random(9127)
    values = [0, 1, -1, 9, -9, 10, 99, 9999, 10000, 10001, -10001, MAX_COEFF, -MAX_COEFF]
    for n in range(1, 128):
        values.extend((10**n - 1, 10**n, -(10**n), -(10**n - 1)))
    for c in values:
        for s in range(65):
            yield c, s
    for _ in range(12000):
        yield rng.randrange(-MAX_COEFF, MAX_COEFF + 1), rng.randrange(65)


def run():
    cases = list(vectors())
    for c, s in cases:
        data = encode(c, s)
        assert data == independent(c, s), (c, s)
        assert decode(data) == (c, s)
    # Denial corpus: every truncation for representative values, bad headers,
    # invalid groups, noncanonical encodings and off-profile coefficients.
    malformed = set()
    for c, s in cases[::137]:
        data = encode(c, s)
        malformed.update(data[:i] for i in range(len(data)))
        malformed.add(data + b"\0")
    malformed.update((struct.pack(">hhHHH", 1, 0, 0, 0, 10000),
                      struct.pack(">hhHH", 0, 1, 0, 0),
                      struct.pack(">hhHH", 0, 0, 0x4000, 2),
                      struct.pack(">hhHH", 0, 0, 0xc000, 0),
                      struct.pack(">hhHHH", 1, -1, 0, 0, 1),
                      struct.pack(">hhHHH", 1, 0, 0, 65, 1),
                      struct.pack(">hhHHHH", 2, 0, 0, 0, 0, 1),
                      struct.pack(">hhHHHH", 2, 1, 0, 0, 1, 0)))
    for data in malformed:
        try:
            decode(data)
        except ValueError:
            pass
        else:
            raise AssertionError(f"accepted invalid bytes {data.hex()}")
    for c, s in [(MAX_COEFF + 1, 0), (1, 65), (1, -1), (True, 0), (1, True)]:
        try:
            encode(c, s)
        except ValueError:
            pass
        else:
            raise AssertionError("admitted out-of-profile input")
    print(f"PG_NUMERIC_HOST_PASS cases={len(cases)} malformed={len(malformed)}")
    if os.environ.get("PG_NUMERIC_TEST_DSN"):
        import psycopg
        with psycopg.connect(os.environ["PG_NUMERIC_TEST_DSN"]) as conn:
            with conn.cursor() as cur:
                cur.execute("show server_version_num")
                assert 170000 <= int(cur.fetchone()[0]) < 180000
                # Parameterized text preserves scale without Decimal context rounding.
                selected = cases[::17]
                for c, s in selected:
                    digits = str(abs(c)).zfill(s + 1)
                    value = ("-" if c < 0 else "") + (digits[:-s] + "." + digits[-s:] if s else digits)
                    cur.execute("select pg_catalog.numeric_send(%s::numeric)", (value,))
                    assert bytes(cur.fetchone()[0]) == encode(c, s), (c, s)
                print(f"PG17_NUMERIC_SEND_PASS cases={len(selected)}")


if __name__ == "__main__":
    run()
