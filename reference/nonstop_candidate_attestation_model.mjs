// Finite candidate history attestation admission oracle.
function verify(){
 const histories=[[],["x"],["y"],["x","x"],["x","y"],["y","x"],["y","y"]];
 const quorums=[[0,1],[0,2],[1,2],[0,1,2]];
 const prefix=(a,b)=>a.length<=b.length&&a.every((x,i)=>x===b[i]);
 const equal=(a,b)=>a.length===b.length&&prefix(a,b);
 let checks=0,admitted=0,controls={candidateMissing:0,candidatePrefixOnly:0,oldDomain:0};
 for(const a of histories)for(const b of histories)for(const c of histories){
  const nodes=[a,b,c];
  for(let candidate=0;candidate<3;candidate++)for(const proposed of histories)for(const voters of quorums)for(const domain of [1,2]){
   const gate=(mutant="")=>(domain===2||mutant==="oldDomain")&&(voters.includes(candidate)||mutant==="candidateMissing")&&voters.every(v=>v===candidate&&mutant!=="candidatePrefixOnly"?equal(nodes[v],proposed):prefix(nodes[v],proposed));
   const safe=domain===2&&voters.includes(candidate)&&equal(nodes[candidate],proposed);
   checks++;if(gate()){admitted++;if(!safe)throw Error("unsafe attestation");}
   for(const m of Object.keys(controls))if(gate(m)&&!safe)controls[m]++;
  }
 }
 if(Object.values(controls).some(x=>!x))throw Error("missing negative control");
 return {checks,admitted,controls,scope:"static honest candidate self-vote; histories of length <=2, symbolic version authentication, no remote storage or consensus refinement proof"};
}
console.log(JSON.stringify(verify()));
