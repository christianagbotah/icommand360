"use client";
import {useConfirmAction} from "./ConfirmationProvider";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle, BellRing, CheckCircle2, Clock3, ExternalLink,
  Flag, RefreshCw, ShieldAlert, ShieldCheck,
} from "lucide-react";

type ExceptionItem = {
  id:number; kind:"missed_round"|"incomplete_round"|"checkpoint_flag";
  status:"open"|"acknowledged"|"resolved"; description:string;
  opened_at:string; round_id:number; route_name:string; site_name:string;
  branch:number; branch_name:string; officer_name:string;
  checkpoint_name:string|null; review_note:string;
  acknowledged_at:string|null; resolved_at:string|null;
  incident:number|null; incident_reference:string|null; escalated_at:string|null;
  control_room_case:number|null;control_room_state:string|null;
};
type ExceptionResponse = {results:ExceptionItem[];status_filter:string;as_of:string;notice:string;limit:number;page:number;total:number;summary:Record<string,number>};
type ReviewAction = "acknowledge"|"resolve"|"escalate";
const API="/api/v1/patrol/exceptions/";
function csrfCookie(){
  const match=typeof document==="undefined"?null:document.cookie.match(/(?:^|; )csrftoken=([^;]*)/);
  return match?decodeURIComponent(match[1]):"";
}
function formatDate(value:string|null){
  if(!value)return "—";
  return new Date(value).toLocaleString("en-GH",{timeZone:"Africa/Accra",dateStyle:"medium",timeStyle:"short"});
}
function title(kind:ExceptionItem["kind"]){
  return kind==="missed_round"?"Missed patrol":
    kind==="incomplete_round"?"Unfinished patrol":"Checkpoint observation";
}
async function fetchJson<T>(url:string,options:RequestInit={}):Promise<T>{
  const response=await fetch(url,{
    cache:"no-store",credentials:"same-origin",...options,
    headers:{
      ...(options.body?{"Content-Type":"application/json","X-CSRFToken":csrfCookie()}:{}),
      ...options.headers,
    },
  });
  let data:Record<string,unknown>={};
  try{data=await response.json() as Record<string,unknown>}catch{}
  if(!response.ok){
    throw new Error(typeof data.detail==="string"?data.detail:
      Object.entries(data).map(([k,v])=>`${k}: ${String(v)}`).join(" · ")||`Request failed (${response.status})`);
  }
  return data as T;
}

export default function PatrolExceptions({orgId,branchId}:{orgId:number;branchId:number|null}){
  const confirmAction=useConfirmAction();
  const [filter,setFilter]=useState<"active"|"all">("active");
  const [items,setItems]=useState<ExceptionItem[]>([]);
  const [loading,setLoading]=useState(true);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [notice,setNotice]=useState("");
  const [selection,setSelection]=useState<{id:number;action:ReviewAction}|null>(null);
  const [reviewNote,setReviewNote]=useState("");
  const [lastRefresh,setLastRefresh]=useState("");
  const [page,setPage]=useState(1),[total,setTotal]=useState(0),[summary,setSummary]=useState<Record<string,number>>({});
  const generation=useRef(0);
  const refresh=useCallback(async()=>{
    const current=++generation.current;setLoading(true);setError("");setItems([]);
    try{
      const params=new URLSearchParams({organisation:String(orgId),status:filter,page:String(page)});
      if(branchId)params.set("branch",String(branchId));
      const result=await fetchJson<ExceptionResponse>(API+"?"+params.toString());
      if(current!==generation.current)return;
      setItems(result.results);setTotal(result.total);setSummary(result.summary);
      setLastRefresh(result.as_of);
    }catch(e){
      if(current===generation.current){setError(e instanceof Error?e.message:"Supervisor alerts could not be loaded.");setTotal(0);setSummary({});}
    }finally{if(current===generation.current)setLoading(false)}
  },[orgId,branchId,filter,page]);
  useEffect(()=>{setSelection(null);void refresh();return()=>{generation.current++;};},[refresh]);

  const counts={open:summary.open||0,acknowledged:summary.acknowledged||0,escalated:summary.escalated||0};

  async function decide(e:React.FormEvent){
    e.preventDefault();
    if(!selection || busy || reviewNote.trim().length<10)return;
    if(selection.action==="escalate"&&!(await confirmAction({
      title:"Escalate patrol exception",
      description:"Create or link a scoped incident and open an internal control-room case. No external dispatch, call or SMS is sent.",
      confirmLabel:"Open control-room case",tone:"caution",
    })))return;
    setBusy(true);setError("");setNotice("");
    try{
      const path=API+selection.id+"/"+(selection.action==="escalate"?"escalate/":"review/");
      const body=selection.action==="escalate"?
        {note:reviewNote.trim()}:{action:selection.action,note:reviewNote.trim()};
      const result=await fetchJson<{incident_reference?:string;case_id?:number}>(path,{
        method:"POST",body:JSON.stringify(body),
      });
      setNotice(selection.action==="escalate"?
        `Incident ${result.incident_reference||""} queued for internal control-room review as case #${result.case_id}.`:
        selection.action==="acknowledge"?"Supervisor acknowledgment saved in the audit log.":
        "Exception resolved. The review history is retained.");
      setSelection(null);setReviewNote("");
      await refresh();
    }catch(err){setError(err instanceof Error?err.message:"The review action could not be saved.")}
    finally{setBusy(false)}
  }
  function choose(item:ExceptionItem,action:ReviewAction){
    setSelection({id:item.id,action});setReviewNote("");
    setError("");setNotice("");
  }
  return <section className="patrol-exception-panel">
    <div className="patrol-exception-heading">
      <div><h3><ShieldAlert size={20}/> Supervisor exception inbox</h3>
        <p>Review missed patrols, unfinished rounds and officer-reported checkpoint conditions.</p></div>
      <div className="patrol-exception-controls">
        <select value={filter} aria-label="Filter patrol exceptions" onChange={e=>{setFilter(e.target.value as "active"|"all");setPage(1);}}>
          <option value="active">Active reviews</option><option value="all">All, including resolved</option>
        </select>
        <button aria-label="Refresh exceptions" onClick={()=>void refresh()} disabled={loading||busy}><RefreshCw size={17}/></button>
      </div>
    </div>
    <div className="patrol-exception-kpis">
      <div><span>Open</span><strong>{counts.open}</strong></div>
      <div><span>Acknowledged</span><strong>{counts.acknowledged}</strong></div>
      <div><span>Escalated to incidents</span><strong>{counts.escalated}</strong></div>
    </div>
    <p className="patrol-exception-disclosure"><BellRing size={16}/> Server alerts refresh on a five-minute scan cycle. This inbox does not send SMS, email, push notifications or independently verify guards’ locations.</p>
    {error&&<div className="patrol-error"><AlertTriangle size={17}/>{error}</div>}
    {notice&&<div className="patrol-notice"><ShieldCheck size={17}/>{notice}</div>}
    {loading?<div className="patrol-empty"><RefreshCw size={18}/> Loading review queue…</div>:
      !items.length?<div className="patrol-empty"><CheckCircle2 size={23}/>No patrol exceptions match this filter.</div>:
      <div className="patrol-exception-list">{items.map(item=><article className="patrol-exception-card" key={item.id}>
        <div className="patrol-exception-card-title">
          <div><span className="patrol-exception-type"><Flag size={13}/>{title(item.kind)}</span>
            <h4>{item.route_name} <span>· {item.site_name}</span></h4>
            <p>{item.branch_name} · {item.officer_name} · {formatDate(item.opened_at)}</p></div>
          <span className={`patrol-review-status ${item.status}`}>{item.status.replaceAll("_"," ")}</span>
        </div>
        <div className="patrol-exception-description">{item.description}</div>
        {item.incident_reference&&<div className="patrol-escalated-label"><ExternalLink size={14}/> Linked security incident: <strong>{item.incident_reference}</strong></div>}
        {item.control_room_case&&<p>Control-room case #{item.control_room_case} · {item.control_room_state}</p>}
        {(item.acknowledged_at||item.resolved_at)&&<div className="patrol-exception-history">
          <Clock3 size={14}/>
          {item.acknowledged_at&&<span>Acknowledged {formatDate(item.acknowledged_at)}</span>}
          {item.resolved_at&&<span>Resolved {formatDate(item.resolved_at)}</span>}
          {item.review_note&&<span>Latest review: {item.review_note}</span>}
        </div>}
        {item.status!=="resolved"&&<div className="patrol-exception-actions">
          {item.status==="open"&&<button disabled={busy} onClick={()=>choose(item,"acknowledge")}><CheckCircle2 size={15}/> Acknowledge</button>}
          {item.status==="acknowledged"&&<button disabled={busy} onClick={()=>choose(item,"resolve")}><ShieldCheck size={15}/> Resolve</button>}
          {!item.control_room_case&&<button className="escalate" disabled={busy} onClick={()=>choose(item,"escalate")}><AlertTriangle size={15}/> {item.incident?"Open control-room case":"Escalate incident"}</button>}
        </div>}
        {selection?.id===item.id&&<form className="patrol-exception-review" onSubmit={e=>void decide(e)}>
          <strong>{selection.action==="escalate"?"Escalate to control room":selection.action==="acknowledge"?"Acknowledge exception":"Resolve exception"}</strong>
          <label>Supervisor explanation<textarea autoFocus rows={3} required minLength={10} maxLength={700}
            value={reviewNote} onChange={e=>setReviewNote(e.target.value)} placeholder="Describe your findings or next action (at least 10 characters)"/></label>
          <div><button type="button" className="cancel" onClick={()=>{setSelection(null);setReviewNote("")}} disabled={busy}>Cancel</button>
            <button type="submit" className="patrol-primary" disabled={busy||reviewNote.trim().length<10}>
              {busy?"Saving…":"Confirm "+selection.action}</button></div>
        </form>}
      </article>)}</div>}
    <div className="handover-pagination"><button type="button" className="secondary" disabled={page<=1||loading||busy} onClick={()=>setPage(p=>p-1)}>Previous</button><button type="button" className="secondary" disabled={page*25>=total||loading||busy} onClick={()=>setPage(p=>p+1)}>Next</button></div>
    <small className="patrol-exception-refresh">{total} matching alerts · Page {page} · Last refresh {formatDate(lastRefresh)} · Acknowledgments and incident escalation are audited.</small>
  </section>;
}
