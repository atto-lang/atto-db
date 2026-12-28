import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {keyCommitment,receiptMatches} from './sqlite-receipt-v1.mjs';
const rows=readFileSync(process.argv[2],'utf8').trim().split('\n');
assert.equal(rows.length,256);
for (const row of rows) {
    const [key,expected]=row.split(' ').map(x=>Buffer.from(x,'hex'));
    assert.ok(receiptMatches(keyCommitment(key),expected));
    expected[0]^=1;
    assert.ok(!receiptMatches(keyCommitment(key),expected));
}
assert.throws(()=>keyCommitment(Buffer.alloc(31)),TypeError);
console.log('PASS Node key commitments: 256 vectors, 512 comparisons, invalid length rejection');
