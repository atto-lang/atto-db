export function snapshotState(policy,incarnation) {
 const max=18446744073709551615n;
 if(typeof incarnation!=="bigint"||incarnation<1n||incarnation>max) throw Error("invalid incarnation");
 for(const k of ["interval","threshold","retryBase","retryCap"])if(typeof policy[k]!=="bigint"||policy[k]<1n||policy[k]>max)throw Error("invalid policy");
 if(policy.retryBase>policy.retryCap)throw Error("invalid retry cap");
 return Object.freeze({policy:Object.freeze({...policy}),incarnation,now:0n,committed:0n,durable:0n,dirtySince:null,retryAt:0n,delay:policy.retryBase,next:1n,flight:null,closed:false});
}

export function snapshotStep(s,e) {
 const max=18446744073709551615n, sat=(a,b)=>a>max-b?max:a+b;
 const result=(state,status,ticket=null)=>({state:Object.freeze(state),status,ticket});
 const same=status=>result(s,status);
 if(typeof e.now!=="bigint"||e.now<s.now||e.now>max)return same("invalid-clock");
 const n={...s,now:e.now},p=s.policy;
 switch(e.kind){
 case "commit":
  if(s.closed)return same("closed");
  if(s.committed===max)return same("exhausted");
  n.committed++;if(n.dirtySince===null)n.dirtySince=e.now;
  return result(n,"dirty");
 case "poll":
  if(s.closed)return same("closed");
  if(s.flight)return result(n,"busy");
  if(s.committed===s.durable)return result(n,"clean");
  if(e.now<s.retryAt)return result(n,"backoff");
  if(s.committed-s.durable<p.threshold&&e.now-s.dirtySince<p.interval)return result(n,"not-due");
  if(s.next===max||e.now===max)return same("exhausted");
  n.flight=Object.freeze({incarnation:s.incarnation,id:s.next,cut:s.committed,cancelled:false});n.next++;
  return result(n,"start",n.flight);
 case "cancel":
 case "finish":
  if(!s.flight||e.incarnation!==s.incarnation||e.id!==s.flight.id)return same("stale");
  if(e.kind==="cancel"){
   n.flight=Object.freeze({...s.flight,cancelled:true});return result(n,"draining");
  }
  if(e.outcome!=="published"&&e.outcome!=="failed")return same("invalid-outcome");
  n.flight=null;
  if(e.outcome==="published"&&!s.flight.cancelled){
   n.durable=s.flight.cut;n.retryAt=0n;n.delay=p.retryBase;
   if(n.durable===n.committed)n.dirtySince=null;
   return result(n,"published");
  }
  n.retryAt=sat(e.now,s.delay);n.delay=s.delay>p.retryCap/2n?p.retryCap:s.delay*2n;
  return result(n,"retry");
 case "close":
  n.closed=true;
  if(s.flight)n.flight=Object.freeze({...s.flight,cancelled:true});
  return result(n,s.flight?"draining":"closed");
 default:return same("invalid-event");
 }
}
