"use client";

import {useCallback,useEffect,useState} from "react";
import {AlertTriangle,CheckCircle2,Clock3,RefreshCw,ShieldAlert} from "lucide-react";

type Escalation={
  id:number;case_id:number;organisation:number;branch:number;branch_name:string;
  reference:string;title:string;severity:string;site_name:string;
  reason:"unanswered"|"declined";generation:number;created_at:string;
  cleared_at:string|null;acknowledged_at:string|null;acknowledged_by:string|null;
  acknowledgment_note:string;assignment_status:string;case_state:string;assigned_name:string|null;
  hq_due_at:string|null;hq_escalated_at:string|null;hq_inbox_recipients:number;
};
function csrftoken(){
  if(typeof document==="undefined")return "";
  const match=document.cookie.match(/(?:^|; )csrftoken=([^;]*)/);
  return match?decodeURIComponent(match[1]):"";
}
function date(value:string|null){
  return value?new Date(value).toLocaleString("en-GH",{timeZone:"Africa/Accra",dateStyle:"medium",timeStyle:"short"}):"—";
}
async function api<T>(path:string,opts:RequestInit={}):Promise<T>{
  const response=await fetch("/api/v1/control-room/assignment-escalations/"+path,{
    ...opts,cache:"no-store",credentials:"same-origin",
    headers:{
      ...(opts.body?{"Content-Type":"application/json","X-CSRFToken":csrftoken()}:{}),
      ...opts.headers,
    },
  });
  let data:Record<string,unknown>={};
  try{data=await response.json() as Record<string,unknown>}catch{}
  if(!response.ok)throw new Error(typeof data.detail==="string"?data.detail:
    Object.entries(data).map(([k,v])=>`${k}: ${String(v)}`).join(" · ")||
    `Request failed (${response.status})`);
  return data as T;
}

export default function ControlRoomEscalations({orgId,branchId,refreshKey}:{
  orgId:number;branchId:number|null;refreshKey:number;
}){
  const [items,setItems]=useState<Escalation[]>([]);
  const [showHistory,setShowHistory]=useState(false);
  const [loading,setLoading]=useState(true);
  const [busy,setBusy]=useState(false);
  const [selected,setSelected]=useState<number|null>(null);
  const [note,setNote]=useState("");
  const [error,setError]=useState("");
  const [notice,setNotice]=useState("");
  const [checkedAt,setCheckedAt]=useState("");
  const load=useCallback(async(silent=false)=>{
    if(!silent)setLoading(true);
    try{
      const params=new URLSearchParams({
        organisation:String(orgId),status:showHistory?"all":"active",
      });
      if(branchId)params.set("branch",String(branchId));
      const result=await api<{results:Escalation[];as_of:string}>("?"+params);
      setItems(result.results);
      setCheckedAt(result.as_of);
      if(!silent)setError("");
    }catch(e){setError(e instanceof Error?e.message:"Cannot retrieve reassignment queue.")}
    finally{if(!silent)setLoading(false)}
  },[orgId,branchId,showHistory]);
  useEffect(()=>{void load()},[load,refreshKey]);
  useEffect(()=>{
    const task=setInterval(()=>{
      if(document.visibilityState==="visible")void load(true);
    },60000);
    return ()=>clearInterval(task);
  },[load]);
  async function acknowledge(e:React.FormEvent){
    e.preventDefault();
    if(selected===null||busy||note.trim().length<10)return;
    setBusy(true);setError("");setNotice("");
    try{
      await api(`${selected}/acknowledge/`,{
        method:"POST",body:JSON.stringify({note:note.trim()}),
      });
      setNotice("Review acknowledged and audited. This item remains open until reassignment.");
      setSelected(null);setNote("");
      await load(true);
    }catch(e){setError(e instanceof Error?e.message:"Unable to acknowledge this escalation.")}
    finally{setBusy(false)}
  }
  const outstanding=items.filter(x=>x.cleared_at===null).length;
  const hqElevated=items.filter(x=>x.cleared_at===null&&x.hq_escalated_at!==null).length;
  return <section className="cr-reassignment-queue">
    <header>
      <div><h3><ShieldAlert size={18}/> Reassignment escalation queue</h3>
        <p>Unanswered or declined responder requests needing management attention.</p></div>
      <div className="cr-reassignment-tools">
        <span>{outstanding} outstanding</span>
        {hqElevated>0&&<span className="cr-hq-urgent">{hqElevated} elevated to HQ</span>}
        <button onClick={()=>setShowHistory(!showHistory)}>{showHistory?"Active only":"View history"}</button>
        <button aria-label="Refresh escalations" disabled={loading||busy} onClick={()=>void load()}>
          <RefreshCw size={16}/>
        </button>
      </div>
    </header>
    {error&&<p className="command-room-error"><AlertTriangle size={15}/>{error}</p>}
    {notice&&<p className="command-room-notice"><CheckCircle2 size={15}/>{notice}</p>}
    {loading?<div className="cr-reassignment-empty">Loading reassignment alerts…</div>:
      !items.length?<div className="cr-reassignment-empty">
        <CheckCircle2 size={20}/> No {showHistory?"recorded":"outstanding"} reassignment escalations in this scope.
      </div>:
      <div className="cr-reassignment-list">{items.map(item=><article key={item.id}>
        <div className="cr-reassignment-info">
          <div className="cr-reassignment-flags">
            <span className={item.cleared_at?"resolved":"open"}>
              {item.cleared_at?"Reassigned":"Requires reassignment"}
            </span>
            <span className="cr-reassignment-severity">{item.severity.toUpperCase()}</span>
            {item.hq_escalated_at&&<span className="cr-hq-flag">HEAD OFFICE FOLLOW-UP</span>}
          </div>
          <strong>{item.reference} · {item.title}</strong>
          <p>{item.branch_name} · {item.site_name} · {item.assigned_name||"Responder unassigned"}</p>
          <p>{item.reason==="declined"?"Responder declined":"Responder did not answer on time"} · Generation {item.generation}</p>
          <small><Clock3 size={13}/> Raised {date(item.created_at)}</small>
          <small>Head Office follow-up deadline: {date(item.hq_due_at)}</small>
          {item.hq_escalated_at&&<small className="cr-hq-event">
            Elevated on {date(item.hq_escalated_at)} · {item.hq_inbox_recipients} authorized HQ inbox {item.hq_inbox_recipients===1?"recipient":"recipients"}
            {item.hq_inbox_recipients===0&&" (no eligible HQ login was available)"}
          </small>}
          {item.acknowledged_at&&<small className="cr-reassignment-reviewed">
            Reviewed by {item.acknowledged_by} on {date(item.acknowledged_at)} · {item.acknowledgment_note}
          </small>}
        </div>
        <div className="cr-reassignment-controls">
          {!item.cleared_at&&!item.acknowledged_at&&
            <button onClick={()=>{setSelected(item.id);setNote("");setError("");}}>
              Acknowledge review
            </button>}
          {item.cleared_at&&<small>Cleared {date(item.cleared_at)}</small>}
          {!item.cleared_at&&<small>Open the related case in the response board below to reassign.</small>}
        </div>
        {selected===item.id&&<form className="cr-reassignment-form" onSubmit={e=>void acknowledge(e)}>
          <label>Supervisor review note
            <textarea required rows={3} minLength={10} maxLength={700}
              value={note} onChange={e=>setNote(e.target.value)}
              placeholder="Explain your review and next action (at least 10 characters)."/>
          </label>
          <div><button type="button" onClick={()=>setSelected(null)} disabled={busy}>Cancel</button>
            <button type="submit" disabled={busy||note.trim().length<10}>{busy?"Recording…":"Confirm review"}</button></div>
        </form>}
      </article>)}</div>}
    <small className="cr-reassignment-footnote">
      Reviewed {date(checkedAt)} · Showing up to 200 escalations. Head Office alerts use internal inboxes only; no external SMS or dispatch. Acknowledging a review never assigns a responder or confirms arrival.
    </small>
  </section>;
}
