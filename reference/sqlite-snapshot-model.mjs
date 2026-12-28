// Finite snapshot protocol model; not a proof of SQLite, VFS, or compiler refinement.
function snapshotModel(mutant="none"){
 const initial={live:[0,0,0],disk:[0,0,0],pending:null};
 const encode=s=>JSON.stringify(s), equal=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
 const uniform=a=>a[0]===a[1]&&a[1]===a[2]&&a.every(x=>Number.isInteger(x)&&x>=0&&x<=3);
 const seen=new Set([encode(initial)]),queue=[initial];let transitions=0;
 for(let i=0;i<queue.length;i++){
  const s=queue[i];const next=[];
  if(s.live[0]<3&&!s.pending){const n=s.live[0]+1;next.push(["write",{...s,live:mutant==="split-write"?[n,n,n-1]:[n,n,n]}]);}
  if(!s.pending)next.push(["begin",{...s,pending:s.live,disk:mutant==="early-publish"?s.live:s.disk}]);
  if(s.pending){next.push(["finish",{...s,disk:s.pending,pending:null}]);next.push(["abort",{...s,disk:mutant==="partial-abort"?[s.pending[0],s.disk[1],s.disk[2]]:s.disk,pending:null}]);}
  next.push(["crash",{live:s.disk,disk:mutant==="lose-disk"?[0,0,0]:s.disk,pending:null}]);
  for(const [event,n] of next){transitions++;
   if(!uniform(n.live)||!uniform(n.disk)||(n.pending&&!uniform(n.pending)))throw Error(event+": split atomic image");
   if(event!=="finish"&&!equal(n.disk,s.disk))throw Error(event+": changed durable image");
   if(event==="finish"&&!equal(n.disk,s.pending))throw Error("finish: wrong captured image");
   if(event==="crash"&&!equal(n.live,s.disk))throw Error("crash: wrong recovery");
   const key=encode(n);if(!seen.has(key)){seen.add(key);queue.push(n);}
  }
 }
 return {states:seen.size,transitions};
}
const result=snapshotModel();
const mutants=["split-write","early-publish","partial-abort","lose-disk"];
for(const m of mutants){let rejected=false;try{snapshotModel(m);}catch{rejected=true;}if(!rejected)throw Error('surviving mutant: '+m);}
console.log(JSON.stringify({model:'snapshot',...result,negativeControls:mutants.length}));
