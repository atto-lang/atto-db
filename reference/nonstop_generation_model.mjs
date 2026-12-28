// Bounded storage-generation authority oracle.
function verify(){
 const start={generation:0,plan:-1};
 const actions=[];
 for(let generation=0;generation<=3;generation++)for(let plan=0;plan<2;plan++)for(const flag of [false,true]){
   actions.push({kind:"replace",generation,plan,fault:flag});
   actions.push({kind:"admit",generation,plan,authenticated:flag});
 }
 function step(s,a,m=""){
   if(a.kind==="admit"){
     const ok=(a.authenticated||m==="auth")&&a.generation>0&&(a.generation===s.generation||m==="generation")&&(a.plan===s.plan||m==="plan");
     return [s,ok?"admitted":"denied"];
   }
   if(a.generation>=3||s.generation===a.generation+1&&s.plan===a.plan)return [s,"denied"];
   if((a.generation!==s.generation&&m!=="cas")||s.plan===a.plan||a.fault&&m!=="atomic")return [s,"denied"];
   return [{generation:a.generation+1,plan:a.plan},"replaced"];
 }
 function safe(s,t,a,r){
   if(r==="admitted")return a.authenticated&&a.generation===s.generation&&a.generation>0&&a.plan===s.plan;
   if(r==="replaced")return !a.fault&&a.generation===s.generation&&t.generation===s.generation+1&&t.plan===a.plan;
   return s===t;
 }
 const states=[start],seen=new Set([JSON.stringify(start)]),w={auth:0,generation:0,plan:0,cas:0,atomic:0};let edges=0;
 for(let i=0;i<states.length;i++)for(const a of actions){const s=states[i],[t,r]=step(s,a);edges++;if(!safe(s,t,a,r))throw Error("invariant");const k=JSON.stringify(t);if(!seen.has(k)){seen.add(k);states.push(t)}for(const m of Object.keys(w)){const [u,q]=step(s,a,m);if(!safe(s,u,a,q))w[m]++}}
 if(Object.values(w).some(x=>!x))throw Error("missing control");
 return {states:states.length,edges,witnesses:w,scope:"finite point-in-time admission under one non-rollback authority; no protected-side-effect atomicity, cryptographic theorem or distributed consensus"};
}
console.log(JSON.stringify(verify()));
