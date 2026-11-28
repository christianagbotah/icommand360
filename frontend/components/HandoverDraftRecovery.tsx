"use client";

import {useEffect,useRef,useState,type MutableRefObject} from "react";
import {useConfirmAction} from "./ConfirmationProvider";

import {createWriteGate,isDraft,isByteArray,type Draft} from "../lib/handoverDraftSafety";
export type {Draft} from "../lib/handoverDraftSafety";
type Envelope={v:1;salt:number[];iv:number[];cipher:number[];expires:number};
const SLOT="icommand360.handover.encrypted.v1";
const TTL=4*60*60*1000;
const encoder=new TextEncoder();
const decoder=new TextDecoder();
const random=(n:number)=>crypto.getRandomValues(new Uint8Array(n));
async function derive(pass:string,salt:Uint8Array<ArrayBuffer>){
  const material=await crypto.subtle.importKey("raw",encoder.encode(pass),"PBKDF2",false,["deriveKey"]);
  return crypto.subtle.deriveKey({name:"PBKDF2",salt,iterations:310000,hash:"SHA-256"},material,{name:"AES-GCM",length:256},false,["encrypt","decrypt"]);
}
function readEnvelope():Envelope|null{
  const raw=sessionStorage.getItem(SLOT);
  if(!raw)return null;
  try{
    if(raw.length>500000)throw new Error("Invalid envelope.");
    const x=JSON.parse(raw) as Envelope;
    if(x.v!==1||!Number.isFinite(x.expires)||x.expires<=Date.now()||x.expires>Date.now()+TTL||
      !isByteArray(x.salt,16)||!isByteArray(x.iv,12)||!isByteArray(x.cipher,16,100000)){sessionStorage.removeItem(SLOT);return null;}
    return x;
  }catch{sessionStorage.removeItem(SLOT);return null;}
}
export default function HandoverDraftRecovery({scope,draft,onRestore,online,disabled,persist,clearSaved}:{
  scope:string|null;draft:Draft;onRestore:(d:Draft)=>void;online:boolean;disabled:boolean;
  persist:MutableRefObject<((draft:Draft)=>Promise<void>)|null>;
  clearSaved:MutableRefObject<(()=>void)|null>;
}){
  const confirm=useConfirmAction();
  const [pass,setPass]=useState(""),[saved,setSaved]=useState(false),[enabled,setEnabled]=useState(false);
  const [message,setMessage]=useState(""),[working,setWorking]=useState(false);
  const secret=useRef<{key:CryptoKey;salt:Uint8Array<ArrayBuffer>;expires:number}|null>(null);
  const gate=useRef(createWriteGate()),mounted=useRef(false),unlocking=useRef(false);
  const timer=useRef<ReturnType<typeof setTimeout>|null>(null);
  function cancelTimer(){if(timer.current!==null){clearTimeout(timer.current);timer.current=null;}}
  const latest=useRef(draft);latest.current=draft;
  const autoSave=useRef<((value:Draft)=>Promise<void>)|null>(null);
  function clear(){
    gate.current.invalidate();cancelTimer();secret.current=null;setEnabled(false);setSaved(false);setPass("");
    sessionStorage.removeItem(SLOT);
  }
  useEffect(()=>{
    mounted.current=true;
    try{setSaved(!!readEnvelope());}catch{setMessage("Encrypted browser storage is unavailable.");}
    return()=>{mounted.current=false;gate.current.invalidate();cancelTimer();secret.current=null;persist.current=null;clearSaved.current=null;};
  },[persist,clearSaved]);
  useEffect(()=>{
    async function save(value:Draft,explicit:boolean){
      if(explicit){cancelTimer();if(unlocking.current)throw new Error("Finish unlocking recovery before submitting.");}
      const s=secret.current;
      if(!s||!scope)return;
      if(Date.now()>=s.expires){clear();throw new Error("Encrypted recovery expired; enable it again or submit without recovery.");}
      if(!isDraft(value))throw new Error("Invalid draft fields.");
      const token=gate.current.begin(explicit);
      if(token===null)return;
      try{
        const iv=random(12);
        const cipher=await crypto.subtle.encrypt({name:"AES-GCM",iv},s.key,encoder.encode(JSON.stringify({scope,draft:value,expires:s.expires})));
        if(!gate.current.valid(token)||!mounted.current||Date.now()>=s.expires){
          if(explicit)throw new Error("Recovery changed or expired; no submission was sent.");
          return;
        }
        const envelope:Envelope={v:1,salt:Array.from(s.salt),iv:Array.from(iv),cipher:Array.from(new Uint8Array(cipher)),expires:s.expires};
        sessionStorage.setItem(SLOT,JSON.stringify(envelope));setSaved(true);setMessage("Encrypted draft saved in this browser tab.");
      }finally{gate.current.finish(token);}
    }
    persist.current=value=>save(value,true);
    autoSave.current=value=>save(value,false);
    clearSaved.current=()=>{if(secret.current){try{clear();}catch{setMessage("Could not remove saved draft. Clear this browser tab's storage.");}}};
    return()=>{autoSave.current=null;persist.current=null;clearSaved.current=null;gate.current.invalidate();cancelTimer();};
  },[scope,persist,clearSaved]);
  useEffect(()=>{
    if(!enabled)return;
    const timer=setInterval(()=>{
      if(secret.current&&secret.current.expires<=Date.now()){
        try{clear();}catch{}setMessage("Encrypted draft expired. Open form remains in memory only.");
      }
    },30000);
    return()=>clearInterval(timer);
  },[enabled]);
  const serialized=JSON.stringify(draft);
  useEffect(()=>{
    if(!enabled||!scope||disabled)return;
    timer.current=setTimeout(()=>{timer.current=null;void autoSave.current?.(JSON.parse(serialized) as Draft).catch(()=>{if(mounted.current)setMessage("Draft could not be saved. Keep this page open.");});},300);
    return()=>cancelTimer();
  },[enabled,scope,serialized,disabled,persist]);
  async function unlock(){
    if(!scope||pass.length<12||pass.length>128||working||unlocking.current)return;
    unlocking.current=true;setWorking(true);setMessage("");
    try{
      const envelope=readEnvelope(),salt=envelope?new Uint8Array(envelope.salt):random(16);
      const key=await derive(pass,salt);
      if(!mounted.current)return;
      if(envelope){
        const plain=await crypto.subtle.decrypt({name:"AES-GCM",iv:new Uint8Array(envelope.iv)},key,new Uint8Array(envelope.cipher));
        const recovered=JSON.parse(decoder.decode(plain)) as {scope:string;draft:Draft;expires:number};
        if(recovered.scope!==scope)throw new Error("Draft belongs to another account or operating scope.");
        if(recovered.expires!==envelope.expires||recovered.expires<=Date.now()||!isDraft(recovered.draft))throw new Error("Invalid draft.");
        if(latest.current.summary||latest.current.submissionId){
          if(!(await confirm({title:"Restore encrypted draft",description:"Replace the open form with the encrypted draft from this tab?",confirmLabel:"Restore draft",tone:"caution"})))return;
        }
        if(!mounted.current)return;
        onRestore(recovered.draft);
      }
      secret.current={key,salt,expires:envelope?.expires??Date.now()+TTL};setEnabled(true);setPass("");
      setMessage(envelope?"Draft unlocked. Check current duties before submitting.":"Encrypted autosave enabled for four hours.");
    }catch(e){if(mounted.current)setMessage(e instanceof Error&&e.message.includes("another account")?e.message:"Unable to unlock draft. Check your passphrase or browser storage.");}
    finally{unlocking.current=false;if(mounted.current)setWorking(false);}
  }
  async function discard(){
    if(!(await confirm({title:"Discard draft and retry identifier",description:"First check the handover register if you previously attempted submission. This clears the encrypted copy and open form, not any server record.",confirmLabel:"Discard draft",tone:"caution"})))return;
    if(!mounted.current)return;
    try{clear();}catch{setMessage("Unable to clear browser storage.");return;}
    onRestore({outgoing:null,incoming:null,summary:"",incidentNotes:"",equipment:[],submissionId:null});setMessage("Draft cleared.");
  }
  return <div className="handover-review-note">
    <strong>Private draft recovery</strong>
    <p>Unsent details stay in this open page by default. Optionally encrypt a same-tab recovery copy for four hours using a separate passphrase. Avoid shared devices. No automatic upload.</p>
    {!scope&&<p>Connect and verify your account and branch before enabling recovery.</p>}
    {!enabled&&scope&&<div className="handover-form-grid">
      <label>{saved?"Unlock saved draft":"Set recovery passphrase"}<input type="password" minLength={12} maxLength={128} autoComplete="off" value={pass} disabled={working||disabled} onChange={e=>setPass(e.target.value)}/></label>
      <button type="button" className="secondary" disabled={pass.length<12||working||disabled} onClick={()=>void unlock()}>{working?"Unlocking…":saved?"Restore encrypted draft":"Enable encrypted autosave"}</button>
    </div>}
    {enabled&&<p>{online?"Connected":"Offline"} · Encrypted autosave enabled</p>}
    <button type="button" className="secondary" disabled={working||disabled} onClick={()=>void discard()}>Discard draft</button>
    {message&&<p role="status">{message}</p>}
  </div>;
}
