"use client";
import {useEffect,useRef,useState} from "react";
import {useConfirmAction} from "./ConfirmationProvider";
type Target={id:number;label:string};
type Ticket={event_id:string;ticket:string;capture_until:string;sync_until:string};
type Entry={ticket:Ticket;label:string;action:string;claimed_at:string|null;error:string};
type Receipt={id:number;kind:string;target_id:number;action:string;claimed_at:string;received_at:string;conflict:boolean;state:string;officer?:string;site?:string;can_review?:boolean;review_note:string};
const date=(value:string)=>new Date(value).toLocaleString("en-GH",{dateStyle:"medium",timeStyle:"short",timeZone:"Africa/Accra"});
async function api<T>(path:string,body?:object):Promise<T>{
  const csrf=decodeURIComponent((document.cookie.match(/(?:^|; )csrftoken=([^;]*)/)||[])[1]||"");
  const response=await fetch("/api/v1/offline-duty/"+path,{credentials:"same-origin",cache:"no-store",...(body?{method:"POST",headers:{"Content-Type":"application/json","X-CSRFToken":csrf},body:JSON.stringify(body)}:{})});
  const data=await response.json();
  if(!response.ok)throw new Error(typeof data.detail==="string"?data.detail:Object.entries(data).map(([k,v])=>k+": "+String(v)).join(" · "));
  return data as T;
}
export default function OfflineDutyQueue({kind,targets}:{kind:"duty"|"patrol";targets:Target[]}){
  const [entries,setEntries]=useState<Entry[]>([]),[online,setOnline]=useState(true),[target,setTarget]=useState(""),[action,setAction]=useState(kind==="duty"?"check-in":"start"),[message,setMessage]=useState(""),[busy,setBusy]=useState(false);
  const lock=useRef(false),mounted=useRef(false),confirm=useConfirmAction();
  useEffect(()=>{mounted.current=true;const update=()=>setOnline(navigator.onLine);update();window.addEventListener("online",update);window.addEventListener("offline",update);return()=>{mounted.current=false;window.removeEventListener("online",update);window.removeEventListener("offline",update);};},[]);
  useEffect(()=>{if(!entries.length)return;const prevent=(e:BeforeUnloadEvent)=>{e.preventDefault();e.returnValue="";};window.addEventListener("beforeunload",prevent);return()=>window.removeEventListener("beforeunload",prevent);},[entries.length]);
  async function prepare(){
    if(lock.current||!online||!target||entries.length>=10)return;
    const selected=targets.find(x=>String(x.id)===target);if(!selected)return;
    lock.current=true;setBusy(true);setMessage("");
    try{
      const ticket=await api<Ticket>("prepare/",{kind,target_id:selected.id,action});
      if(mounted.current)setEntries(rows=>[...rows,{ticket,label:selected.label,action,claimed_at:null,error:""}]);
    }catch(e){if(mounted.current)setMessage(String(e));}finally{lock.current=false;if(mounted.current)setBusy(false);}
  }
  async function sync(){
    if(lock.current||!online)return;
    lock.current=true;setBusy(true);setMessage("");
    try{
      if(!(await confirm({title:"Submit delayed duty reports",description:"The server records these as self-reported claims for independent review, not as online check-ins or verified patrol completion.",confirmLabel:"Synchronize reports",tone:"caution"})))return;
      for(const entry of entries.filter(x=>x.claimed_at)){
        if(!mounted.current)break;
        try{
          const result=await api<{receipt:Receipt;replayed:boolean}>("sync/",{ticket:entry.ticket.ticket,claimed_at:entry.claimed_at});
          if(mounted.current){setEntries(rows=>rows.filter(x=>x.ticket.event_id!==entry.ticket.event_id));setMessage("Receipt #"+result.receipt.id+" recorded"+(result.receipt.conflict?" with a conflict for review.":".")+" No online duty record changed.");}
        }catch(e){if(mounted.current)setEntries(rows=>rows.map(x=>x.ticket.event_id===entry.ticket.event_id?{...x,error:String(e)}:x));}
      }
    }finally{lock.current=false;if(mounted.current)setBusy(false);}
  }
  return <section className="handover-review-note" aria-label="Delayed duty reports">
    <h4>Delayed {kind==="duty"?"attendance":"patrol"} reports · {online?"Connected":"Offline"}</h4>
    <p>Prepare a signed report before losing connectivity, capture your claimed time while this page remains open, then explicitly synchronize. No checkpoint codes, location data or evidence are stored. Closing or leaving this page loses unsynchronized reports.</p>
    <div className="handover-form-grid">
      <label>Duty or patrol<select disabled={busy||!online} value={target} onChange={e=>setTarget(e.target.value)}><option value="">Choose assignment</option>{targets.map(t=><option key={t.id} value={t.id}>{t.label}</option>)}</select></label>
      <label>Report action<select disabled={busy||!online} value={action} onChange={e=>setAction(e.target.value)}>{(kind==="duty"?["check-in","check-out"]:["start","finish"]).map(a=><option key={a} value={a}>{a}</option>)}</select></label>
      <button type="button" className="secondary" disabled={busy||!online||!target||entries.length>=10} onClick={()=>void prepare()}>Prepare offline report</button>
    </div>
    {entries.map(x=><article key={x.ticket.event_id} className="handover-review-note"><strong>{x.label} · {x.action}</strong><p>Capture by {date(x.ticket.capture_until)} · Sync by {date(x.ticket.sync_until)}</p>
      {x.claimed_at?<p>Claimed at {date(x.claimed_at)}</p>:<button type="button" className="secondary" disabled={busy||Date.now()>Date.parse(x.ticket.capture_until)} onClick={()=>setEntries(rows=>rows.map(r=>r.ticket.event_id===x.ticket.event_id?{...r,claimed_at:new Date().toISOString()}:r))}>Capture claimed time now</button>}
      <button type="button" className="secondary" disabled={busy} onClick={async()=>{if(await confirm({title:"Discard unsynchronized report",description:"If synchronization was attempted, a receipt may already exist on the server. Discarding only clears this local item.",confirmLabel:"Discard report",tone:"caution"}))setEntries(rows=>rows.filter(r=>r.ticket.event_id!==x.ticket.event_id));}}>Discard</button>
      {x.error&&<p role="alert">{x.error}</p>}</article>)}
    <button type="button" className="primary" disabled={busy||!online||!entries.some(x=>x.claimed_at)} onClick={()=>void sync()}>Synchronize captured reports</button>
    {message&&<p role="status">{message}</p>}
  </section>;
}
export function OfflineDutyReview({organisation,branch}:{organisation:number|null;branch:number|null}){
  const [open,setOpen]=useState(false),[rows,setRows]=useState<Receipt[]>([]),[total,setTotal]=useState(0),[page,setPage]=useState(1),[state,setState]=useState("pending"),[error,setError]=useState(""),[selected,setSelected]=useState<number|null>(null),[note,setNote]=useState(""),[busy,setBusy]=useState(false);
  const version=useRef(0),lock=useRef(false),confirm=useConfirmAction();
  async function reload(){const seq=++version.current;const q=new URLSearchParams({page:String(page),state});if(organisation!==null)q.set("organisation",String(organisation));if(branch!==null)q.set("branch",String(branch));try{const r=await api<{results:Receipt[];total:number}>("review/?"+q);if(seq===version.current){setRows(r.results);setTotal(r.total);setError("");}}catch(e){if(seq===version.current){setRows([]);setTotal(0);setError(String(e));}}}
  useEffect(()=>{setRows([]);setTotal(0);setSelected(null);setNote("");if(open)void reload();return()=>{version.current++;};},[open,organisation,branch,page,state]);
  async function decide(action:"acknowledge"|"reject"){
    if(lock.current||selected===null||note.trim().length<10)return;lock.current=true;const seq=version.current;
    try{if(!(await confirm({title:"Review delayed report",description:"This decision documents a report only. Use the separate attendance or patrol correction workflow for any authoritative changes.",confirmLabel:"Record decision",tone:"caution"}))||seq!==version.current)return;
      setBusy(true);await api("review/"+selected+"/",{action,note});if(seq===version.current){setSelected(null);setNote("");await reload();}
    }catch(e){if(seq===version.current)setError(String(e));}finally{lock.current=false;setBusy(false);}
  }
  return <section className="handover-review-note" aria-label="Delayed duty review"><h4>Delayed duty and patrol review</h4><button type="button" className="secondary" aria-expanded={open} onClick={()=>setOpen(!open)}>{open?"Hide reports":"Open reports"}</button>
    {open&&<><label>Status<select value={state} onChange={e=>{setState(e.target.value);setPage(1);}}>{["pending","acknowledged","rejected","all"].map(s=><option key={s}>{s}</option>)}</select></label><button type="button" className="secondary" onClick={()=>void reload()}>Refresh reports</button><p>{total} reports</p>{error&&<p role="alert">{error}</p>}
      {rows.map(r=><article className="handover-review-note" key={r.id}><strong>{r.officer} · {r.site} · {r.kind} #{r.target_id} · {r.action}</strong><p>Claimed {date(r.claimed_at)} · Received {date(r.received_at)}</p><p>{r.state}{r.conflict?" · Conflict with server state":""}</p>{r.review_note&&<p>{r.review_note}</p>}{r.can_review&&<button type="button" className="secondary" onClick={()=>{setSelected(r.id);setNote("");}}>Review report</button>}</article>)}
      {selected!==null&&<div><label>Independent review note<textarea value={note} maxLength={700} onChange={e=>setNote(e.target.value)}/></label><button type="button" className="secondary" disabled={busy||note.trim().length<10} onClick={()=>void decide("reject")}>Reject report</button><button type="button" className="primary" disabled={busy||note.trim().length<10} onClick={()=>void decide("acknowledge")}>Acknowledge report</button></div>}
      <div className="handover-pagination"><button type="button" disabled={page===1} onClick={()=>setPage(p=>p-1)}>Previous</button><button type="button" disabled={page*25>=total} onClick={()=>setPage(p=>p+1)}>Next</button></div></>}
  </section>;
}
