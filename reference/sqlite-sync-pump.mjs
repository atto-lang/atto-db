export function createPump({store,transport,verify,active,maxPayloadBytes}){
 if(!Number.isSafeInteger(maxPayloadBytes)||maxPayloadBytes<1)throw Error("invalid payload budget");
 let busy=false;
 return async function syncOnce(owner,signal){
  if(busy)return "busy";
  if(signal?.aborted)return "cancelled";
  if(!active(owner))return "stale";
  busy=true;
  try{
   // Host contract: read only durable pending head; no transaction/loan survives this call.
   const e=store.readDurableHead(owner,maxPayloadBytes);
   if(e===null)return "idle";
   if(!e||typeof e.stream!=="string"||!e.stream||typeof e.id!=="string"||!e.id||
      typeof e.key!=="string"||!e.key||typeof e.digest!=="string"||!/^[0-9a-f]{64}$/.test(e.digest)||
      typeof e.version!=="bigint"||e.version<=0n||!(e.payload instanceof Uint8Array))return "invalid";
   if(e.payload.length>maxPayloadBytes)return "backpressure";
   const identity={stream:e.stream,id:e.id,key:e.key,digest:e.digest,version:e.version};
   const request={...identity,payload:e.payload.slice()};
   let receipt;
   try{receipt=await transport.push(request,signal);}catch{return signal?.aborted?"cancelled":"unknown";}
   if(signal?.aborted)return "cancelled";
   if(!active(owner))return "stale";
   if(!receipt||receipt.stream!==identity.stream||receipt.id!==identity.id||
      receipt.digest!==identity.digest||receipt.key!==identity.key)return "invalid";
   // verify is trusted host code, synchronous, and authenticates the complete receipt.
   try{if(verify(receipt)!==true)return "invalid";}catch{return "invalid";}
   if(receipt.status==="conflict"){
    return typeof receipt.version==="bigint"&&receipt.version>=0n&&receipt.sequence===null?"conflict":"invalid";
   }
   if(receipt.status!=="applied"&&receipt.status!=="duplicate")return "unknown";
   if(receipt.version!==identity.version||typeof receipt.sequence!=="bigint"||receipt.sequence<=0n)return "invalid";
   // Host must atomically compare owner incarnation + complete pending identity and persist ACK.
   return store.ackDurableHead(owner,identity,receipt.sequence)===true?"synced":"unknown";
  }finally{busy=false;}
 };
}
