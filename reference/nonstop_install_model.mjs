// Finite projection installation oracle; not consensus or database refinement.
function verify(){
const initial={authority:0,installed:-1};
const actions=[{kind:"advance"},{kind:"crash"}];
for(let version=0;version<=3;version++)for(const digest of [true,false])for(const fault of [true,false])actions.push({kind:"install",version,digest,fault});
function step(s,a,m=""){
 if(a.kind==="advance")return s.authority<3?[{...s,authority:s.authority+1},"advanced"]:[s,"denied"];
 if(a.kind==="crash")return [s,"crashed"];
 if((m!=="authority"&&a.version!==s.authority)||(m!=="digest"&&!a.digest)||a.version<s.installed)return [s,"denied"];
 if(a.version===s.installed)return [s,"duplicate"];
 if(a.fault&&m!=="atomic")return [s,"fault"];
 return [{...s,installed:a.version},"installed"];
}
const safe=(s,t,a,r)=>t.authority>=s.authority&&t.installed>=s.installed&&t.installed<=t.authority&&(r!=="installed"||(a.kind==="install"&&a.version===s.authority&&a.digest&&!a.fault))&&(!["denied","duplicate","fault","crashed"].includes(r)||t===s);
const states=[initial],seen=new Set([JSON.stringify(initial)]),w={authority:0,digest:0,atomic:0};let edges=0;
for(let i=0;i<states.length;i++){const s=states[i];for(const a of actions){const [t,r]=step(s,a);edges++;if(!safe(s,t,a,r))throw Error("invariant");const k=JSON.stringify(t);if(!seen.has(k)){seen.add(k);states.push(t)}for(const m of Object.keys(w)){const [u,q]=step(s,a,m);if(!safe(s,u,a,q))w[m]++}}}
if(Object.values(w).some(x=>x===0))throw Error("missing witness");
return {states:states.length,edges,witnesses:w,scope:"four abstract authority versions, symbolic digest validity, atomic transactions"};
}
console.log(JSON.stringify(verify()));
