"""Independent Python canonical encoding / HMAC oracle versus actual C ABI."""
import ctypes as C
import hashlib
import hmac
import random
import struct
import sys

class Owner(C.Structure):
    _fields_ = [(k, C.c_uint64) for k in ('tenant', 'actor', 'incarnation', 'issuer')]
class Ticket(C.Structure):
    _fields_ = [(k, C.c_uint64) for k in ('gate_id', 'serial')]
class Event(C.Structure):
    _fields_ = [('operation_id', C.c_char_p), ('request_digest', C.c_uint8 * 32), ('record_key', C.c_char_p), ('version', C.c_int64), ('payload', C.c_void_p), ('payload_length', C.c_size_t)]
U8 = C.c_uint8 * 32
lib = C.CDLL(sys.argv[1])
lib.atto_receipt_tag.argtypes = [C.POINTER(C.c_uint8), C.c_char_p, Owner, Ticket, C.POINTER(Event), C.c_int64, C.POINTER(C.c_uint8)]
lib.atto_receipt_tag.restype = C.c_int
rng = random.Random(0xA770)
u = lambda x: struct.pack('>Q', x)
b = lambda x: u(len(x)) + x
vectors = open(sys.argv[2], "w", encoding="ascii") if len(sys.argv)>2 else None
for i in range(2048):
    ids = [rng.randrange(1, 2**63) for _ in range(8)]
    ids[5] = rng.randrange(1, 2**64)
    key, digest = rng.randbytes(32), rng.randbytes(32)
    stream = f'π/stream/{i}'.encode()
    op = f'id/{i}'.encode()
    record = f'key/雪/{i%17}'.encode()
    payload = rng.randbytes([0,1,31,32,255,1024,4096,8192][i%8])
    buf = C.create_string_buffer(payload)
    event = Event(op, U8.from_buffer_copy(digest), record, ids[6], C.cast(buf,C.c_void_p), len(payload))
    wire = b'AttoSQLiteReceipt/v1'+b(stream)+b''.join(map(u,ids[:6]))+b(op)+b(record)+u(ids[6])+digest+b(payload)+u(ids[7])
    expected = hmac.new(key,wire,hashlib.sha256).digest()
    tag = U8()
    assert lib.atto_receipt_tag(U8.from_buffer_copy(key),stream,Owner(*ids[:4]),Ticket(*ids[4:6]),C.byref(event),ids[7],tag)==1
    assert bytes(tag)==expected
    if vectors:
        fields = [key.hex(), stream.hex(), *map(str,ids[:6]), op.hex(), record.hex(), str(ids[6]), digest.hex(), payload.hex(), str(ids[7]), expected.hex()]
        vectors.write("\t".join(fields)+"\n")
if vectors: vectors.close()
print('PASS C/Python receipt differential: 2048 canonical envelopes, 4096 assertions')
