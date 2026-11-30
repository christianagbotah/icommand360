// Explicit opt-in encrypted local recovery, no automatic background upload.
// All writers use Web Locks and compare the exact prior envelope to avoid lost
// updates between tabs. Unsupported browsers remain memory-only.
const encoder=new TextEncoder(),decoder=new TextDecoder();
const TTL=24*60*60*1000;
type Envelope={v:1;salt:number[];iv:number[];cipher:number[];expires:number};
export type Vault={key:CryptoKey;salt:Uint8Array<ArrayBuffer>;expires:number;raw:string|null;slot:string;scope:string};
const random=(n:number)=>crypto.getRandomValues(new Uint8Array(n));
const bytes=(x:unknown,n:number):x is number[]=>Array.isArray(x)&&x.length===n&&x.every(v=>Number.isInteger(v)&&v>=0&&v<=255);
function parse(raw:string):Envelope{
  if(raw.length>600000)throw new Error("Invalid encrypted queue.");
  const x=JSON.parse(raw) as Envelope;
  if(x.v!==1||!Number.isFinite(x.expires)||x.expires>Date.now()+TTL||!bytes(x.salt,16)||!bytes(x.iv,12)||!Array.isArray(x.cipher)||x.cipher.length<16||x.cipher.length>140000||!bytes(x.cipher,x.cipher.length))throw new Error("Invalid encrypted queue.");
  return x;
}
async function derive(pass:string,salt:Uint8Array<ArrayBuffer>){
  const base=await crypto.subtle.importKey("raw",encoder.encode(pass),"PBKDF2",false,["deriveKey"]);
  return crypto.subtle.deriveKey({name:"PBKDF2",salt,iterations:310000,hash:"SHA-256"},base,{name:"AES-GCM",length:256},false,["encrypt","decrypt"]);
}
function supported(){
  if(!window.isSecureContext||!crypto.subtle||!navigator.locks)throw new Error("Encrypted persistence requires a secure browser with cross-tab locking.");
}
export function hasVault(slot:string){return localStorage.getItem(slot)!==null;}
export async function openVault<T>(slot:string,scope:string,pass:string):Promise<{vault:Vault;data:T|null}>{
  supported();if(pass.length<12||pass.length>128)throw new Error("Use a separate 12–128 character passphrase.");
  return navigator.locks.request(slot,async()=>{
    const raw=localStorage.getItem(slot),envelope=raw?parse(raw):null;
    if(envelope&&envelope.expires<=Date.now())throw new Error("Saved queue expired. Discard it before starting again.");
    const salt=envelope?new Uint8Array(envelope.salt):random(16),key=await derive(pass,salt),expires=envelope?.expires??Date.now()+TTL;
    let data:T|null=null;
    if(envelope){
      const plaintext=await crypto.subtle.decrypt({name:"AES-GCM",iv:new Uint8Array(envelope.iv)},key,new Uint8Array(envelope.cipher));
      const decoded=JSON.parse(decoder.decode(plaintext)) as {scope:string;expires:number;data:T};
      if(decoded.scope!==scope||decoded.expires!==expires||expires<=Date.now())throw new Error("Queue belongs to another account or operating scope, or has expired.");
      data=decoded.data;
    }
    return {vault:{key,salt,expires,raw,slot,scope},data};
  });
}
export async function saveVault<T>(vault:Vault,data:T){
  supported();
  await navigator.locks.request(vault.slot,async()=>{
    if(Date.now()>=vault.expires)throw new Error("Encrypted queue expired. No new changes saved.");
    if(localStorage.getItem(vault.slot)!==vault.raw)throw new Error("Queue changed in another tab. Lock and reopen before continuing.");
    const iv=random(12),cipher=await crypto.subtle.encrypt({name:"AES-GCM",iv},vault.key,encoder.encode(JSON.stringify({scope:vault.scope,expires:vault.expires,data})));
    if(Date.now()>=vault.expires)throw new Error("Encrypted queue expired.");
    const raw=JSON.stringify({v:1,salt:Array.from(vault.salt),iv:Array.from(iv),cipher:Array.from(new Uint8Array(cipher)),expires:vault.expires});
    localStorage.setItem(vault.slot,raw);vault.raw=raw;
  });
}
export async function discardVault(slot:string,expected:string|null){
  supported();
  await navigator.locks.request(slot,async()=>{
    if(localStorage.getItem(slot)!==expected)throw new Error("Queue changed in another tab. Reopen before discarding.");
    localStorage.removeItem(slot);
  });
}
