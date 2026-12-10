// Coordinated offline upgrade barrier oracle; no implementation claim.
function verify(){
 const initial={phase:[0,0,0],acks:[0,0,0],released:false};
 const actions=[];
 for(let member=0;member<3;member++){actions.push({kind:"stop",member},{kind:"migrate",member},{kind:"ack",member,version:1},{kind:"ack",member,version:2});}
 actions.push({kind:"release"});
 function step(s,a,m=""){
  if(a.kind==="release"){
   const count=s.acks.filter(x=>x===2||(m==="old-ack"&&x===1)).length;
   return !s.released&&count>=(m==="majority"?2:3)?{...s,released:true}:s;
  }
  if(s.released)return s;
  const i=a.member,p=s.phase[i];
  if(a.kind==="stop"&&p===0){const phase=[...s.phase];phase[i]=1;return {...s,phase};}
  if(a.kind==="migrate"&&p===1){const phase=[...s.phase];phase[i]=2;return {...s,phase};}
  if(a.kind==="ack"&&((a.version===1&&p<2)||(a.version===2&&(p===2||m==="early-ack")))){
    const acks=[...s.acks];acks[i]=Math.max(acks[i],a.version);return {...s,acks};
  }
  return s;
 }
 function safe(s){return !s.released||(s.phase.every(x=>x===2)&&s.acks.every(x=>x===2));}
 function search(m=""){
  const nodes=[{s:initial,parent:-1,action:null}],seen=new Set([JSON.stringify(initial)]);let edges=0;
  for(let i=0;i<nodes.length;i++)for(const a of actions){
   const t=step(nodes[i].s,a,m);edges++;
   if(!safe(t)){const witness=[a];for(let j=i;nodes[j].parent>=0;j=nodes[j].parent)witness.unshift(nodes[j].action);return {states:nodes.length,edges,witness};}
   const k=JSON.stringify(t);if(!seen.has(k)){seen.add(k);nodes.push({s:t,parent:i,action:a});}
  }
  return {states:nodes.length,edges,witness:null};
 }
 const correct=search(),majority=search("majority"),earlyAck=search("early-ack"),oldAck=search("old-ack");
 if(correct.witness||!majority.witness||!earlyAck.witness||!oldAck.witness)throw Error("missing safety result");
 return {correct,majority,earlyAck,oldAck,scope:"abstract fixed three-member offline upgrade release, irreversible old-process shutdown assumed; not live rolling upgrade or implementation proof"};
}
console.log(JSON.stringify(verify()));
