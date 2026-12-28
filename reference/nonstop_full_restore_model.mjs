// Bounded atomic history and prefix oracle, no distributed implementation proof.
function verify(){
 const initial={authority:0,projection:0,receipts:[],outbox:[]};
 const histories=[[],["x"],["x","y"],["z"],["x","z"]];
 const actions=[{kind:"advance"},{kind:"crash"}];
 for(let version=0;version<=2;version++)for(const history of histories)for(const trusted of [false,true])for(const fault of [false,true])actions.push({kind:"restore",version,history,trusted,fault});
 const prefix=(a,b)=>a.every((x,i)=>b[i]===x)&&a.length<=b.length;
 const step=(s,a,m="")=>{
 if(a.kind==="advance")return s.authority<2?[{...s,authority:s.authority+1},"advanced"]:[s,"denied"];
 if(a.kind==="crash")return [s,"crashed"];
 if(a.version!==s.authority||!a.trusted||a.history.length!==a.version||(m!=="prefix"&&!prefix(s.receipts,a.history)))return [s,"denied"];
 if(a.fault&&m!=="atomic")return [s,"fault"];
 if(a.version===s.projection&&m!=="prefix")return [s,"duplicate"];
 return [{...s,projection:a.version,receipts:a.history,outbox:m==="outbox"?s.outbox:a.history},"restored"];
 };
 const valid=(s,t,a,r)=>t.projection<=t.authority&&t.projection>=s.projection&&prefix(s.receipts,t.receipts)&&t.receipts.length===t.projection&&JSON.stringify(t.receipts)===JSON.stringify(t.outbox)&&(!["denied","duplicate","fault","crashed"].includes(r)||t===s)&&(r!=="restored"||!a.fault);
 const states=[initial],seen=new Set([JSON.stringify(initial)]),w={prefix:0,atomic:0,outbox:0};let edges=0;
 for(let i=0;i<states.length;i++)for(const a of actions){const s=states[i],[t,r]=step(s,a);edges++;if(!valid(s,t,a,r))throw Error("invariant");let k=JSON.stringify(t);if(!seen.has(k)){seen.add(k);states.push(t)}for(const m of Object.keys(w)){const [u,q]=step(s,a,m);if(!valid(s,u,a,q))w[m]++}}
 if(Object.values(w).some(x=>!x))throw Error("undetected mutant");
 return {states:states.length,edges,witnesses:w,scope:"finite abstract trusted authority, committed intent history; no cryptographic or storage refinement theorem"};
}
console.log(JSON.stringify(verify()));
