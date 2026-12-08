-- PostgreSQL 17+ reference receiver for Atto local-first replication v1.
-- Apply each call inside the caller's transaction. The function does not COMMIT.
CREATE SCHEMA IF NOT EXISTS atto_sync;

CREATE TABLE IF NOT EXISTS atto_sync.tenant_streams (
  tenant_id uuid PRIMARY KEY,
  high_water_mark bigint NOT NULL DEFAULT 0 CHECK (high_water_mark >= 0),
  minimum_sequence bigint NOT NULL DEFAULT 1 CHECK (minimum_sequence > 0)
);
ALTER TABLE atto_sync.tenant_streams ADD COLUMN IF NOT EXISTS minimum_sequence bigint NOT NULL DEFAULT 1 CHECK (minimum_sequence > 0);
CREATE TABLE IF NOT EXISTS atto_sync.records (
  tenant_id uuid NOT NULL,
  record_key text NOT NULL,
  revision bigint NOT NULL CHECK (revision > 0),
  payload bytea NOT NULL,
  PRIMARY KEY (tenant_id, record_key)
);
CREATE TABLE IF NOT EXISTS atto_sync.operations (
  tenant_id uuid NOT NULL,
  operation_id uuid NOT NULL,
  request_digest bytea NOT NULL CHECK (octet_length(request_digest) = 32),
  result_revision bigint NOT NULL CHECK (result_revision > 0),
  result_sequence bigint NOT NULL CHECK (result_sequence > 0),
  PRIMARY KEY (tenant_id, operation_id),
  UNIQUE (tenant_id, result_sequence)
);
-- Store independent replay identity even after changefeed compaction.
-- Pre-upgrade receipts lack this evidence and must fail closed on replay.
ALTER TABLE atto_sync.operations ADD COLUMN IF NOT EXISTS request_key text;
ALTER TABLE atto_sync.operations ADD COLUMN IF NOT EXISTS request_payload_hash bytea;
CREATE TABLE IF NOT EXISTS atto_sync.changes (
  tenant_id uuid NOT NULL,
  sequence bigint NOT NULL CHECK (sequence > 0),
  operation_id uuid NOT NULL,
  record_key text NOT NULL,
  revision bigint NOT NULL CHECK (revision > 0),
  payload bytea NOT NULL,
  PRIMARY KEY (tenant_id, sequence),
  UNIQUE (tenant_id, operation_id),
  FOREIGN KEY (tenant_id, operation_id)
    REFERENCES atto_sync.operations(tenant_id, operation_id)
);

CREATE OR REPLACE FUNCTION atto_sync.apply_mutation(
  p_tenant_id uuid,
  p_operation_id uuid,
  p_request_digest bytea,
  p_record_key text,
  p_expected_revision bigint,
  p_payload bytea
)
RETURNS TABLE(status text, revision bigint, change_sequence bigint)
LANGUAGE plpgsql
AS $function$
DECLARE
  v_digest bytea;
  v_key text;
  v_payload_hash bytea;
  v_revision bigint;
  v_sequence bigint;
  v_current_revision bigint := 0;
BEGIN
  IF p_tenant_id IS NULL OR p_operation_id IS NULL OR p_record_key IS NULL
     OR p_record_key = '' OR p_expected_revision IS NULL OR p_expected_revision < 0
     OR p_request_digest IS NULL OR octet_length(p_request_digest) <> 32
     OR p_payload IS NULL THEN
    RAISE EXCEPTION 'invalid Atto sync mutation' USING ERRCODE = '22023';
  END IF;

  -- A tenant stream row serializes allocation of ordered change sequence.
  INSERT INTO atto_sync.tenant_streams(tenant_id, high_water_mark)
  VALUES (p_tenant_id, 0)
  ON CONFLICT (tenant_id) DO NOTHING;
  PERFORM 1 FROM atto_sync.tenant_streams
   WHERE tenant_id = p_tenant_id FOR UPDATE;

  SELECT o.request_digest, o.result_revision, o.result_sequence, o.request_key, o.request_payload_hash
    INTO v_digest, v_revision, v_sequence, v_key, v_payload_hash
    FROM atto_sync.operations o
   WHERE o.tenant_id = p_tenant_id AND o.operation_id = p_operation_id;

  IF FOUND THEN
    IF v_digest = p_request_digest AND v_key = p_record_key
       AND v_revision - 1 = p_expected_revision AND v_payload_hash = sha256(p_payload) THEN
      RETURN QUERY SELECT 'duplicate'::text, v_revision, v_sequence;
    ELSE
      RETURN QUERY SELECT 'id_collision'::text, NULL::bigint, NULL::bigint;
    END IF;
    RETURN;
  END IF;

  SELECT r.revision INTO v_current_revision
    FROM atto_sync.records r
   WHERE r.tenant_id = p_tenant_id AND r.record_key = p_record_key
   FOR UPDATE;
  v_current_revision := COALESCE(v_current_revision, 0);

  IF v_current_revision <> p_expected_revision THEN
    RETURN QUERY SELECT 'conflict'::text, v_current_revision, NULL::bigint;
    RETURN;
  END IF;

  v_revision := v_current_revision + 1;
  UPDATE atto_sync.records
     SET revision = v_revision, payload = p_payload
   WHERE tenant_id = p_tenant_id AND record_key = p_record_key;
  IF NOT FOUND THEN
    INSERT INTO atto_sync.records(tenant_id, record_key, revision, payload)
    VALUES (p_tenant_id, p_record_key, v_revision, p_payload);
  END IF;

  UPDATE atto_sync.tenant_streams
     SET high_water_mark = high_water_mark + 1
   WHERE tenant_id = p_tenant_id
   RETURNING high_water_mark INTO v_sequence;

  INSERT INTO atto_sync.operations(
    tenant_id, operation_id, request_digest, result_revision, result_sequence, request_key, request_payload_hash
  ) VALUES (
    p_tenant_id, p_operation_id, p_request_digest, v_revision, v_sequence, p_record_key, sha256(p_payload)
  );
  INSERT INTO atto_sync.changes(
    tenant_id, sequence, operation_id, record_key, revision, payload
  ) VALUES (
    p_tenant_id, v_sequence, p_operation_id, p_record_key, v_revision, p_payload
  );

  RETURN QUERY SELECT 'applied'::text, v_revision, v_sequence;
END;
$function$;

-- A pull cursor older than the retained stream must trigger a snapshot.
CREATE OR REPLACE FUNCTION atto_sync.read_changes(
  p_tenant_id uuid,
  p_after_sequence bigint,
  p_limit integer DEFAULT 256
)
RETURNS TABLE(sequence_no bigint, operation_id uuid, record_key text, revision bigint, payload bytea)
LANGUAGE plpgsql
STABLE
AS $function$
DECLARE
  v_hwm bigint;
  v_minimum bigint;
BEGIN
  IF p_after_sequence IS NULL OR p_limit IS NULL OR p_after_sequence < 0 OR p_limit < 1 OR p_limit > 4096 THEN
    RAISE EXCEPTION 'invalid Atto sync cursor/page limit' USING ERRCODE = '22023';
  END IF;
  SELECT high_water_mark, minimum_sequence INTO v_hwm, v_minimum
    FROM atto_sync.tenant_streams WHERE tenant_id = p_tenant_id;
  IF NOT FOUND THEN
    RETURN;
  END IF;
  IF p_after_sequence < v_minimum - 1 THEN
    RAISE EXCEPTION 'snapshot required: cursor fell behind retained changefeed'
      USING ERRCODE = '55000';
  END IF;
  IF p_after_sequence > v_hwm THEN
    RAISE EXCEPTION 'cursor is ahead of tenant stream' USING ERRCODE = '22023';
  END IF;
  RETURN QUERY
  SELECT c.sequence, c.operation_id, c.record_key, c.revision, c.payload
    FROM atto_sync.changes c
   WHERE c.tenant_id = p_tenant_id AND c.sequence > p_after_sequence
   ORDER BY c.sequence
   LIMIT p_limit;
END;
$function$;


-- Consistent snapshot: records and the committed high-water mark come from
-- one PostgreSQL statement snapshot, including the empty-database case.
CREATE OR REPLACE FUNCTION atto_sync.read_snapshot(p_tenant_id uuid)
RETURNS TABLE(high_water_mark bigint, snapshot_rows jsonb)
LANGUAGE sql
STABLE
AS $function$
  SELECT COALESCE(h.high_water_mark, 0),
         COALESCE(
           jsonb_agg(
             jsonb_build_object(
               'record_key', r.record_key,
               'revision', r.revision,
               'payload_base64', encode(r.payload, 'base64')
             ) ORDER BY r.record_key
           ) FILTER (WHERE r.record_key IS NOT NULL),
           '[]'::jsonb
         )
    FROM (SELECT p_tenant_id AS tenant_id) t
    LEFT JOIN atto_sync.tenant_streams h ON h.tenant_id = t.tenant_id
    LEFT JOIN atto_sync.records r ON r.tenant_id = t.tenant_id
   GROUP BY h.high_water_mark;
$function$;


-- Advance the retention floor only after choosing a snapshot watermark.
-- Clients behind minimum_sequence - 1 must install a fresh snapshot.
CREATE OR REPLACE FUNCTION atto_sync.compact_changes(
  p_tenant_id uuid,
  p_through_sequence bigint
)
RETURNS bigint
LANGUAGE plpgsql
AS $function$
DECLARE
  v_hwm bigint;
  v_min bigint;
BEGIN
  IF p_tenant_id IS NULL OR p_through_sequence IS NULL OR p_through_sequence < 0 THEN
    RAISE EXCEPTION 'invalid compaction request' USING ERRCODE = '22023';
  END IF;
  SELECT high_water_mark, minimum_sequence INTO v_hwm, v_min
    FROM atto_sync.tenant_streams WHERE tenant_id = p_tenant_id
    FOR UPDATE;
  IF NOT FOUND THEN
    IF p_through_sequence = 0 THEN RETURN 1; END IF;
    RAISE EXCEPTION 'unknown tenant stream' USING ERRCODE = '22023';
  END IF;
  IF p_through_sequence = 9223372036854775807 OR p_through_sequence > v_hwm OR p_through_sequence < v_min - 1 THEN
    RAISE EXCEPTION 'invalid compaction watermark' USING ERRCODE = '22023';
  END IF;
  DELETE FROM atto_sync.changes
   WHERE tenant_id = p_tenant_id AND sequence <= p_through_sequence;
  UPDATE atto_sync.tenant_streams
     SET minimum_sequence = p_through_sequence + 1
   WHERE tenant_id = p_tenant_id;
  RETURN p_through_sequence + 1;
END;
$function$;
