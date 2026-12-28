// Node trusted-host receipt encoder. Not a browser guest or a key provisioning API.
import { createHash, createHmac, timingSafeEqual } from 'node:crypto';
const I63 = (1n << 63n) - 1n, U64 = (1n << 64n) - 1n;
function positive(x, limit = I63) { return typeof x === 'bigint' && x > 0n && x <= limit; }
function number(x) { const b = Buffer.alloc(8); b.writeBigUInt64BE(x); return b; }
function binary(x, max, min=0) { return Buffer.isBuffer(x) && x.length >= min && x.length <= max; }
function text(x) { return binary(x,4096,1) && !x.includes(0); }
export function receiptTag(key, stream, owner, ticket, event, sequence) {
    if (!binary(key,32,32) || !text(stream) || !owner || !ticket || !event ||
        ![owner.tenant,owner.actor,owner.epoch,owner.issuer,ticket.gate,event.version,sequence].every(x => positive(x)) ||
        !positive(ticket.serial,U64) || !text(event.operation) || !text(event.record) ||
        !binary(event.digest,32,32) || !binary(event.payload,1<<20)) throw new TypeError('invalid receipt identity or size');
    const mac = createHmac('sha256',key);
    const u = x => mac.update(number(x));
    const b = x => { u(BigInt(x.length)); mac.update(x); };
    mac.update('AttoSQLiteReceipt/v1','ascii'); b(stream);
    for (const x of [owner.tenant,owner.actor,owner.epoch,owner.issuer,ticket.gate,ticket.serial]) u(x);
    b(event.operation); b(event.record); u(event.version); mac.update(event.digest); b(event.payload); u(sequence);
    return mac.digest();
}
export function receiptMatches(expected,received) {
    return binary(expected,32,32) && binary(received,32,32) && timingSafeEqual(expected,received);
}

// Compare only with an independently authenticated, persisted key commitment.
export function keyCommitment(key) {
    if (!binary(key,32,32)) throw new TypeError('key length');
    return createHash('sha256').update('AttoSQLiteAuthorityKey/v1\0','ascii').update(key).digest();
}
