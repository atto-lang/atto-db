// Fixed-majority election safety model; not Raft.
function verify(){
  const initial={terms:[0,0,0],choices:[-1,-1,-1],issued:[0,0]};
  const key=s=>JSON.stringify(s);
  const actions=[];
  for(let voter=0;voter<3;voter++)for(let term=1;term<=2;term++)for(let candidate=0;candidate<2;candidate++)for(const fault of [false,true])actions.push({voter,term,candidate,fault});
  function step(s,a,mutant=""){
    const {voter,term,candidate,fault}=a;
    if(term<s.terms[voter]||(term===s.terms[voter]&&candidate!==s.choices[voter]&&mutant!=="double-vote")||fault&&mutant!=="early-ack")return s;
    const t={terms:[...s.terms],choices:[...s.choices],issued:[...s.issued]};
    if(!fault){t.terms[voter]=term;t.choices[voter]=candidate;}
    t.issued[term-1]|=1<<(voter*2+candidate);
    return t;
  }
  function safe(s){
    for(const mask of s.issued){
      let counts=[0,0];
      for(let v=0;v<3;v++)for(let c=0;c<2;c++)if(mask&(1<<(v*2+c)))counts[c]++;
      if(counts[0]>=2&&counts[1]>=2)return false;
    }
    return true;
  }
  function search(mutant=""){
    const nodes=[{s:initial,parent:-1,action:null}],seen=new Set([key(initial)]);
    let edges=0;
    for(let i=0;i<nodes.length;i++)for(const a of actions){
      const t=step(nodes[i].s,a,mutant);edges++;
      if(!safe(t)){
        const trace=[a];for(let j=i;nodes[j].parent>=0;j=nodes[j].parent)trace.unshift(nodes[j].action);
        return {states:nodes.length,edges,witness:trace};
      }
      const k=key(t);if(!seen.has(k)){seen.add(k);nodes.push({s:t,parent:i,action:a})}
    }
    return {states:nodes.length,edges,witness:null};
  }
  const correct=search(),doubleVote=search("double-vote"),earlyAck=search("early-ack");
  if(correct.witness||!doubleVote.witness||!earlyAck.witness)throw Error("verification failure");
  return {correct,doubleVote,earlyAck,scope:"three fixed honest voters, two terms, two candidates, retained certificate history; no log freshness, leader fencing across terms or liveness"};
}
console.log(JSON.stringify(verify()));
