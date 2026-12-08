BEGIN;
-- Separate trusted authority schema; legacy atto_sync is not an authority endpoint.
-- All writes serialize on the stream row. Caller uses authenticated principal,
-- restricted DB credentials and synchronous commit; no secret keys stored here.
CREATE SCHEMA IF NOT EXISTS atto_authority;
REVOKE ALL ON SCHEMA atto_authority FROM PUBLIC;
CREATE TABLE IF NOT EXISTS atto_authority.streams(
 stream bytea PRIMARY KEY CHECK(octet_length(stream) BETWEEN 1 AND 4096),
 max_ops bigint NOT NULL CHECK(max_ops>0), max_bytes bigint NOT NULL CHECK(max_bytes>0),
 generation integer NOT NULL CHECK(generation BETWEEN 1 AND 1024),
 tenant bigint, actor bigint, epoch bigint, issuer bigint, gate bigint,
 hwm bigint NOT NULL DEFAULT 0 CHECK(hwm>=0),
 used_bytes bigint NOT NULL DEFAULT 0 CHECK(used_bytes>=0)
);
CREATE TABLE IF NOT EXISTS atto_authority.keys(
 stream bytea REFERENCES atto_authority.streams, generation integer NOT NULL CHECK(generation BETWEEN 1 AND 1024),
 commitment bytea NOT NULL CHECK(octet_length(commitment)=32),
 PRIMARY KEY(stream,generation), UNIQUE(stream,commitment)
);
CREATE TABLE IF NOT EXISTS atto_authority.records(
 stream bytea REFERENCES atto_authority.streams,k bytea NOT NULL,v bigint NOT NULL CHECK(v>0),b bytea NOT NULL,
 PRIMARY KEY(stream,k)
);
CREATE TABLE IF NOT EXISTS atto_authority.ops(
 stream bytea REFERENCES atto_authority.streams,op bytea NOT NULL,k bytea NOT NULL,v bigint NOT NULL CHECK(v>0),
 d bytea NOT NULL CHECK(octet_length(d)=32),b bytea NOT NULL,seq bigint NOT NULL CHECK(seq>0),
 PRIMARY KEY(stream,op), UNIQUE(stream,seq)
);
CREATE OR REPLACE FUNCTION atto_authority.valid_text(b bytea) RETURNS boolean
LANGUAGE sql IMMUTABLE AS $$ SELECT coalesce(octet_length(b) BETWEEN 1 AND 4096 AND position(decode('00','hex') in b)=0,false) $$;
CREATE OR REPLACE FUNCTION atto_authority.configure(s bytea,g integer,c bytea,n bigint,b bigint) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE x atto_authority.streams%ROWTYPE; created integer;
BEGIN
 IF NOT atto_authority.valid_text(s) OR g IS NULL OR g NOT BETWEEN 1 AND 1024 OR c IS NULL OR octet_length(c)<>32 OR n IS NULL OR n<=0 OR b IS NULL OR b<=0 THEN RETURN 'invalid'; END IF;
 IF g=1 THEN
  INSERT INTO atto_authority.streams(stream,max_ops,max_bytes,generation) VALUES(s,n,b,1) ON CONFLICT DO NOTHING;
  GET DIAGNOSTICS created=ROW_COUNT;
  IF created=1 THEN INSERT INTO atto_authority.keys VALUES(s,1,c); END IF;
 END IF;
 SELECT * INTO x FROM atto_authority.streams WHERE stream=s FOR UPDATE;
 IF NOT FOUND OR x.max_ops<>n OR x.max_bytes<>b THEN RETURN 'configuration_mismatch'; END IF;
 IF x.generation<>g OR NOT EXISTS(SELECT 1 FROM atto_authority.keys WHERE stream=s AND generation=g AND commitment=c) THEN RETURN 'key_fenced'; END IF;
 RETURN 'ok';
END $$;
CREATE OR REPLACE FUNCTION atto_authority.claim(s bytea,g integer,c bytea,t bigint,a bigint,e bigint,i bigint,j bigint) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE x atto_authority.streams%ROWTYPE;
BEGIN
 IF t IS NULL OR a IS NULL OR e IS NULL OR i IS NULL OR j IS NULL OR least(t,a,e,i,j)<=0 THEN RETURN 'invalid'; END IF;
 SELECT * INTO x FROM atto_authority.streams WHERE stream=s FOR UPDATE;
 IF NOT FOUND OR x.generation IS DISTINCT FROM g OR NOT EXISTS(SELECT 1 FROM atto_authority.keys WHERE stream=s AND generation=g AND commitment=c) THEN RETURN 'key_fenced'; END IF;
 IF x.tenant IS NOT NULL THEN
  IF (x.tenant,x.actor,x.epoch,x.issuer,x.gate)=(t,a,e,i,j) THEN RETURN 'replayed'; END IF;
  IF (x.tenant,x.actor)<>(t,a) OR e<=x.epoch THEN RETURN 'fenced'; END IF;
 END IF;
 UPDATE atto_authority.streams SET tenant=t,actor=a,epoch=e,issuer=i,gate=j WHERE stream=s;
 RETURN 'ok';
END $$;
CREATE OR REPLACE FUNCTION atto_authority.rotate(s bytea,g integer,c bytea,ng integer,nc bytea) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE x atto_authority.streams%ROWTYPE;
BEGIN
 IF g IS NULL OR g NOT BETWEEN 1 AND 1024 OR ng IS NULL OR ng<>g+1 OR ng>1024 OR nc IS NULL OR octet_length(nc)<>32 THEN RETURN 'invalid'; END IF;
 SELECT * INTO x FROM atto_authority.streams WHERE stream=s FOR UPDATE;
 IF NOT FOUND OR x.generation<>g OR NOT EXISTS(SELECT 1 FROM atto_authority.keys WHERE stream=s AND generation=g AND commitment=c) THEN RETURN 'key_fenced'; END IF;
 IF EXISTS(SELECT 1 FROM atto_authority.keys WHERE stream=s AND commitment=nc) THEN RETURN 'key_reuse'; END IF;
 INSERT INTO atto_authority.keys VALUES(s,ng,nc);
 UPDATE atto_authority.streams SET generation=ng WHERE stream=s;
 RETURN 'ok';
END $$;
CREATE OR REPLACE FUNCTION atto_authority.apply(s bytea,g integer,c bytea,t bigint,a bigint,e bigint,i bigint,j bigint,
 p_op bytea,p_k bytea,p_v bigint,p_d bytea,p_b bytea)
RETURNS TABLE(status text,sequence bigint) LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE x atto_authority.streams%ROWTYPE; o atto_authority.ops%ROWTYPE; cur bigint; cost bigint; next_seq bigint;
BEGIN
 IF t IS NULL OR a IS NULL OR e IS NULL OR i IS NULL OR j IS NULL OR least(t,a,e,i,j)<=0 OR
 NOT atto_authority.valid_text(p_op) OR NOT atto_authority.valid_text(p_k) OR p_v IS NULL OR p_v<=0 OR
 p_d IS NULL OR octet_length(p_d)<>32 OR p_b IS NULL OR octet_length(p_b)>1048576 THEN
  RETURN QUERY SELECT 'invalid'::text,0::bigint; RETURN;
 END IF;
 SELECT * INTO x FROM atto_authority.streams WHERE stream=s FOR UPDATE;
 IF NOT FOUND OR x.generation IS DISTINCT FROM g OR NOT EXISTS(SELECT 1 FROM atto_authority.keys WHERE stream=s AND generation=g AND commitment=c) THEN
  RETURN QUERY SELECT 'key_fenced'::text,0::bigint; RETURN;
 END IF;
 IF (x.tenant,x.actor,x.epoch,x.issuer,x.gate) IS DISTINCT FROM (t,a,e,i,j) THEN
  RETURN QUERY SELECT 'fenced'::text,0::bigint; RETURN;
 END IF;
 SELECT * INTO o FROM atto_authority.ops WHERE stream=s AND op=p_op;
 IF FOUND THEN
  IF (o.k,o.v,o.d,o.b)=(p_k,p_v,p_d,p_b) THEN RETURN QUERY SELECT 'replayed'::text,o.seq;
  ELSE RETURN QUERY SELECT 'collision'::text,0::bigint; END IF; RETURN;
 END IF;
 SELECT v INTO cur FROM atto_authority.records WHERE stream=s AND k=p_k;
 IF coalesce(cur,0)<>p_v-1 THEN RETURN QUERY SELECT 'conflict'::text,0::bigint; RETURN; END IF;
 cost=octet_length(p_op)+octet_length(p_k)+32+octet_length(p_b);
 IF x.hwm>=x.max_ops OR cost>x.max_bytes-x.used_bytes OR x.hwm=9223372036854775807 THEN
  RETURN QUERY SELECT 'backpressure'::text,0::bigint; RETURN;
 END IF;
 next_seq=x.hwm+1;
 INSERT INTO atto_authority.ops VALUES(s,p_op,p_k,p_v,p_d,p_b,next_seq);
 INSERT INTO atto_authority.records VALUES(s,p_k,p_v,p_b) ON CONFLICT(stream,k) DO UPDATE SET v=excluded.v,b=excluded.b;
 UPDATE atto_authority.streams SET hwm=next_seq,used_bytes=used_bytes+cost WHERE stream=s;
 RETURN QUERY SELECT 'ok'::text,next_seq;
END $$;
REVOKE ALL ON ALL TABLES IN SCHEMA atto_authority FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA atto_authority FROM PUBLIC;

COMMIT;
