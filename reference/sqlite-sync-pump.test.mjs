import {createPump} from './sqlite-sync-pump.mjs';
async function testPump(){
 const d="a".repeat(64),base={stream:"tenant/db",id:"op",key:"k",digest:d,version:1n,payload:new Uint8Array([1,2])};
 const cases=["applied","duplicate","conflict","unknown","bad-auth","verify-throws","wrong-stream","wrong-id","wrong-key","wrong-digest","wrong-version","bad-seq","throw","cancel","stale","ack-fail","volatile","oversize","busy","mutated-request"];
 let checks=0;const eq=(a,b)=>{checks++;if(a!==b)throw Error("expected "+b+" got "+a);};
 for(const mode of cases){
  let epoch=1,acks=0,calls=0,held=false;const signal={aborted:false},owner=1;
  const store={readDurableHead(o,limit){eq(o,1);eq(limit,2);held=true;const e=mode==="volatile"?null:{...base,payload:mode==="oversize"?new Uint8Array(3):base.payload.slice()};held=false;return e;},ackDurableHead(o,i,s){eq(held,false);eq(o,epoch);eq(i.id,base.id);eq(i.digest,d);eq(s,1n);if(mode==="ack-fail")return false;acks++;return true;}};
  let release;const gate=new Promise(r=>release=r);
  const transport={async push(req){calls++;eq(held,false);if(mode==="throw")throw Error("lost response");if(mode==="busy")await gate;if(mode==="cancel")signal.aborted=true;if(mode==="stale")epoch=2;if(mode==="mutated-request"){req.id="forged";req.payload[0]=99;}const rec={...base,sequence:1n,status:["duplicate","conflict","unknown"].includes(mode)?mode:"applied",auth:mode!=="bad-auth"};if(mode==="conflict"){rec.version=0n;rec.sequence=null;}if(mode==="wrong-stream")rec.stream="other";if(mode==="wrong-id")rec.id="other";if(mode==="wrong-key")rec.key="other";if(mode==="wrong-digest")rec.digest="b".repeat(64);if(mode==="wrong-version")rec.version=2n;if(mode==="bad-seq")rec.sequence=0n;return rec;}};
  const run=createPump({store,transport,verify:r=>{if(mode==="verify-throws")throw Error("verifier failure");return r.auth;},active:o=>o===epoch,maxPayloadBytes:2});
  const pending=run(owner,signal);if(mode==="busy"){eq(await run(owner,signal),"busy");release();}
  const wanted={applied:"synced",duplicate:"synced",conflict:"conflict",unknown:"unknown","bad-auth":"invalid","verify-throws":"invalid","wrong-stream":"invalid","wrong-id":"invalid","wrong-key":"invalid","wrong-digest":"invalid","wrong-version":"invalid","bad-seq":"invalid",throw:"unknown",cancel:"cancelled",stale:"stale","ack-fail":"unknown",volatile:"idle",oversize:"backpressure",busy:"synced","mutated-request":"synced"}[mode];
  eq(await pending,wanted);eq(acks,wanted==="synced"?1:0);eq(calls,["volatile","oversize"].includes(mode)?0:1);eq(base.payload[0],1);
 }
 return {cases:cases.length,assertions:checks};
}
console.log(JSON.stringify(await testPump()));
