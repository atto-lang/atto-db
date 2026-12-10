// Finite count/payload-byte admission model, not a proof of native SQLite refinement.
function explore(mutant="none"){
 const requests=[{id:0,n:1},{id:1,n:2},{id:2,n:3},{id:0,n:2}];
 const initial={records:[0,0,0],pending:[0,0,0]};
 const key=s=>JSON.stringify(s),seen=new Set([key(initial)]),q=[initial];let transitions=0;
 const sums=s=>[s.pending.filter(x=>x>0).length,s.pending.reduce((a,b)=>a+b,0)];
 for(let j=0;j<q.length;j++){
  const s=q[j];
  for(const req of requests){
   const {id,n}=req;const next=JSON.parse(key(s));const [count,bytes]=sums(s);
   const expected=s.records[id]?(s.records[id]===n?"replay":"collision"):(count>=2||bytes+n>3?"full":"ok");
   let actual=expected;
   if(mutant==="replay-before-identity"&&expected==="collision")actual="replay";
   if(mutant==="replay-after-cap"&&expected==="replay"&&count>=2)actual="full";
   if(mutant==="ignore-bytes"&&expected==="full"&&count<2)actual="ok";
   if(mutant==="ignore-count"&&expected==="full"&&bytes+n<=3)actual="ok";
   if(actual==="ok"){next.records[id]=n;next.pending[id]=mutant==="split-write"?0:n;}
   if(actual!==expected)throw Error("status:"+expected+"/"+actual);
   if(actual==="ok"&&(next.records[id]!==n||next.pending[id]!==n))throw Error("split write");
   if(actual!=="ok"&&key(next)!==key(s))throw Error("rejection mutated");
   if(sums(next)[0]>2||sums(next)[1]>3)throw Error("capacity");
   transitions++;const k=key(next);if(!seen.has(k)){seen.add(k);q.push(next);}
  }
  for(let i=0;i<3;i++){
   const next=JSON.parse(key(s));next.pending[i]=0;
   if(mutant==="ack-destroys-receipt"&&s.pending[i])next.records[i]=0;
   if(key(next.records)!==key(s.records))throw Error("ack destroyed receipt");
   transitions++;const k=key(next);if(!seen.has(k)){seen.add(k);q.push(next);}
  }
 }
 return {states:seen.size,transitions};
}
const mutants=["replay-before-identity","replay-after-cap","ignore-bytes","split-write","ack-destroys-receipt"];
const result=explore();for(const m of mutants){let reject=false;try{explore(m);}catch{reject=true;}if(!reject)throw Error('mutant survived: '+m);}console.log(JSON.stringify({model:'outbox-admission',...result,negativeControls:mutants.length}));
