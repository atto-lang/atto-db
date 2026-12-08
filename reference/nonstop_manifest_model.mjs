// Bounded local authority publication model.
function verify(){
 const initial={epoch:0,owner:"",version:0,digest:0};
 const candidates=[];
 for(const epoch of [1,2,3])for(const owner of ["a","b"])for(const version of [0,1,2])for(const digest of [0,1])candidates.push({epoch,owner,version,digest});
 const key=s=>JSON.stringify(s);
 const same=(a,b)=>key(a)===key(b);
 function step(s,c,authenticated,scope,cas,fault,mutant=""){
   if((!authenticated&&mutant!=="auth")||(!scope&&mutant!=="scope"))return [s,"invalid"];
   if(same(s,c))return [s,"duplicate"];
   if(!cas&&mutant!=="cas")return [s,"conflict"];
   if(s.epoch&&mutant!=="monotonic"&&(c.epoch<s.epoch||c.version<s.version||(c.epoch===s.epoch&&(c.owner!==s.owner||c.version===s.version))))return [s,"rollback"];
   if(fault&&mutant!=="atomic")return [s,"fault"];
   return [c,"published"];
 }
 function safe(s,c,t,r,a,b,cas,fault){
   return r!=="published"?t===s:(a&&b&&cas&&!fault&&t.epoch>=s.epoch&&t.version>=s.version&&(t.epoch!==s.epoch||t.owner===s.owner&&t.version>s.version)&&same(c,t));
 }
 const seen=new Set([key(initial)]),states=[initial],w={auth:0,scope:0,cas:0,monotonic:0,atomic:0};let edges=0;
 for(let i=0;i<states.length;i++)for(const c of candidates)for(const a of [false,true])for(const b of [false,true])for(const cas of [false,true])for(const fault of [false,true]){
   const s=states[i],[t,r]=step(s,c,a,b,cas,fault);edges++;
   if(!safe(s,c,t,r,a,b,cas,fault))throw Error("invariant");
   if(!seen.has(key(t))){seen.add(key(t));states.push(t)}
   for(const m of Object.keys(w)){const [u,q]=step(s,c,a,b,cas,fault,m);if(!safe(s,c,u,q,a,b,cas,fault))w[m]++}
 }
 if(Object.values(w).some(n=>!n))throw Error("missing mutant witness");
 return {states:states.length,edges,witnesses:w,scope:"finite abstract manifest admission; symbolic authentication, no cryptographic or consensus proof"};
}
console.log(JSON.stringify(verify()));
