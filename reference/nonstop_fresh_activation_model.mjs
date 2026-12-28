// Bounded strict activation model.
function verify(){
 const init={strict:false,term:0,leader:-1,history:0,receipt:null};
 const actions=[{kind:"enable"},{kind:"grow"}];
 for(const term of [1,2])for(const leader of [0,1])for(const history of [0,1,2])for(const valid of [false,true])for(const fault of [false,true])actions.push({kind:"activate",term,leader,history,valid,fault});
 for(const term of [1,2])for(const leader of [0,1])actions.push({kind:"legacy",term,leader});
 function step(s,a,m=""){
  if(a.kind==="enable")return s.strict?s:{...s,strict:true,leader:-1,receipt:null};
  if(a.kind==="grow")return s.leader>=0&&s.history<2?{...s,history:s.history+1}:s;
  if(a.kind==="legacy")return (s.strict&&m!=="legacy")||a.term<=s.term?s:{...s,term:a.term,leader:a.leader};
  if(!s.strict||(!a.valid&&m!=="cert")||a.term<s.term||(a.term===s.term&&s.leader>=0)||(a.history!==s.history&&m!=="history"))return s;
  const receipt=[a.term,a.leader,a.history];
  if(a.fault)return m==="split"?{...s,receipt}:s;
  return {...s,term:a.term,leader:a.leader,receipt};
 }
 function safe(s,t,a){
  if(t.term<s.term||t.history<s.history||s.strict&&!t.strict)return false;
  if(a.kind==="legacy"&&s.strict&&s!==t)return false;
  if(a.kind==="activate"&&s!==t)return s.strict&&a.valid&&!a.fault&&a.history===s.history&&t.term===a.term&&t.leader===a.leader&&JSON.stringify(t.receipt)===JSON.stringify([a.term,a.leader,a.history]);
  return true;
 }
 const states=[init],seen=new Set([JSON.stringify(init)]),w={legacy:0,cert:0,history:0,split:0};let edges=0;
 for(let i=0;i<states.length;i++)for(const a of actions){const s=states[i],t=step(s,a);edges++;if(!safe(s,t,a))throw Error("invariant");const k=JSON.stringify(t);if(!seen.has(k)){seen.add(k);states.push(t)}for(const m of Object.keys(w)){const u=step(s,a,m);if(!safe(s,u,a))w[m]++}}
 if(Object.values(w).some(n=>!n))throw Error("missing mutant");
 return {states:states.length,edges,witnesses:w,scope:"finite symbolic local activation; no network consensus or storage refinement proof"};
}
console.log(JSON.stringify(verify()));
