// Bounded per-replica release and plan-bound acknowledgement oracle.
function verify(){
 const initial={migrated:0,acks:0,released:0};
 const actions=[];
 for(let v=0;v<3;v++){
   actions.push({kind:"migrate",v},{kind:"ack",v,good:true},{kind:"ack",v,good:false},{kind:"release",v,fault:false},{kind:"release",v,fault:true},{kind:"operate",v});
 }
 function step(s,a,m=""){
   const bit=1<<a.v;
   if(a.kind==="migrate")return [{...s,migrated:s.migrated|bit},"migrated"];
   if(a.kind==="ack")return (s.migrated&bit)&&(a.good||m==="binding")?[{...s,acks:s.acks|bit},"ack"]: [s,"denied"];
   if(a.kind==="operate")return [s,(s.released&bit)||m==="gate"?"operated":"denied"];
   if(!(s.migrated&bit)|| (m==="majority"?[3,5,6,7].includes(s.acks):s.acks!==7))return [s,"denied"];
   if(a.fault&&m!=="atomic")return [s,"fault"];
   return [{...s,released:s.released|bit},"released"];
 }
 function safe(s,t,a,r){
   if(r==="ack"&&!a.good)return false;
   if(r==="released")return !a.fault&&s.acks===7&&s.migrated===7;
   if(r==="operated")return !!(s.released&(1<<a.v));
   return true;
 }
 const states=[initial],seen=new Set([JSON.stringify(initial)]),w={binding:0,gate:0,majority:0,atomic:0};let edges=0;
 for(let i=0;i<states.length;i++)for(const a of actions){const s=states[i],[t,r]=step(s,a);edges++;if(!safe(s,t,a,r))throw Error("invariant");const k=JSON.stringify(t);if(!seen.has(k)){seen.add(k);states.push(t)}for(const m of Object.keys(w)){const [u,q]=step(s,a,m);if(!safe(s,u,a,q))w[m]++}}
 if(Object.values(w).some(x=>!x))throw Error("missing mutation control");
 return {states:states.length,edges,witnesses:w,scope:"abstract fixed-membership single plan with symbolic authentication, external old-binary shutdown, no rollback of durable state or live rolling upgrade"};
}
console.log(JSON.stringify(verify()));
