"use client";

import {useEffect,useState,useCallback} from "react";
import {useConfirmAction} from "./ConfirmationProvider";

type Entry={id:number;handover:number;incident:number;reference:string;state:string;can_review:boolean;case?:number|null;reason?:string;review_note?:string;site_name?:string;branch_name?:string};
type Candidate={id:number;reference:string;title:string};
type Payload={results:Entry[];candidates?:Candidate[];total?:number};
async function request<T>(path:string,body?:object):Promise<T>{
  const token=decodeURIComponent((document.cookie.match(/(?:^|; )csrftoken=([^;]*)/)||[])[1]||"");
  const r=await fetch(path,{credentials:"same-origin",cache:"no-store",
    ...(body?{method:"POST",headers:{"Content-Type":"application/json","X-CSRFToken":token},body:JSON.stringify(body)}:{})});
  const data=await r.json();
  if(!r.ok)throw new Error(typeof data.detail==="string"?data.detail:"Request failed. Check your entries and access.");
  return data as T;
}

export function HandoverEscalationPanel({handoverId}:{handoverId:number}){
  const [open,setOpen]=useState(false),[data,setData]=useState<Payload|null>(null);
  const [incident,setIncident]=useState(""),[reason,setReason]=useState(""),[busy,setBusy]=useState(false),[error,setError]=useState("");
  const confirm=useConfirmAction();
  const path="/api/v1/shift-handovers/"+handoverId+"/escalations/";
  async function refresh(){try{setData(await request<Payload>(path));setError("");}catch(e){setData(null);setError(String(e));}}
  async function submit(e:React.FormEvent){
    e.preventDefault();
    if(busy||!incident||reason.trim().length<10)return;
    if(!(await confirm({title:"Request control-room review",description:"An independent manager must approve this request. No dispatch or emergency call is made.",confirmLabel:"Submit request",tone:"caution"})))return;
    setBusy(true);
    try{await request(path,{incident:Number(incident),reason:reason.trim()});setIncident("");setReason("");await refresh();}
    catch(e){setError(String(e));}finally{setBusy(false);}
  }
  return <div className="handover-audit">
    <button type="button" className="secondary" aria-expanded={open} onClick={()=>{setOpen(!open);if(!open)void refresh();}}>Control-room escalation</button>
    {open&&<div className="handover-escalation-content">
      {error&&<p className="handover-alert" role="alert">{error}</p>}
      {!data&&!error&&<p role="status">Loading authorized escalation records…</p>}
      {data?.results.map(x=><p key={x.id}><strong>{x.reference}</strong> · {x.state}{x.case?" · Control-room case #"+x.case:""}</p>)}
      {data&&!(data.candidates?.length)&&<p>No eligible unresolved incidents from this briefing.</p>}
      {!!data?.candidates?.length&&<form className="handover-decision" onSubmit={e=>void submit(e)}>
        <label>Existing unresolved incident<select required value={incident} onChange={e=>setIncident(e.target.value)}>
          <option value="">Select incident</option>{data.candidates.map(x=><option key={x.id} value={x.id}>{x.reference} — {x.title}</option>)}</select></label>
        <label>Reason for independent review<textarea required minLength={10} maxLength={700} value={reason} onChange={e=>setReason(e.target.value)}/></label>
        <button type="submit" className="primary" disabled={busy||!incident||reason.trim().length<10}>Request review</button>
      </form>}
      <small>Existing incident only. No attendance changes, external dispatch or proof of physical response.</small>
    </div>}
  </div>;
}

export default function HandoverEscalationQueue({orgId,branchId,onReviewed}:{orgId:number;branchId:number|null;onReviewed:()=>void}){
  const [data,setData]=useState<Payload|null>(null),[error,setError]=useState("");
  const [selection,setSelection]=useState<Entry|null>(null),[note,setNote]=useState(""),[busy,setBusy]=useState(false);
  const confirm=useConfirmAction();
  const refresh=useCallback(async()=>{
    const q=new URLSearchParams({organisation:String(orgId),state:"pending"});
    if(branchId!==null)q.set("branch",String(branchId));
    try{setData(await request<Payload>("/api/v1/control-room/handover-escalations/?"+q));setError("");}
    catch(e){setData(null);setError(String(e));}
  },[orgId,branchId]);
  useEffect(()=>{void refresh();},[refresh]);
  async function review(action:"approve"|"reject"){
    if(!selection||busy||note.trim().length<10)return;
    if(!(await confirm({title:action==="approve"?"Approve internal case intake":"Reject escalation",
      description:"This records an independent decision. Approval queues or links an existing incident for internal control-room coordination; no external dispatch.",confirmLabel:"Record "+action,tone:"caution"})))return;
    setBusy(true);
    try{await request("/api/v1/control-room/handover-escalations/"+selection.id+"/review/",{action,note:note.trim()});
      setSelection(null);setNote("");await refresh();onReviewed();}
    catch(e){setError(String(e));}finally{setBusy(false);}
  }
  return <section className="command-inbox panel" aria-label="Handover escalation review">
    <div className="command-inbox-heading"><div><h3>Handover escalation review</h3><p>Independent decision required · internal coordination only</p></div>
      <button type="button" onClick={()=>void refresh()}>Refresh</button></div>
    {error&&<p className="handover-alert" role="alert">{error}</p>}
    {!data&&!error&&<p role="status">Loading review queue…</p>}
    {data&&<p>{data.total??0} pending requests{(data.total??0)>100?" · showing first 100":""}</p>}
    <div className="command-inbox-list">{data?.results.map(x=><article key={x.id}>
      <div><strong>{x.reference} · Handover #{x.handover}</strong><p>{x.branch_name} · {x.site_name}</p><p>{x.reason}</p></div>
      {x.can_review?<button type="button" onClick={()=>{setSelection(x);setNote("");}}>Review</button>:<small>Independent manager required</small>}
    </article>)}</div>
    {selection&&<div className="handover-decision"><strong>Review {selection.reference}</strong>
      <label>Decision explanation<textarea minLength={10} maxLength={700} value={note} onChange={e=>setNote(e.target.value)}/></label>
      <div><button type="button" className="secondary" disabled={busy} onClick={()=>setSelection(null)}>Cancel</button>
      <button type="button" className="secondary" disabled={busy||note.trim().length<10} onClick={()=>void review("reject")}>Reject</button>
      <button type="button" className="primary" disabled={busy||note.trim().length<10} onClick={()=>void review("approve")}>Approve intake</button></div></div>}
  </section>;
}
