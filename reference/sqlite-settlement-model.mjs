// Bounded exhaustive state exploration, not a SQLite implementation or unbounded proof.
function verify(mode = "safe") {
  const start = { data: 0, ledger: [], log: [], pending: null, delivered: 0, checkpoint: 0 };
  const queue = [{s:start, trace:[]}], seen = new Set([JSON.stringify(start)]);
  let transitions=0;
  function invariant(s) {
    return new Set(s.ledger.map(x=>x.id)).size===s.ledger.length &&
      s.data===s.ledger.reduce((a,x)=>a+x.delta,0) &&
      JSON.stringify(s.log)===JSON.stringify(s.ledger) &&
      s.checkpoint>=0 && s.checkpoint<=s.delivered && s.delivered<=s.log.length;
  }
  for(let i=0;i<queue.length;i++){
    const {s,trace}=queue[i];
    if(!invariant(s)) return {ok:false,states:seen.size,transitions,trace};
    const edges=[];
    const add=(name,patch)=>edges.push([name,{...s,...patch}]);
    if(s.pending===null) for(const id of ["a","b"]) for(const delta of [1,2]){
      const old=s.ledger.find(x=>x.id===id);
      if(!old || (mode==="duplicate" && old.delta===delta) || (mode==="collision" && old.delta!==delta)) add(`begin(${id},${delta})`,{pending:{id,delta}});
      else add(old.delta===delta?"retry receipt":"reject conflicting payload",{});
    }
    if(s.pending!==null){
      const p=s.pending;
      add("commit",{pending:null,data:s.data+p.delta,ledger:[...s.ledger,p],log:mode==="split"?s.log:[...s.log,p]});
      add("cancel before commit",{pending:null});
      if(mode==="early") add("publish uncommitted",{delivered:s.log.length+1});
    }
    add("crash / restart",{pending:null,delivered:s.checkpoint});
    if(s.delivered<s.log.length) add("deliver next committed event",{delivered:s.delivered+1});
    if(s.checkpoint<s.delivered) add("durable subscriber checkpoint",{checkpoint:s.delivered});
    for(const [name,next] of edges){
      transitions++;
      const key=JSON.stringify(next);
      if(!seen.has(key)){seen.add(key);queue.push({s:next,trace:[...trace,name]});}
    }
  }
  return {ok:true,states:seen.size,transitions};
}
function run(emit){
 const result=verify();
 if(!result.ok) throw Error(JSON.stringify(result));
 emit(JSON.stringify({safe:result}));
 for(const m of ["split","early","duplicate","collision"]){
   const r=verify(m);
   if(r.ok) throw Error("mutation survived: "+m);
   emit(JSON.stringify({rejected:m,...r}));
 }
 return result;
}
run(console.log);
