"use client";
import {useEffect,useRef,useState} from "react";
import {parseSignedResponse,type SignedResponse} from "../lib/postProofTransfer";

type Detector=new(options:{formats:string[]})=>{detect(image:ImageBitmap):Promise<{rawValue:string}[]>};
type NfcRecord={recordType:string;encoding?:string;data?:DataView};
type NfcReading=Event&{message:{records:NfcRecord[]}};
type Nfc=new()=>EventTarget&{
 scan(options:{signal:AbortSignal}):Promise<void>;
 write(message:{records:{recordType:"text";data:string}[]},options:{signal:AbortSignal;overwrite:false}):Promise<void>;
};
function available(){return window as unknown as {BarcodeDetector?:Detector;NDEFReader?:Nfc};}
type Props={challenge:{message:string;expires_at:string}|null;disabled:boolean;onResponse:(value:SignedResponse)=>void};

export default function PostProofTransfer({challenge,disabled,onResponse}:Props){
 const [text,setText]=useState(""),[error,setError]=useState(""),[notice,setNotice]=useState(""),[working,setWorking]=useState(false);
 const [cap,setCap]=useState({qr:false,nfc:false});
 const active=useRef(true),operation=useRef<AbortController|null>(null);
 useEffect(()=>{active.current=true;const api=available();setCap({qr:!!api.BarcodeDetector,nfc:!!api.NDEFReader&&window.isSecureContext});
 return()=>{active.current=false;operation.current?.abort();operation.current=null;};},[]);
 function load(raw:string){const result=parseSignedResponse(raw);onResponse(result);setText("");setNotice("Signed response loaded. Review and confirm separately.");}
 function run(action:(signal:AbortSignal)=>Promise<void>){
  if(disabled||operation.current)return;
  const c=new AbortController();operation.current=c;setWorking(true);setError("");setNotice("");
  const timer=window.setTimeout(()=>c.abort(),15000);
  void action(c.signal).catch(e=>{if(active.current&&operation.current===c)setError(c.signal.aborted?"Transfer cancelled or timed out.":String(e instanceof Error?e.message:"Transfer failed."));}).finally(()=>{
   window.clearTimeout(timer);if(active.current&&operation.current===c){operation.current=null;setWorking(false);}
  });
 }
 function accept(raw:string,signal:AbortSignal){if(active.current&&!signal.aborted)load(raw);}
 function download(){
  if(!challenge||Date.parse(challenge.expires_at)<=Date.now())return;
  const url=URL.createObjectURL(new Blob([challenge.message],{type:"application/json"}));
  const link=document.createElement("a");link.href=url;link.download="icommand360-challenge.json";link.click();window.setTimeout(()=>URL.revokeObjectURL(url),1000);
 }
 async function scanNfc(signal:AbortSignal){
  const Reader=available().NDEFReader;if(!Reader)throw new Error("NFC not supported.");
  const reader=new Reader();let finish:()=>void=()=>{};
  const payload=new Promise<string>((resolve,reject)=>{
   const reading=(event:Event)=>{
    try{
     const records=(event as NfcReading).message.records;
     if(records.length!==1||records[0].recordType!=="text"||!records[0].data||records[0].data.byteLength>512||
       (records[0].encoding&&records[0].encoding!=="utf-8"))throw new Error("Expected one bounded UTF-8 text record.");
     resolve(new TextDecoder("utf-8",{fatal:true}).decode(records[0].data));
    }catch(e){reject(e);}
   };
   const failure=()=>reject(new Error("NFC reading failed."));
   const abort=()=>reject(new Error("NFC cancelled."));
   reader.addEventListener("reading",reading);reader.addEventListener("readingerror",failure);signal.addEventListener("abort",abort,{once:true});
   finish=()=>{reader.removeEventListener("reading",reading);reader.removeEventListener("readingerror",failure);signal.removeEventListener("abort",abort);};
  });
  // Start both promises together so cancellation cannot leave an unhandled rejection.
  try{const [,raw]=await Promise.all([reader.scan({signal}),payload]);accept(raw,signal);}
  finally{finish();operation.current?.abort();}
 }
 const locked=disabled||working;
 return <div className="handover-review-note"><h4>Local device transfer</h4>
 <p>Use the approved external signer. Files, QR images and NFC records are decoded locally; nothing is submitted until you confirm below.</p>
 {challenge&&<div className="handover-actions"><button type="button" className="secondary" disabled={locked} onClick={download}>Save challenge JSON</button>
 {cap.nfc&&<button type="button" className="secondary" disabled={locked} onClick={()=>run(async signal=>{
  if(Date.parse(challenge.expires_at)<=Date.now())throw new Error("Challenge expired.");
  const Reader=available().NDEFReader;if(!Reader)throw new Error("NFC not supported.");
  setNotice("Tap a blank, dedicated approved NFC tag; existing records will not be overwritten.");
  await new Reader().write({records:[{recordType:"text",data:challenge.message}]},{signal,overwrite:false});
  if(active.current&&!signal.aborted)setNotice("Challenge written to blank tag. Treat it as short-lived operational data.");
 })}>Write challenge to blank NFC tag</button>}</div>}
 <label>Paste canonical signed response<textarea value={text} maxLength={512} rows={3} disabled={locked} autoComplete="off" onChange={e=>setText(e.target.value)}/></label>
 <button type="button" className="secondary" disabled={locked||!text.trim()} onClick={()=>{setError("");try{load(text);}catch(e){setError(String(e instanceof Error?e.message:"Invalid response."));}}}>Load signed response</button>
 <label>Import signed response JSON<input type="file" accept=".json,application/json,text/plain" disabled={locked} onChange={e=>{
  const file=e.target.files?.[0];e.target.value="";if(!file)return;
  run(async signal=>{if(file.size>512)throw new Error("Response file exceeds 512 bytes.");accept(await file.text(),signal);});
 }}/></label>
 {cap.qr&&<label>Import signed-response QR image (local only)<input type="file" accept="image/png,image/jpeg,image/webp" disabled={locked} onChange={e=>{
  const file=e.target.files?.[0];e.target.value="";if(!file)return;
  run(async signal=>{
   if(file.size>2*1024*1024)throw new Error("QR image exceeds 2 MB.");
   const Detector=available().BarcodeDetector;if(!Detector)throw new Error("QR decoding unsupported.");
   const bitmap=await createImageBitmap(file);
   try{if(bitmap.width*bitmap.height>8000000)throw new Error("QR image is too large.");
    const results=await new Detector({formats:["qr_code"]}).detect(bitmap);
    if(results.length!==1)throw new Error("Exactly one response QR code is required.");
    accept(results[0].rawValue,signal);
   }finally{bitmap.close();}
  });
 }}/></label>}
 {cap.nfc&&<button className="secondary" type="button" disabled={locked} onClick={()=>run(scanNfc)}>Read signed response from NFC tag</button>}
 {working&&<button className="secondary" type="button" onClick={()=>operation.current?.abort()}>Cancel transfer</button>}
 {error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}
 {!cap.qr&&!cap.nfc&&<small>Use JSON or paste on browsers without local QR/NFC support.</small>}
 </div>;
}
