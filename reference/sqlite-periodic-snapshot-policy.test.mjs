import {snapshotState,snapshotStep} from './sqlite-periodic-snapshot-policy.mjs';
function verifySnapshot(snapshotState,snapshotStep) {
 const policy={interval:3n,threshold:2n,retryBase:2n,retryCap:4n};
 const initial=snapshotState(policy,7n);let checks=0,edges=0,states=0;
 const assert=(x,m)=>{checks++;if(!x)throw Error(m);};
 const key=x=>JSON.stringify(x,(_,v)=>typeof v==="bigint"?v.toString():v);
 let layer=[initial],seen=new Set([key(initial)]);
 for(let depth=0;depth<8;depth++){
  const next=[];
  for(const s of layer){
   states++;
   for(const dt of [0n,1n,3n]){
    const now=s.now+dt,id=s.flight?.id??0n;
    const events=[{kind:"commit"},{kind:"poll"},{kind:"cancel",id,incarnation:7n},{kind:"finish",id,incarnation:7n,outcome:"published"},{kind:"finish",id,incarnation:7n,outcome:"failed"},{kind:"finish",id,incarnation:8n,outcome:"published"},{kind:"finish",id:id+1n,incarnation:7n,outcome:"published"},{kind:"close"}];
    for(const ev of events){
     const e={...ev,now},r=snapshotStep(s,e),n=r.state;edges++;
     assert(n.durable>=s.durable&&n.durable<=n.committed,"watermark");
     assert((n.dirtySince===null)===(n.committed===n.durable),"dirty state");
     assert(n.delay>=policy.retryBase&&n.delay<=policy.retryCap,"retry bound");
     if(n.durable!==s.durable)assert(e.kind==="finish"&&e.outcome==="published"&&s.flight&&!s.flight.cancelled&&e.id===s.flight.id&&e.incarnation===7n&&n.durable===s.flight.cut,"only captured cut");
     if(r.status==="start")assert(!s.flight&&!s.closed&&s.committed>s.durable&&now>=s.retryAt&&(s.committed-s.durable>=policy.threshold||now-s.dirtySince>=policy.interval),"admission");
     if(s.flight&&e.kind==="poll")assert(n.flight===s.flight&&r.status!=="start","no overlap");
     if(r.status==="draining")assert(n.flight&&n.flight.cancelled&&n.flight.id===s.flight.id,"cancel drain");
     if(r.status==="stale")assert(n===s,"stale noninterference");
     if(r.status==="retry")assert(n.durable===s.durable&&n.retryAt===now+s.delay,"retry preserves dirty");
     if(s.closed)assert(n.closed&&r.status!=="start"&&n.committed===s.committed,"closed");
     const k=key(n);if(!seen.has(k)){seen.add(k);next.push(n);}
    }
   }
  }
  layer=next;
 }
 // Targeted boundary checks independent of reachability bound.
 let s=initial;const go=e=>{const r=snapshotStep(s,e);s=r.state;return r;};
 go({kind:"commit",now:0n});assert(go({kind:"poll",now:2n}).status==="not-due","early");
 const t=go({kind:"poll",now:3n}).ticket;assert(t.cut===1n,"periodic trigger");
 go({kind:"commit",now:4n});go({kind:"finish",now:5n,id:t.id,incarnation:7n,outcome:"published"});assert(s.durable===1n&&s.committed===2n,"write during copy");
 assert(go({kind:"poll",now:5n}).status==="start","dirty still due");
 const u=s.flight;go({kind:"cancel",now:5n,id:u.id,incarnation:7n});assert(go({kind:"poll",now:5n}).status==="busy","cancel cannot overlap");
 go({kind:"finish",now:6n,id:u.id,incarnation:7n,outcome:"published"});assert(s.durable===1n,"cancel no credit");
 assert(go({kind:"poll",now:7n}).status==="backoff","retry delay");
 assert(go({kind:"poll",now:8n}).status==="start","retry deadline");
 assert(go({kind:"poll",now:7n}).status==="invalid-clock","clock reversal");
 const max=18446744073709551615n;
 let boundary=Object.freeze({...initial,committed:max,durable:max-1n,dirtySince:0n});
 assert(snapshotStep(boundary,{kind:"commit",now:0n}).status==="exhausted","commit exhaustion");
 boundary=Object.freeze({...boundary,next:max});assert(snapshotStep(boundary,{kind:"poll",now:3n}).status==="exhausted","ticket exhaustion");
 assert(snapshotStep(Object.freeze({...initial,committed:1n,dirtySince:0n,retryAt:max}),{kind:"poll",now:max}).status==="exhausted","terminal clock does not spin");
 return {statesExplored:states,distinctStates:seen.size,transitions:edges,assertions:checks};
}
console.log(JSON.stringify(verifySnapshot(snapshotState,snapshotStep)));
