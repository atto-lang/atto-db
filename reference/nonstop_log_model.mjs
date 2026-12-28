// Finite immutable-log certificate intersection oracle.
function verify(){
 const initial={terms:[0,0,0],slots:[-1,-1,-1],acks:[0,0,0]};
 const actions=[];
 for(let node=0;node<3;node++)for(let term=1;term<=2;term++){
   actions.push({kind:"activate",node,term});
   for(let payload=0;payload<2;payload++)for(const fault of [false,true])actions.push({kind:"append",node,term,payload,fault});
 }
 function step(s,a,mutant=""){
   const n=a.node;
   if(a.kind==="activate"){
     if(a.term<=s.terms[n])return s;
     const t={...s,terms:[...s.terms]};t.terms[n]=a.term;return t;
   }
   const e=(a.term-1)*2+a.payload;
   if(a.term!==s.terms[n]||(s.slots[n]!==-1&&s.slots[n]!==e&&mutant!=="overwrite")||(a.fault&&mutant!=="early-ack"))return s;
   const t={...s,slots:[...s.slots],acks:[...s.acks]};
   if(!a.fault)t.slots[n]=e;
   t.acks[n]|=1<<e;
   return t;
 }
 function safe(s){
   let certificates=0;
   for(let e=0;e<4;e++){
     let count=0;
     for(const mask of s.acks)if(mask&(1<<e))count++;
     if(count>=2)certificates++;
   }
   return certificates<=1;
 }
 function search(mutant=""){
   const nodes=[{s:initial,parent:-1,action:null}],seen=new Set([JSON.stringify(initial)]);
   let edges=0;
   for(let i=0;i<nodes.length;i++)for(const a of actions){
     const t=step(nodes[i].s,a,mutant);edges++;
     if(!safe(t)){
       const witness=[a];for(let j=i;nodes[j].parent>=0;j=nodes[j].parent)witness.unshift(nodes[j].action);
       return {states:nodes.length,edges,witness};
     }
     const k=JSON.stringify(t);if(!seen.has(k)){seen.add(k);nodes.push({s:t,parent:i,action:a})}
   }
   return {states:nodes.length,edges,witness:null};
 }
 const correct=search(),overwrite=search("overwrite"),earlyAck=search("early-ack");
 if(correct.witness||!overwrite.witness||!earlyAck.witness)throw Error("verification failed");
 return {correct,overwrite,earlyAck,scope:"one fixed log index, three honest durable replicas, two terms, two payloads, retained acknowledgement history; no liveness or multi-index refinement"};
}
console.log(JSON.stringify(verify()));
