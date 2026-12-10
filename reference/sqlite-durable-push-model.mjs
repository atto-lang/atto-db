// Finite durable push / owner epoch protocol abstraction; not SQLite or compiler proof.
function explore(mutant="none"){
 const initial={epoch:1,live:0,durable:0,remote:0,ack:0,flight:null};const k=s=>JSON.stringify(s);const seen=new Set([k(initial)]),q=[initial];let edges=0;
 for(let i=0;i<q.length;i++){
  const s=q[i], next=[];
  if(s.live<2)next.push(["write",{...s,live:s.live+1}]);
  if(s.durable<s.live)next.push(["snapshot",{...s,durable:s.live}]);
  if(s.epoch<3)next.push(["restart",{...s,epoch:s.epoch+1,live:s.durable}]);
  if(s.flight===null&&s.ack<(mutant==="volatile-send"?s.live:s.durable))next.push(["start",{...s,flight:{epoch:s.epoch,op:s.ack+1,received:false}}]);
  if(s.flight){
   const f=s.flight;
   if(!f.received)next.push(["remote",{...s,remote:mutant==="duplicate-effect"?s.remote+1:Math.max(s.remote,f.op),flight:{...f,received:true}}]);
   next.push(["lost",{...s,flight:null}]);
   next.push(["forged",{...s,ack:mutant==="forged-ack"?f.op:s.ack,flight:null}]);
   if(f.received)next.push(["response",{...s,ack:(f.epoch===s.epoch||mutant==="stale-ack")?f.op:s.ack,flight:null}]);
  }
  for(const [a,n] of next){
   edges++;
   if(n.ack>n.remote||n.remote>n.durable||n.durable>n.live)throw Error(a+": durability/order");
   if(n.flight&&n.flight.op>n.durable)throw Error(a+": volatile send");
   if(a==="response"&&s.flight.epoch!==s.epoch&&n.ack!==s.ack)throw Error(a+": stale owner");
   if(a==="forged"&&n.ack!==s.ack)throw Error(a+": forged ACK");
   if(a==="remote"&&n.remote!==Math.max(s.remote,s.flight.op))throw Error(a+": duplicate remote effect");
   const key=k(n);if(!seen.has(key)){seen.add(key);q.push(n);}
  }
 }
 return {states:seen.size,transitions:edges};
}
const mutants=["volatile-send","stale-ack","forged-ack","duplicate-effect"];
const result=explore();for(const m of mutants){let rejected=false;try{explore(m);}catch{rejected=true;}if(!rejected)throw Error('surviving mutant: '+m);}console.log(JSON.stringify({model:'durable-push',...result,negativeControls:mutants.length}));
