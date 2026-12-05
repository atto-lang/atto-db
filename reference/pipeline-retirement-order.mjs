// Draft standalone bounded reference, not production runtime evidence.
// Run: node reference/pipeline-retirement-order.mjs
// Scope: test(db): reference ordered PostgreSQL pipeline cancellation drain.
// Reconcile with existing contracts and connect to real runtime/guest traces before promotion.
const run = function(assert){let cases=0;for(let mask=0;mask<8;mask++){const pending=[0,1,2].map(id=>({id,cancelled:!!(mask&(1<<id))}));const delivered=[],retired=[];while(pending.length){const head=pending.shift();retired.push(head.id);if(!head.cancelled)delivered.push(head.id)}assert(retired.join(",")==="0,1,2","wire order");assert(delivered.join(",")===[0,1,2].filter(i=>!(mask&(1<<i))).join(","),"cancelled response drains without shifting correlation");cases++}const unsafe=[0,1,2].filter(i=>i!==0);assert(unsafe[0]!==0,"negative control: removing cancelled head miscorrelates first response");return {cases}};
console.log(JSON.stringify(run((ok,msg)=>{if(!ok)throw new Error(msg)})));
