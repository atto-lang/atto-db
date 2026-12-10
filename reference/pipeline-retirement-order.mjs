// Bounded host model of ordered responses and cancellation; not a PostgreSQL implementation.
// Each command retains its correlation slot until the corresponding response drains.
import assert from 'node:assert/strict';
function model(n, mutant=false) {
  const initial={next:0, queued:[], retired:[], delivered:[], cancelled:0};
  const todo=[initial], seen=new Set(); let edges=0, rejected=0;
  while(todo.length){
    const s=todo.pop(), key=JSON.stringify(s); if(seen.has(key))continue; seen.add(key);
    assert.equal(s.queued.length+s.retired.length,s.next,'credit conservation');
    assert.deepEqual([...s.retired,...s.queued],Array.from({length:s.next},(_,i)=>i),'wire correlation order');
    assert.deepEqual(s.delivered,s.retired.filter(id=>!(s.cancelled&(1<<id))),'cancelled response suppression');
    const push=t=>{edges++;todo.push(t);};
    if(s.next<n)push({...s,next:s.next+1,queued:[...s.queued,s.next]});else rejected++;
    for(let id=0;id<n;id++){
      if(!s.queued.includes(id)||(s.cancelled&(1<<id))){rejected++;continue;}
      push({...s,cancelled:s.cancelled|(1<<id),queued:mutant?s.queued.filter(x=>x!==id):s.queued});
    }
    for(let id=0;id<n;id++){
      if(s.queued[0]!==id){rejected++;continue;}
      push({...s,queued:s.queued.slice(1),retired:[...s.retired,id],delivered:s.cancelled&(1<<id)?s.delivered:[...s.delivered,id]});
    }
  }
  return {states:seen.size,edges,rejected};
}
const results=[];for(let n=1;n<=5;n++)results.push({n,...model(n)});
assert.throws(()=>model(3,true),/credit conservation/);
console.log(JSON.stringify({results,negativeControls:1,scope:'bounded ordered response/cancellation model; no actual PostgreSQL protocol'}));
