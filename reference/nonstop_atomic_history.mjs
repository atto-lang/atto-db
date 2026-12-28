// Bounded reference oracle: all reachable states; not SQLite or Raft refinement.
function verify(){
 const initial={epoch:1,owner:"p",value:0,receipts:[],outbox:[]};
 const actions=[{kind:"promote",epoch:1,owner:"p",dest:"b"},{kind:"promote",epoch:1,owner:"p",dest:"c"},{kind:"promote",epoch:2,owner:"b",dest:"c"},{kind:"crash"}];
 for(const epoch of [1,2,3])for(const owner of ["p","b","c"])for(const id of ["x","y"])for(const delta of [-1,1])actions.push({kind:"write",epoch,owner,id,delta});
 const step=(s,a,mutant)=>{
 if(a.kind==="crash")return [s,"crash"];
 if(a.kind==="promote")return s.epoch===a.epoch&&s.owner===a.owner?[{...s,epoch:s.epoch+1,owner:a.dest},"promoted"]:[s,"stale"];
 if(mutant!=="fence"&&(a.epoch!==s.epoch||a.owner!==s.owner))return [s,"stale"];
 const old=s.receipts.find(r=>r.id===a.id);
 if(old&&mutant!=="dedup")return [s,old.delta===a.delta?"duplicate":"conflict"];
 const value=s.value+a.delta;
 return [{...s,value,receipts:[...s.receipts,{id:a.id,delta:a.delta,value}],outbox:mutant==="outbox"?s.outbox:[...s.outbox,a.id]},"committed"];
 };
 const invariant=(s,t,a,out)=>t.epoch>=s.epoch&&t.receipts.length===new Set(t.receipts.map(r=>r.id)).size&&t.receipts.length===t.outbox.length&&t.value===t.receipts.reduce((sum,r)=>sum+r.delta,0)&&(out!=="committed"||(a.epoch===s.epoch&&a.owner===s.owner))&&(["committed","promoted"].includes(out)||t===s)&&(out!=="promoted"||(t.epoch===s.epoch+1&&t.receipts===s.receipts&&t.outbox===s.outbox));
 const seen=new Map([[JSON.stringify(initial),initial]]);let frontier=[initial],edges=0,admitted=0;
 const witnesses={fence:0,dedup:0,outbox:0};
 while(frontier.length){const next=[];for(const s of frontier)for(const a of actions){const [t,out]=step(s,a,"");edges++;if(!invariant(s,t,a,out))throw Error("invariant");if(["committed","promoted"].includes(out))admitted++;const key=JSON.stringify(t);if(!seen.has(key)){seen.set(key,t);next.push(t)}for(const m of Object.keys(witnesses)){const [u,result]=step(s,a,m);if(!invariant(s,u,a,result))witnesses[m]++}}frontier=next}
 if(Object.values(witnesses).some(n=>!n))throw Error("undetected mutant");
 return {states:seen.size,edges,admitted,witnesses,scope:"finite atomic authority, two commands, three epochs; no distributed implementation proof"};
}
console.log(JSON.stringify(verify()));
