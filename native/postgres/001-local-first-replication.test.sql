-- PostgreSQL integration assertions for 001-local-first-replication.sql
BEGIN;
DO $test$
DECLARE
  t uuid := '00000000-0000-4000-8000-000000000001';
  op uuid := '00000000-0000-4000-8000-000000000011';
  d bytea := decode(repeat('11', 32), 'hex');
  other_d bytea := decode(repeat('22', 32), 'hex');
  s text; rev bigint; seq bigint; n integer; snap jsonb;
BEGIN
  SELECT status, revision, change_sequence INTO s, rev, seq
    FROM atto_sync.apply_mutation(t, op, d, 'doc-1', 0, convert_to('one','UTF8'));
  IF s <> 'applied' OR rev <> 1 OR seq <> 1 THEN RAISE EXCEPTION 'first apply failed'; END IF;

  SELECT status, revision, change_sequence INTO s, rev, seq
    FROM atto_sync.apply_mutation(t, op, d, 'doc-1', 0, convert_to('one','UTF8'));
  IF s <> 'duplicate' OR rev <> 1 OR seq <> 1 THEN RAISE EXCEPTION 'idempotent replay failed'; END IF;

  SELECT status INTO s
    FROM atto_sync.apply_mutation(t, op, other_d, 'doc-1', 0, convert_to('tamper','UTF8'));
  IF s <> 'id_collision' THEN RAISE EXCEPTION 'operation digest collision was accepted'; END IF;

  SELECT status INTO s FROM atto_sync.apply_mutation(t,op,d,'doc-1',0,convert_to('bad','UTF8'));
  IF s IS DISTINCT FROM 'id_collision' THEN RAISE EXCEPTION 'same digest changed payload accepted'; END IF;
  SELECT status INTO s FROM atto_sync.apply_mutation(t,op,d,'other',0,convert_to('one','UTF8'));
  IF s IS DISTINCT FROM 'id_collision' THEN RAISE EXCEPTION 'same digest changed key accepted'; END IF;
  SELECT status INTO s FROM atto_sync.apply_mutation(t,op,d,'doc-1',1,convert_to('one','UTF8'));
  IF s IS DISTINCT FROM 'id_collision' THEN RAISE EXCEPTION 'same digest changed expected revision accepted'; END IF;
  SELECT status, revision INTO s, rev
    FROM atto_sync.apply_mutation(t, '00000000-0000-4000-8000-000000000012',
      other_d, 'doc-1', 0, convert_to('stale','UTF8'));
  IF s <> 'conflict' OR rev <> 1 THEN RAISE EXCEPTION 'stale revision was accepted'; END IF;

  SELECT count(*) INTO n FROM atto_sync.changes WHERE tenant_id=t;
  IF n <> 1 THEN RAISE EXCEPTION 'changefeed count mismatch'; END IF;

  SELECT high_water_mark, jsonb_array_length(snapshot_rows) INTO seq, n
    FROM atto_sync.read_snapshot(t);
  IF seq <> 1 OR n <> 1 THEN RAISE EXCEPTION 'snapshot/HWM consistency failed'; END IF;
  SELECT count(*) INTO n FROM atto_sync.read_changes(t, 0, 10);
  IF n <> 1 THEN RAISE EXCEPTION 'changefeed pull failed'; END IF;

  SELECT snapshot_rows INTO snap FROM atto_sync.read_snapshot('00000000-0000-4000-8000-000000000099');
  IF snap <> '[]'::jsonb THEN RAISE EXCEPTION 'empty tenant snapshot failed'; END IF;

  IF atto_sync.compact_changes(t, 1) <> 2 THEN RAISE EXCEPTION 'compaction floor failed'; END IF;
  SELECT status,revision,change_sequence INTO s,rev,seq FROM atto_sync.apply_mutation(t,op,d,'doc-1',0,convert_to('one','UTF8'));
  IF s IS DISTINCT FROM 'duplicate' OR rev IS DISTINCT FROM 1 OR seq IS DISTINCT FROM 1 THEN RAISE EXCEPTION 'post-compaction replay failed'; END IF;
  SELECT status INTO s FROM atto_sync.apply_mutation(t,op,d,'doc-1',0,convert_to('bad','UTF8'));
  IF s IS DISTINCT FROM 'id_collision' THEN RAISE EXCEPTION 'post-compaction payload collision accepted'; END IF;
  UPDATE atto_sync.operations SET request_key=NULL,request_payload_hash=NULL WHERE tenant_id=t AND operation_id=op;
  SELECT status INTO s FROM atto_sync.apply_mutation(t,op,d,'doc-1',0,convert_to('one','UTF8'));
  IF s IS DISTINCT FROM 'id_collision' THEN RAISE EXCEPTION 'legacy receipt without identity evidence accepted'; END IF;
  BEGIN
    PERFORM * FROM atto_sync.read_changes(t, 0, 10);
    RAISE EXCEPTION 'expired cursor was silently accepted';
  EXCEPTION WHEN SQLSTATE '55000' THEN
    NULL;
  END;
END;
$test$;
ROLLBACK;
