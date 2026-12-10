import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { receiptTag, receiptMatches } from './sqlite-receipt-v1.mjs';
let count=0;
for (const line of readFileSync(process.argv[2],'ascii').trimEnd().split('\n')) {
    const [key,stream,tenant,actor,epoch,issuer,gate,serial,operation,record,version,digest,payload,sequence,expected] = line.split('\t');
    const b=x=>Buffer.from(x,'hex');
    const owner={tenant:BigInt(tenant),actor:BigInt(actor),epoch:BigInt(epoch),issuer:BigInt(issuer)};
    const ticket={gate:BigInt(gate),serial:BigInt(serial)};
    const event={operation:b(operation),record:b(record),version:BigInt(version),digest:b(digest),payload:b(payload)};
    const tag=receiptTag(b(key),b(stream),owner,ticket,event,BigInt(sequence));
    assert(receiptMatches(tag,b(expected)));const bad=Buffer.from(tag);bad[count%32]^=1;assert(!receiptMatches(tag,bad));
    assert.throws(()=>receiptTag(b(key),b(stream),owner,{...ticket,serial:Number(ticket.serial)},event,BigInt(sequence)),TypeError);
    assert.throws(()=>receiptTag(b(key),b(stream),owner,ticket,{...event,operation:Buffer.from([0])},BigInt(sequence)),TypeError);
    count++;
}
assert.equal(count,2048);
console.log(`PASS Node receipt parity: ${count} vectors, ${count*4} assertions (plus count check)`);
