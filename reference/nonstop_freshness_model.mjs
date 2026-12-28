// Bounded full-prefix majority intersection oracle.
function verify(){
 const histories=[[],["x"],["y"],["x","x"],["x","y"],["y","x"],["y","y"]];
 const quorums=[[0,1],[0,2],[1,2],[0,1,2]];
 const prefix=(a,b)=>a.length<=b.length&&a.every((x,i)=>x===b[i]);
 const mutants={length:0,minority:0,ignore:0};
 let configurations=0,checks=0,admitted=0;
 for(const a of histories)for(const b of histories)for(const c of histories){
   const replicas=[a,b,c];configurations++;
   for(const committed of histories.slice(1)){
     if(replicas.filter(r=>prefix(committed,r)).length<2)continue;
     for(const proposed of histories)for(const voters of quorums){
       const accepted=voters.every(v=>prefix(replicas[v],proposed));
       const safe=prefix(committed,proposed);
       checks++;if(accepted){admitted++;if(!safe)throw Error("lost committed prefix");}
       if(!safe&&voters.every(v=>replicas[v].length<=proposed.length))mutants.length++;
       if(!safe&&voters.some(v=>prefix(replicas[v],proposed)))mutants.minority++;
       if(!safe)mutants.ignore++;
     }
   }
 }
 if(Object.values(mutants).some(n=>n===0))throw Error("negative control absent");
 return {configurations,checks,admitted,mutants,scope:"static immutable histories of length at most two, fixed honest replicas, majority intersection; no asynchronous election or implementation refinement"};
}
console.log(JSON.stringify(verify()));
