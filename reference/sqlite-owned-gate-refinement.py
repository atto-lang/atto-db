import ctypes as C, itertools, sqlite3, tempfile, os, sys
L=C.CDLL(os.path.abspath(sys.argv[1]))
U=C.c_uint64; I=C.c_int64; Z=C.c_size_t; P=C.c_void_p; S=C.c_char_p
class Owner(C.Structure): _fields_=[('tenant',U),('actor',U),('incarnation',U),('issuer',U)]
class Ticket(C.Structure): _fields_=[('gate_id',U),('serial',U)]
class Event(C.Structure): _fields_=[('operation_id',S),('digest',C.c_uint8*32),('key',S),('version',I),('payload',P),('length',Z)]
class Result(C.Structure): _fields_=[('status',C.c_int),('version',I),('sequence',I)]
for name,args in {'open':[Owner,U,S,C.POINTER(P)],'put':[P,Owner,S,C.POINTER(C.c_uint8),S,I,P,Z,I,I,C.POINTER(Result)],'begin':[P,Owner,Z,C.POINTER(Ticket),C.POINTER(Event)],'cancel':[P,Owner,Ticket],'finish':[P,Owner,Ticket,C.POINTER(Event),I,C.POINTER(C.c_int)],'retire':[P,Owner],'destroy':[C.POINTER(P),Owner]}.items():
 f=getattr(L,'atto_gate_'+name); f.argtypes=args; f.restype=C.c_int
L.atto_sqlite_free_outbox_event.argtypes=[C.POINTER(Event)]; L.atto_sqlite_free_outbox_event.restype=None
O=Owner(1,2,3,4); F=Owner(1,2,3,5); digest=(C.c_uint8*32)(1); buf=C.create_string_buffer(b'abc'); count=0; edges=0; checks=0
OK,FOREIGN,RETIRED,BUSY,STALE,CANCELLED,EXHAUSTED,STORE,INVALID,IDLE,PRESSURE=range(11)
def eq(got,want):
 global checks
 checks+=1
 assert got==want,(got,want,trace)
with tempfile.TemporaryDirectory(dir='/dev/shm' if os.path.isdir('/dev/shm') else None) as tmp:
 for trace in itertools.product(range(8),repeat=4):
  path=os.path.join(tmp,'db'); gate=P(); event=Event(); t=Ticket(); active=False; cancelled=False; retired=False; settled=False; r=Result(); ack=C.c_int()
  eq(L.atto_gate_open(O,count+1,os.fsencode(path),C.byref(gate)),OK)
  eq(L.atto_gate_put(gate,O,b'op',digest,b'key',0,C.cast(buf,P),3,2,8,C.byref(r)),OK);eq(r.status,0)
  db=sqlite3.connect(path)
  for a in trace:
   edges+=1
   if a in (0,7):
    q=Ticket(); e=Event(); limit=3 if a==0 else 2
    expected=RETIRED if retired else BUSY if active else IDLE if settled else PRESSURE if a==7 else OK
    eq(L.atto_gate_begin(gate,O,limit,C.byref(q),C.byref(e)),expected)
    if expected==OK: t=q;event=e;active=True;cancelled=False;eq(C.string_at(e.payload,e.length),b'abc')
   elif a==1:
    eq(L.atto_gate_cancel(gate,O,t),OK if active else STALE)
    if active: cancelled=True
   elif a in (2,3):
    expected=STALE if not active else CANCELLED if cancelled or retired else INVALID if a==3 else OK
    receipt=C.byref(event) if a==2 else None
    eq(L.atto_gate_finish(gate,O,t,receipt,9,C.byref(ack)),expected)
    if active:
     if expected==OK: eq(ack.value,0);settled=True
     L.atto_sqlite_free_outbox_event(C.byref(event));active=False
   elif a==4:
    eq(L.atto_gate_retire(gate,O),RETIRED if retired else OK);retired=True;cancelled=True
   elif a==5:
    q=Ticket();e=Event();eq(L.atto_gate_begin(gate,F,3,C.byref(q),C.byref(e)),FOREIGN)
   else:
    eq(L.atto_gate_finish(gate,O,Ticket(0,0),None,9,C.byref(ack)),STALE)
   eq(db.execute('SELECT (SELECT sum(acked) FROM outbox),(SELECT count(*) FROM sync_ack)').fetchone(),(int(settled),int(settled)))
  if not retired:eq(L.atto_gate_retire(gate,O),OK)
  if active:
   eq(L.atto_gate_destroy(C.byref(gate),O),BUSY)
   eq(L.atto_gate_finish(gate,O,t,None,9,C.byref(ack)),CANCELLED);L.atto_sqlite_free_outbox_event(C.byref(event))
  eq(L.atto_gate_destroy(C.byref(gate),O),OK);db.close();os.unlink(path);count+=1
print(f'PASS native gate refinement: {count} traces, {edges} transitions, {checks} assertions (tmpfs, bounded serial, actual C/SQLite)')
