"use client";
import {useConfirmAction} from "./ConfirmationProvider";
import HandoverReminderInbox from "./HandoverReminderInbox";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle, BellRing, Check, CheckCheck, Clock3,
  RefreshCw, Settings2, ShieldCheck,
} from "lucide-react";

const ROOT="/api/v1/control-room/";
type Alert={
  id:number;case:number;reference:string;title:string;site_name:string;
  branch:number;branch_name:string;kind:"ack_overdue"|"response_overdue";
  due_at:string;opened_at:string;acknowledged_at:string|null;cleared_at:string|null;
  case_state:string;
};
type Policy={
  severity:"critical"|"high"|"medium"|"low";
  acknowledge_minutes:number;response_minutes:number;custom:boolean;
};
type Notice={
  id:number;case:number;reference:string;body:string;
  created_at:string;read_at:string|null;
};

function csrfToken(){
  if(typeof document==="undefined")return "";
  const x=document.cookie.match(/(?:^|; )csrftoken=([^;]*)/);
  return x?decodeURIComponent(x[1]):"";
}
async function fetchInternal<T>(path:string, options:RequestInit={}):Promise<T>{
  const response=await fetch(ROOT+path,{
    cache:"no-store",credentials:"same-origin",...options,
    headers:{
      ...(options.body?{"Content-Type":"application/json","X-CSRFToken":csrfToken()}:{}),
      ...options.headers,
    },
  });
  let data:Record<string,unknown>={};
  try{data=await response.json() as Record<string,unknown>}catch{}
  if(!response.ok)throw new Error(
    typeof data.detail==="string"?data.detail:
    Object.entries(data).map(([k,v])=>`${k}: ${String(v)}`).join(" · ")||
    `Request failed (${response.status})`
  );
  return data as T;
}
function localTime(v:string|null){
  if(!v)return "—";
  return new Date(v).toLocaleString("en-GH",{timeZone:"Africa/Accra",dateStyle:"medium",timeStyle:"short"});
}
function shortName(text:string){return text.replaceAll("_"," ")}
function sectionIcon(kind:Alert["kind"]){return kind==="ack_overdue"?"Acknowledgment overdue":"Response start overdue"}

/** Internal management alert inbox and optional per-branch SLA settings. */
export default function ControlRoomAlertBoard({orgId,branchId}:{
  orgId:number;branchId:number|null;
}){
  const [items,setItems]=useState<Alert[]>([]);
  const [all,setAll]=useState(false);
  const [error,setError]=useState("");
  const [notice,setNotice]=useState("");
  const [busy,setBusy]=useState<number|null>(null);
  const [loading,setLoading]=useState(true);
  const [lastChecked,setLastChecked]=useState("");
  const [policies,setPolicies]=useState<Policy[]>([]);
  const [policyOpen,setPolicyOpen]=useState(false);
  const [severity,setSeverity]=useState("high");
  const [ackMinutes,setAckMinutes]=useState("10");
  const [responseMinutes,setResponseMinutes]=useState("30");
  const [savingPolicy,setSavingPolicy]=useState(false);

  const refresh=useCallback(async(quiet=false)=>{
    if(!quiet)setLoading(true);
    try{
      const params=new URLSearchParams({organisation:String(orgId),status:all?"all":"active"});
      if(branchId)params.set("branch",String(branchId));
      const result=await fetchInternal<{results:Alert[];as_of:string}>("alerts/?"+params);
      setItems(result.results);setLastChecked(result.as_of);
      if(!quiet)setError("");
    }catch(e){setError(e instanceof Error?e.message:"Could not retrieve SLA alerts.")}
    finally{if(!quiet)setLoading(false)}
  },[orgId,branchId,all]);

  const loadPolicies=useCallback(async()=>{
    if(!branchId){setPolicies([]);return}
    try{
      const result=await fetchInternal<{results:Policy[]}>(
        `sla-policies/?organisation=${orgId}&branch=${branchId}`
      );
      setPolicies(result.results);
    }catch(e){setError(e instanceof Error?e.message:"Could not load branch SLA policy.")}
  },[orgId,branchId]);
  useEffect(()=>{void refresh();void loadPolicies()},[refresh,loadPolicies]);
  useEffect(()=>{
    const timer=setInterval(()=>{
      if(document.visibilityState==="visible")void refresh(true);
    },60000);
    return ()=>clearInterval(timer);
  },[refresh]);
  const selected=useMemo(()=>policies.find(x=>x.severity===severity),[policies,severity]);
  useEffect(()=>{
    if(selected){
      setAckMinutes(String(selected.acknowledge_minutes));
      setResponseMinutes(String(selected.response_minutes));
    }
  },[selected]);
  const active=items.filter(x=>!x.cleared_at).length;
  const awaitingReview=items.filter(x=>!x.acknowledged_at).length;

  async function acknowledge(item:Alert){
    if(busy!==null)return;
    setBusy(item.id);setError("");setNotice("");
    try{
      await fetchInternal(`alerts/${item.id}/acknowledge/`,{
        method:"POST",body:"{}",
      });
      setNotice("Supervisor acknowledgment saved. The underlying response deadline is unchanged.");
      await refresh(true);
    }catch(e){setError(e instanceof Error?e.message:"Could not acknowledge the SLA alert.")}
    finally{setBusy(null)}
  }
  async function savePolicy(e:React.FormEvent){
    e.preventDefault();
    if(!branchId||savingPolicy)return;
    const ack=Number(ackMinutes),response=Number(responseMinutes);
    if(!Number.isInteger(ack)||!Number.isInteger(response)||ack<1||ack>1440||response<ack||response>2880){
      setError("Choose valid targets: acknowledgment 1–1440 minutes; response must be longer and at most 2880 minutes.");
      return;
    }
    setSavingPolicy(true);setError("");setNotice("");
    try{
      await fetchInternal("sla-policies/",{
        method:"POST",body:JSON.stringify({
          organisation:orgId,branch:branchId,severity,
          acknowledge_minutes:ack,response_minutes:response,
        }),
      });
      setNotice("Branch SLA saved. The updated targets apply to new cases only.");
      await loadPolicies();
    }catch(err){setError(err instanceof Error?err.message:"Could not save the SLA policy.")}
    finally{setSavingPolicy(false)}
  }
  return <section className="command-alert-board">
    <header className="command-alert-heading">
      <div><h3><AlertTriangle size={18}/> SLA monitoring and internal alerts</h3>
        <p>Open digital warnings for missed acknowledgment or response-start deadlines.</p></div>
      <div className="command-alert-actions">
        <button className={all?"":"selected"} onClick={()=>setAll(false)}>Active</button>
        <button className={all?"selected":""} onClick={()=>setAll(true)}>History</button>
        <button aria-label="Refresh SLA alerts" disabled={loading} onClick={()=>void refresh()}><RefreshCw size={15}/></button>
      </div>
    </header>
    <div className="command-alert-summary">
      <span><strong>{active}</strong> Active deadline breaches</span>
      <span><strong>{awaitingReview}</strong> Awaiting supervisor review</span>
      <span><Clock3 size={13}/> Last refreshed {localTime(lastChecked)}</span>
    </div>
    {error&&<p className="command-room-error"><AlertTriangle size={15}/>{error}</p>}
    {notice&&<p className="command-room-notice"><Check size={15}/>{notice}</p>}
    {loading?<p className="command-alert-empty">Loading deadline checks…</p>:
    !items.length?<p className="command-alert-empty">No {all?"historical":"active"} SLA alerts are recorded for this scope.</p>:
    <div className="command-alert-cards">
      {items.map(item=><article className="command-alert-card" key={item.id}>
        <div><strong>{sectionIcon(item.kind)}</strong>
          <p>{item.reference} · {item.title} · {item.branch_name} · {item.site_name}</p>
          <small>Deadline {localTime(item.due_at)} · Detected {localTime(item.opened_at)}</small>
        </div>
        <div className="command-alert-card-side">
          <span className={item.cleared_at?"cleared":"breached"}>
            {item.cleared_at?"Deadline condition cleared":"Deadline condition active"}
          </span>
          {!item.acknowledged_at?
            <button type="button" disabled={busy!==null} onClick={()=>void acknowledge(item)}>
              {busy===item.id?"Recording…":"Acknowledge alert"}
            </button>:
            <small>Reviewed {localTime(item.acknowledged_at)}</small>}
        </div>
      </article>)}
    </div>}
    <div className="command-alert-policy">
      <button className="command-alert-policy-toggle" onClick={()=>setPolicyOpen(!policyOpen)}>
        <Settings2 size={16}/> {policyOpen?"Hide":"View"} branch SLA settings
      </button>
      {policyOpen&&<div className="command-alert-policy-content">
        {branchId?
          <form onSubmit={e=>void savePolicy(e)}>
            <p>Set deadlines for future cases in the selected branch. Existing cases retain their original targets.</p>
            <div className="command-alert-policy-grid">
              <label>Incident priority<select value={severity} onChange={e=>setSeverity(e.target.value)}>
                <option value="critical">Critical</option><option value="high">High</option>
                <option value="medium">Medium</option><option value="low">Low</option>
              </select></label>
              <label>Acknowledge within (minutes)<input type="number" min={1} max={1440}
                value={ackMinutes} onChange={e=>setAckMinutes(e.target.value)}/></label>
              <label>Start response within (minutes)<input type="number" min={1} max={2880}
                value={responseMinutes} onChange={e=>setResponseMinutes(e.target.value)}/></label>
            </div>
            <div className="command-alert-policy-bottom">
              <span>{selected?.custom?"Customized branch policy":"Default severity target"}</span>
              <button type="submit" disabled={savingPolicy}>{savingPolicy?"Saving…":"Save SLA policy"}</button>
            </div>
          </form>:
          <p>Select a specific branch above to review or change its SLA policy.</p>}
      </div>}
    </div>
    <p className="command-alert-disclaimer">Checks run about every five minutes. Alerts and notifications are internal to iCommand360 and are not evidence of external dispatch, arrival, or physical presence.</p>
  </section>;
}

/** Own in-app notices. No privileged manager role is required for a scoped assignment. */
export function ControlRoomInbox(){
  const [items,setItems]=useState<Notice[]>([]);
  const [error,setError]=useState("");
  const [loading,setLoading]=useState(true);
  const [busy,setBusy]=useState<number|null>(null);
  const [unread,setUnread]=useState(0);
  const refresh=useCallback(async(quiet=false)=>{
    if(!quiet)setLoading(true);
    try{
      const result=await fetchInternal<{results:Notice[];unread:number}>("my-messages/");
      setItems(result.results);setUnread(result.unread);
      if(!quiet)setError("");
    }catch(e){setError(e instanceof Error?e.message:"Could not load your response notices.")}
    finally{if(!quiet)setLoading(false)}
  },[]);
  useEffect(()=>{void refresh()},[refresh]);
  useEffect(()=>{
    const t=setInterval(()=>{
      if(document.visibilityState==="visible")void refresh(true);
    },60000);
    return ()=>clearInterval(t);
  },[refresh]);
  async function mark(item:Notice){
    if(item.read_at||busy!==null)return;
    setBusy(item.id);setError("");
    try{
      await fetchInternal(`my-messages/${item.id}/read/`,{method:"POST",body:"{}"});
      await refresh(true);
    }catch(e){setError(e instanceof Error?e.message:"Unable to mark notification as read.")}
    finally{setBusy(null)}
  }
  return <><section className="command-inbox">
    <div className="command-inbox-heading">
      <div><h3><BellRing size={19}/> My response notifications</h3>
        <p>Assigned responder messages and time-sensitive control-room alerts.</p></div>
      <div><span className="command-inbox-unread">{unread} unread</span>
        <button title="Refresh notifications" disabled={loading} onClick={()=>void refresh()}><RefreshCw size={16}/></button></div>
    </div>
    {error&&<p className="command-room-error">{error}</p>}
    {loading?<div className="command-inbox-empty">Loading your notifications…</div>:
      !items.length?<div className="command-inbox-empty"><ShieldCheck size={23}/>No internal notifications for your current role and branch.</div>:
      <div className="command-inbox-list">
        {items.map(item=><article key={item.id} className={item.read_at?"read":"unread"}>
          <div><strong>{item.reference}</strong>
            <p>{item.body}</p>
            <small>{localTime(item.created_at)}</small></div>
          {!item.read_at?<button disabled={busy!==null} onClick={()=>void mark(item)}>
            <CheckCheck size={15}/> Mark read
          </button>:<span>Read</span>}
        </article>)}
      </div>}
    <p className="command-alert-disclaimer">Notifications are visible only while signed into iCommand360. Reading one does not acknowledge or complete the related security response.</p>
  </section><HandoverReminderInbox/></>;
}


/** Scoped responder task acceptance; intentionally no dispatch confirmation. */
export function ResponderAssignments(){
  type Task={
    id:number; reference:string;title:string;severity:string;
    site_name:string;branch_name:string;
    assignment_generation:number;
    assignment_status:"pending"|"accepted"|"declined"|"overdue";
    assigned_at:string|null;accept_by:string|null;responded_at:string|null;
  };
  const confirmAction=useConfirmAction();
  const [tasks,setTasks]=useState<Task[]>([]);
  const [loading,setLoading]=useState(true);
  const [busy,setBusy]=useState<number|null>(null);
  const [error,setError]=useState("");
  const [notice,setNotice]=useState("");
  const [decision,setDecision]=useState<{id:number;action:"accept"|"decline"}|null>(null);
  const [note,setNote]=useState("");
  const refresh=useCallback(async(quiet=false)=>{
    if(!quiet)setLoading(true);
    try{
      const response=await fetchInternal<{results:Task[]}>("my-assignments/");
      setTasks(response.results);
      if(!quiet)setError("");
    }catch(e){setError(e instanceof Error?e.message:"Unable to retrieve assigned response tasks.")}
    finally{if(!quiet)setLoading(false)}
  },[]);
  useEffect(()=>{void refresh()},[refresh]);
  useEffect(()=>{
    const timer=setInterval(()=>{
      if(document.visibilityState==="visible")void refresh(true);
    },60000);
    return ()=>clearInterval(timer);
  },[refresh]);
  async function decide(event:React.FormEvent,task:Task){
    event.preventDefault();
    if(!decision||busy!==null||note.trim().length<10)return;
    if(decision.action==="decline"&&!(await confirmAction({
      title:"Decline responder assignment",
      description:`Decline the response assignment for ${task.reference}? Control-room managers will receive an internal escalation to select another responder. No external notification or emergency dispatch is triggered.`,
      confirmLabel:"Decline assignment",tone:"caution",
    })))return;
    setBusy(task.id);setError("");setNotice("");
    try{
      await fetchInternal(`my-assignments/${task.id}/decision/`,{
        method:"POST",body:JSON.stringify({
          action:decision.action,
          generation:task.assignment_generation,
          note:note.trim(),
        }),
      });
      setNotice(decision.action==="accept"?
        "Assignment accepted and timestamped. Await control-room coordination; no physical dispatch is confirmed.":
        "Decline recorded. An internal escalation has been sent to the control-room managers.");
      setDecision(null);setNote("");
      await refresh(true);
    }catch(e){setError(e instanceof Error?e.message:"Unable to record your decision.")}
    finally{setBusy(null)}
  }
  return <section className="command-assignment-panel">
    <header className="command-inbox-heading">
      <div><h3><ShieldCheck size={19}/> My responder assignments</h3>
        <p>Confirm or decline only tasks assigned to your account and operating branch.</p></div>
      <button title="Refresh responder assignments" disabled={loading}
        className="command-assignment-refresh" onClick={()=>void refresh()}><RefreshCw size={16}/></button>
    </header>
    {error&&<p className="command-room-error">{error}</p>}
    {notice&&<p className="command-room-notice">{notice}</p>}
    {loading?<p className="command-inbox-empty">Checking assigned responses…</p>:
      !tasks.length?<div className="command-inbox-empty">
        No active responder assignments for your authorized account.
      </div>:
      <div className="command-assignment-list">
        {tasks.map(task=><article key={task.id} className="command-assignment-card">
          <div className="command-assignment-card-head">
            <div><small>{task.reference} · {task.severity.toUpperCase()}</small>
              <strong>{task.title}</strong>
              <p>{task.site_name} · {task.branch_name}</p></div>
            <span className={task.assignment_status}>{task.assignment_status}</span>
          </div>
          <p className="command-assignment-deadline">Acceptance due {localTime(task.accept_by)}</p>
          {task.assignment_status==="pending" && (!task.accept_by || Date.now()<=Date.parse(task.accept_by))?
            <div className="command-assignment-actions">
              <button type="button" className="accept" disabled={busy!==null}
                onClick={()=>{setDecision({id:task.id,action:"accept"});setNote("")}}>Accept assignment</button>
              <button type="button" className="decline" disabled={busy!==null}
                onClick={()=>{setDecision({id:task.id,action:"decline"});setNote("")}}>Decline assignment</button>
            </div>:
            <p className="command-assignment-notice">
              {task.assignment_status==="accepted"?"Accepted "+localTime(task.responded_at):
               task.assignment_status==="declined"?"Declined; manager reassignment required":
               task.assignment_status==="overdue"?"Acceptance window expired; manager reassignment required":
               "Acceptance window ended; refresh to see escalation status"}
            </p>}
          {decision?.id===task.id&&<form className="command-assignment-response"
            onSubmit={event=>void decide(event,task)}>
            <label>{decision.action==="accept"?"Confirm your availability and response readiness":"Reason for declining the assignment"}
              <textarea rows={3} minLength={10} maxLength={1000} required
                value={note} onChange={e=>setNote(e.target.value)}
                placeholder="Record your decision in at least 10 characters"/>
            </label>
            <div>
              <button type="button" onClick={()=>setDecision(null)} disabled={busy!==null}>Cancel</button>
              <button type="submit" className="primary" disabled={busy!==null||note.trim().length<10}>
                {busy===task.id?"Recording…":"Confirm "+decision.action}
              </button>
            </div>
          </form>}
        </article>)}
      </div>}
    <p className="command-alert-disclaimer">Digital acceptance does not establish arrival at a security post, an emergency-service dispatch, or that an external message was delivered.</p>
  </section>;
}
