// Offline migration model: old binaries have been stopped; no distributed barrier proof.
import assert from 'node:assert/strict';
const initial={version:1,term:1,leader:true,min:0,committed:1};
const actions=[{kind:'migrate',fault:false},{kind:'migrate',fault:true},{kind:'restart'}];
for(const term of [1,2,3]) for(const version of [1,2]) for(const valid of [false,true]) actions.push({kind:'activate',term,version,valid});
function step(s,a,m=''){
 if(a.kind==='restart')return s;
 if(a.kind==='migrate'){
  if(s.version===2)return s;
  if(a.fault)return m==='partial'?{...s,leader:false}:s;
  return {...s,version:2,min:s.term+1,leader:m==='unfenced'?s.leader:false};
 }
 if(!a.valid||a.term<s.term||(a.version!==s.version&&m!=='downgrade')||(s.version===2&&a.term<s.min&&m!=='floor'))return s;
 return {...s,term:a.term,leader:true};
}
function safe(s,t,a){
 if(t.committed!==s.committed||t.term<s.term||t.version<s.version)return false;
 if(a.kind==='migrate'&&s.version===1){
  if(a.fault)return t===s;
  return t.version===2&&!t.leader&&t.min===s.term+1;
 }
 if(a.kind==='activate'&&t!==s)return a.valid&&a.version===s.version&&(s.version!==2||a.term>=s.min);
 return true;
}
let states=[initial],seen=new Set([JSON.stringify(initial)]),edges=0,w={partial:0,unfenced:0,downgrade:0,floor:0};
for(let i=0;i<states.length;i++) for(const a of actions){const s=states[i],t=step(s,a);edges++;assert(safe(s,t,a));const k=JSON.stringify(t);if(!seen.has(k)){seen.add(k);states.push(t)}for(const m of Object.keys(w))if(!safe(s,step(s,a,m),a))w[m]++;}
assert(Object.values(w).every(n=>n>0));console.log(JSON.stringify({states:states.length,edges,witnesses:w}));
