// Bounded abstract recovery authority model; digest is an injective symbolic tuple.
function verify(){
 const init={epoch:1,owner:"a",index:0,value:0,digest:"a:1:0:0"};
 const digest=(s)=>[s.owner,s.epoch,s.index,s.value].join(":");
 const next=(s,fields)=>{const t={...s,...fields};return {...t,digest:digest(t)}};
 const actions=[];
 for(const owner of ["a","b"])for(const epoch of [1,2,3])for(const index of [0,1,2])for(const value of [0,1,2])for(const authentic of [true,false])actions.push({kind:"restore",owner,epoch,index,value,authentic,digest:[owner,epoch,index,value].join(":")});
 actions.push({kind:"write"},{kind:"promote"});
 const step=(s,a,mutant)=>{
   if(a.kind==="write")return s.index===2?[s,false]:[next(s,{index:s.index+1,value:s.value+1}),true];
   if(a.kind==="promote")return s.epoch===3?[s,false]:[next(s,{epoch:s.epoch+1,owner:s.owner==="a"?"b":"a"}),true];
   if((mutant!=="authority"&&!a.authentic)||(mutant!=="identity"&&(a.epoch!==s.epoch||a.owner!==s.owner))||(mutant!=="rollback"&&a.index!==s.index)||(mutant!=="digest"&&a.digest!==s.digest))return [s,false];
   // Restore never changes the authoritative epoch, owner or committed metadata.
   return [{...s,index:a.index,value:a.value},true];
 };
 // Mutants are independently isolated: alternative guard bypasses must not be masked
 // by an unrelated comparison of the same fields.
 const mutants=["authority","identity","rollback","digest"];
 const checks={authority:0,identity:0,rollback:0,digest:0};let edges=0,admitted=0;
 const states=[init],seen=new Set([JSON.stringify(init)]);
 for(let i=0;i<states.length;i++){const s=states[i];for(const a of actions){
 const [t,ok]=step(s,a,"");edges++;if(ok)admitted++;
 if(t.epoch<s.epoch||t.index<s.index||t.digest!==digest(t)||(!ok&&t!==s))throw Error("state invariant");
 if(a.kind==="restore"&&ok&&(!a.authentic||a.owner!==s.owner||a.epoch!==s.epoch||a.index!==s.index||a.value!==s.value))throw Error("restore admission");
 const k=JSON.stringify(t);if(!seen.has(k)){seen.add(k);states.push(t)}
 if(a.kind==="restore"){
 for(const m of mutants){
 // Model a certificate carrying an authoritative digest but independently malformed metadata,
 // or an untrusted digest for changed state. The separate guards must each reject.
 let probe=a;if(m!=="digest")probe={...a,digest:s.digest};
 const [,accepted]=step(s,probe,m);
 const [,correct]=step(s,probe,"");
 if(accepted&&!correct)checks[m]++;
 }
 }
 }}
 if(Object.values(checks).some(x=>x===0))throw Error("missing negative witness");
 return {states:states.length,edges,admitted,mutationWitnesses:checks,scope:"abstract exact checkpoint admission; no signature, crash storage or installation proof"};
}
console.log(JSON.stringify(verify()));
