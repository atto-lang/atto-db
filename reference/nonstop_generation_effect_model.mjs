// Bounded atomic generation effect oracle.
function verify(){
 const start={gen:1,receipt:0,value:0,outbox:0,pending:0};
 const actions=[{kind:"replace"}];
 for(const gen of [1,2,3])for(const delta of [-1,1])for(const fault of [false,true])actions.push({kind:"apply",gen,delta,fault});
 for(const gen of [1,2,3])actions.push({kind:"check",gen});
 actions.push({kind:"finish"});
 function step(s,a,m=""){
  if(a.kind==="replace")return [s.gen===3?s:{...s,gen:s.gen+1},"replace"];
  if(a.kind==="check")return [m==="split"&&a.gen===s.gen?{...s,pending:a.gen}:s,"check"];
  if(a.kind==="finish"){
    if(m!=="split"||!s.pending||s.receipt)return [s,"denied"];
    return [{...s,receipt:1,value:1,outbox:1,pending:0},"commit"];
  }
  if(a.gen!==s.gen&&m!=="fence")return [s,"denied"];
  if(s.receipt&&m!=="dedup")return [s,"duplicate"];
  if(a.fault)return [m==="atomic"?{...s,value:s.value+a.delta}:s,"fault"];
  return [{...s,value:s.value+a.delta,receipt:a.delta,outbox:m==="outbox"?s.outbox:1},"commit"];
 }
 function safe(s,t,a,r){
  if(t.value!==t.receipt||t.outbox!==Number(t.receipt!==0))return false;
  if(r==="fault"&&s!==t)return false;
  if(r==="commit")return a.kind==="apply"&&a.gen===s.gen&&!a.fault&&!s.receipt;
  return true;
 }
 const states=[start],seen=new Set([JSON.stringify(start)]);let edges=0,w={fence:0,dedup:0,atomic:0,outbox:0};
 for(let i=0;i<states.length;i++)for(const a of actions){const s=states[i],[t,r]=step(s,a);edges++;if(!safe(s,t,a,r))throw Error("invariant");let k=JSON.stringify(t);if(!seen.has(k)){seen.add(k);states.push(t)}for(const m of Object.keys(w)){const [u,q]=step(s,a,m);if(!safe(s,u,a,q))w[m]++}}
 let s=start;for(const a of [{kind:"check",gen:1},{kind:"replace"}])s=step(s,a,"split")[0];let [t,r]=step(s,{kind:"finish"},"split");if(safe(s,t,{kind:"finish"},r))throw Error("missing race witness");
 if(Object.values(w).some(x=>!x))throw Error("missing mutation control");
 return {states:states.length,edges,witnesses:w,splitTrace:["check generation 1","replace with generation 2","finish stale write"],scope:"one scope/member/command, bounded generation and symbolic trusted authority; no implementation refinement or remote storage proof"};
}
console.log(JSON.stringify(verify()));
