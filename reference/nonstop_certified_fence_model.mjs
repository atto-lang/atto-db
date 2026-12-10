// Election-term/actor-epoch local authority bridge.
function verify(){
 const init={term:0,epoch:0,owner:-1,count:0,receipt:false};
 const actions=[];
 for(const term of [1,2,3])for(const owner of [0,1])for(const valid of [false,true])for(const cas of [false,true])for(const fault of [false,true])actions.push({kind:"activate",term,owner,valid,cas,fault});
 for(const epoch of [0,1,2,3])for(const owner of [0,1])actions.push({kind:"write",epoch,owner});
 function step(s,a,m=""){
  if(a.kind==="activate"){
   if((!a.valid&&m!=="quorum")||(!a.cas&&m!=="cas")||a.term<=s.term||s.epoch===3)return [s,"denied"];
   if(a.fault&&m!=="split")return [s,"fault"];
   if(a.fault)return [{...s,term:a.term},"fault"];
   return [{...s,term:a.term,epoch:s.epoch+1,owner:a.owner},"activated"];
  }
  if(s.epoch===0||((a.epoch!==s.epoch||a.owner!==s.owner)&&m!=="fence"))return [s,"denied"];
  if(s.receipt)return [s,"duplicate"];
  return [{...s,count:1,receipt:true},"committed"];
 }
 function safe(s,t,a,r){
  if(!["activated","committed"].includes(r))return s===t;
  if(r==="activated")return a.valid&&a.cas&&!a.fault&&t.term>s.term&&t.epoch===s.epoch+1&&t.owner===a.owner&&s.count===t.count&&s.receipt===t.receipt;
  return a.epoch===s.epoch&&a.owner===s.owner&&t.term===s.term&&t.epoch===s.epoch&&t.count===1&&t.receipt;
 }
 const states=[init],seen=new Set([JSON.stringify(init)]),w={quorum:0,cas:0,split:0,fence:0};let edges=0;
 for(let i=0;i<states.length;i++)for(const a of actions){
  const s=states[i],[t,r]=step(s,a);edges++;if(!safe(s,t,a,r))throw Error("invariant");
  const k=JSON.stringify(t);if(!seen.has(k)){seen.add(k);states.push(t)}
  for(const m of Object.keys(w)){const [u,q]=step(s,a,m);if(!safe(s,u,a,q))w[m]++}
 }
 if(Object.values(w).some(n=>!n))throw Error("missing mutant");
 return {states:states.length,edges,witnesses:w,scope:"bounded abstract certified local activation; no replicated log, cryptographic proof or implementation refinement"};
}
console.log(JSON.stringify(verify()));
