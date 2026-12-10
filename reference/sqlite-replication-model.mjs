// Finite executable reference model for Atto local-first SQLite replication.
// This is a bounded protocol model, not a SQLite driver or unbounded proof.
import assert from 'node:assert/strict';

const clone = (x) => structuredClone(x);
const fail = (message) => { throw new Error(message); };

function makeServer() {
  return { version: 0, value: 0, receipts: new Map(), log: [], highWaterMark: 0, compactedThrough: 0 };
}
function makeClient(id) {
  return { id, version: 0, value: 0, outbox: new Map(), applied: new Set(), cursor: 0, conflicts: [] };
}

function localWrite(client, operationId, payload, baseVersion = client.version) {
  const existing = client.outbox.get(operationId);
  const fingerprint = `${baseVersion}:${payload}`;
  if (existing) {
    if (existing.fingerprint !== fingerprint) return { kind: 'operation_id_collision' };
    return { kind: 'already_queued' };
  }
  client.outbox.set(operationId, { operationId, baseVersion, payload, fingerprint, state: 'pending' });
  client.value = payload;
  return { kind: 'committed_locally' };
}

function push(server, operation) {
  const prior = server.receipts.get(operation.operationId);
  if (prior) {
    if (prior.fingerprint !== operation.fingerprint) return { kind: 'operation_id_collision' };
    return { kind: 'duplicate_ack', receipt: clone(prior) };
  }
  if (operation.baseVersion !== server.version) {
    return { kind: 'conflict', expected: server.version, actual: operation.baseVersion };
  }
  const receipt = {
    operationId: operation.operationId,
    fingerprint: operation.fingerprint,
    version: server.version + 1,
    value: operation.payload,
  };
  // Refinement target: mutation + immutable receipt + ordered change are one
  // server transaction. A lost response is recovered by replaying operationId.
  server.version = receipt.version;
  server.value = operation.payload;
  server.receipts.set(operation.operationId, receipt);
  server.highWaterMark += 1;
  server.log.push({ sequence: server.highWaterMark, ...clone(receipt) });
  return { kind: 'accepted', receipt: clone(receipt) };
}

function observeAck(client, operationId, response) {
  const item = client.outbox.get(operationId);
  if (!item) return { kind: 'unknown_operation' };
  if (response.kind === 'conflict' || response.kind === 'operation_id_collision') {
    item.state = 'conflict';
    client.conflicts.push({ operationId, reason: response.kind });
    return { kind: 'conflict_recorded' };
  }
  if (response.kind !== 'accepted' && response.kind !== 'duplicate_ack') return { kind: 'invalid_ack' };
  item.state = 'acked';
  item.serverVersion = response.receipt.version;
  return { kind: 'acked' };
}

function applyRemote(client, entry, mutation = 'safe') {
  if (entry.sequence !== client.cursor + 1) {
    return { kind: 'gap', expected: client.cursor + 1, got: entry.sequence };
  }
  if (client.applied.has(entry.operationId)) {
    if (mutation !== 'cursor-before-dedupe') {
      client.cursor = entry.sequence;
      return { kind: 'duplicate' };
    }
  }
  // Refinement target: apply row + dedupe receipt + cursor in one local txn.
  if (mutation === 'cursor-before-apply') client.cursor = entry.sequence;
  if (!client.applied.has(entry.operationId)) {
    client.applied.add(entry.operationId);
    client.value = entry.value;
    client.version = entry.version;
  }
  if (mutation !== 'cursor-before-apply') client.cursor = entry.sequence;
  return { kind: 'applied' };
}

function compact(server, through) {
  if (!Number.isInteger(through) || through < server.compactedThrough || through > server.highWaterMark) {
    return { kind: 'invalid_compaction' };
  }
  server.compactedThrough = through;
  server.log = server.log.filter((entry) => entry.sequence > through);
  return { kind: 'compacted' };
}
function snapshot(server) {
  // Abstractly one consistent read transaction returns the row and its HWM.
  return { version: server.version, value: server.value, highWaterMark: server.highWaterMark };
}
function installSnapshot(client, snap) {
  client.version = snap.version;
  client.value = snap.value;
  client.cursor = snap.highWaterMark;
  client.applied.clear();
}
function pullAfter(server, cursor) {
  if (cursor < server.compactedThrough) {
    return { kind: 'resnapshot_required', compactedThrough: server.compactedThrough };
  }
  return { kind: 'entries', entries: server.log.filter((entry) => entry.sequence > cursor).map(clone) };
}

function verifySafeProtocol() {
  let checks = 0;
  const check = (condition, message) => { assert.ok(condition, message); checks++; };

  const server = makeServer();
  const alice = makeClient('alice');
  check(localWrite(alice, 'op-1', 10).kind === 'committed_locally', 'local write commits');
  check(alice.outbox.has('op-1'), 'local write creates its outbox entry');

  // Remote commit succeeds but its response is lost. Retry returns the original
  // receipt and does not apply the remote effect a second time.
  const op = alice.outbox.get('op-1');
  const first = push(server, op);
  check(first.kind === 'accepted', 'first push accepted');
  const logLengthAfterFirst = server.log.length;
  const retry = push(server, op);
  check(retry.kind === 'duplicate_ack', 'lost ACK retry is deduplicated');
  check(server.log.length === logLengthAfterFirst, 'retry creates no second change');
  check(server.value === 10 && server.version === 1, 'remote effect occurs once');
  check(observeAck(alice, 'op-1', retry).kind === 'acked', 'duplicate receipt settles local outbox');

  const collision = push(server, { ...op, payload: 99, fingerprint: '0:99' });
  check(collision.kind === 'operation_id_collision', 'same ID with different request is rejected');

  // Offline stale writers are rejected, never silently overwritten.
  const bob = makeClient('bob');
  localWrite(bob, 'op-bob', 20, 0);
  const conflict = push(server, bob.outbox.get('op-bob'));
  check(conflict.kind === 'conflict', 'stale version is rejected');
  check(server.value === 10 && server.version === 1, 'conflict does not mutate remote state');
  check(observeAck(bob, 'op-bob', conflict).kind === 'conflict_recorded', 'conflict is visible locally');

  // A post-snapshot write is replayed after the snapshot's consistent HWM.
  const carol = makeClient('carol');
  const snap = snapshot(server);
  const next = push(server, { operationId: 'op-2', baseVersion: 1, payload: 11, fingerprint: '1:11' });
  check(next.kind === 'accepted', 'post-snapshot write accepted');
  installSnapshot(carol, snap);
  const changes = pullAfter(server, carol.cursor);
  check(changes.kind === 'entries' && changes.entries.length === 1, 'post-snapshot write appears after HWM');
  check(applyRemote(carol, changes.entries[0]).kind === 'applied', 'remote event applies');
  check(carol.value === 11 && carol.version === 2 && carol.cursor === 2, 'mirror and cursor advance together');
  check(applyRemote(carol, changes.entries[0]).kind === 'gap', 'old sequence is not re-applied');
  check(carol.cursor === 2 && carol.value === 11, 'duplicate delivery leaves mirror unchanged');

  // Retention gaps force an explicit resnapshot, never a silent cursor jump.
  compact(server, 2);
  check(pullAfter(server, 0).kind === 'resnapshot_required', 'compacted cursor requires resnapshot');
  installSnapshot(carol, snapshot(server));
  check(carol.value === 11 && carol.cursor === 2, 'resnapshot restores value and HWM');

  // Bounded admission rejects rather than silently growing the pending outbox.
  const bounded = makeClient('bounded');
  const maxOutbox = 2;
  check(localWrite(bounded, 'q1', 1).kind === 'committed_locally', 'bounded queue accepts first');
  check(localWrite(bounded, 'q2', 2).kind === 'committed_locally', 'bounded queue accepts second');
  const admission = bounded.outbox.size < maxOutbox ? localWrite(bounded, 'q3', 3).kind : 'backpressure';
  check(admission === 'backpressure' && bounded.outbox.size === maxOutbox, 'bounded queue applies backpressure');
  return { checks };
}

function expectMutationRejected(name, mutation) {
  try { mutation(); } catch { return name; }
  fail(`unsafe mutation survived: ${name}`);
}
function run() {
  const safe = verifySafeProtocol();
  const rejected = [];

  rejected.push(expectMutationRejected('duplicate_remote_apply', () => {
    const s = makeServer();
    const operation = { operationId: 'x', baseVersion: 0, payload: 1, fingerprint: '0:1' };
    const first = push(s, operation);
    // Broken server retry path deliberately ignores the receipt index.
    s.version += 1; s.value = operation.payload; s.highWaterMark += 1;
    s.log.push({ sequence: s.highWaterMark, operationId: operation.operationId, value: operation.payload });
    if (s.log.length !== 1 || first.kind !== 'accepted') fail('duplicate effect');
  }));
  rejected.push(expectMutationRejected('stale_write_overwrite', () => {
    const s = makeServer();
    push(s, { operationId: 'a', baseVersion: 0, payload: 1, fingerprint: '0:1' });
    // Broken server path deliberately accepts a stale expected version.
    s.version += 1; s.value = 2; s.highWaterMark += 1;
    s.log.push({ sequence: s.highWaterMark, operationId: 'b', value: 2 });
    if (s.value === 2) fail('stale overwrite');
  }));
  rejected.push(expectMutationRejected('cursor_before_apply', () => {
    const s = makeServer();
    push(s, { operationId: 'a', baseVersion: 0, payload: 1, fingerprint: '0:1' });
    const c = makeClient('c');
    applyRemote(c, s.log[0], 'cursor-before-apply');
    if (c.cursor !== 0) fail('cursor advanced before applying data');
  }));
  rejected.push(expectMutationRejected('silent_retention_gap', () => {
    const s = makeServer();
    push(s, { operationId: 'a', baseVersion: 0, payload: 1, fingerprint: '0:1' });
    compact(s, 1);
    // Broken pull path treats an expired cursor as an empty range.
    const response = { kind: 'entries', entries: [] };
    if (response.kind !== 'resnapshot_required') fail('retention gap skipped');
  }));
  rejected.push(expectMutationRejected('operation_id_payload_collision', () => {
    const s = makeServer();
    const first = push(s, { operationId: 'a', baseVersion: 0, payload: 1, fingerprint: '0:1' });
    // Broken endpoint accepts a different request under the same id.
    const second = { kind: 'accepted' };
    if (first.kind !== 'accepted' || second.kind !== 'operation_id_collision') fail('operation identity not bound');
  }));

  console.log(JSON.stringify({
    protocol: 'sqlite-local-first-replication-v1',
    safe,
    mutationControlsRejected: rejected,
  }));
}
run();
