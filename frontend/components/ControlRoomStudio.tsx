"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import ControlRoomAlertBoard from "./ControlRoomAlerts";
import CommandOperations from "./CommandOperations";
import ContractResponseTargets from "./ContractResponseTargets";
import ControlRoomTraining from "./ControlRoomTraining";
import ControlRoomEscalations from "./ControlRoomEscalations";
import HandoverEscalationQueue from "./HandoverEscalations";
import ControlRoomBackupRosters from "./ControlRoomBackupRosters";
import ControlRoomEvidence from "./ControlRoomEvidence";
import RetentionReviewQueue from "./RetentionReviewQueue";
import ActionConfirmDialog from "./ActionConfirmDialog";
import {
  AlertCircle, ArrowRight, CheckCircle2, ClipboardCheck, Clock3,
  FileWarning, Headset, MapPin, RefreshCw, Radio, ShieldCheck, UserRoundCheck,
} from "lucide-react";

type Action = "acknowledge"|"assign"|"reassign"|"start_response"|"contain"|"close"|"note";
type Stage = "queued"|"acknowledged"|"assigned"|"responding"|"contained"|"closed";
type PendingConfirmation =
  | {kind:"intake";incident:number;reference:string;title:string;branch:string;note:string}
  | {kind:"case_action";caseId:number;reference:string;title:string;
     action:"start_response"|"close";note:string};
type CaseActionPayload={caseId:number;action:Action;note:string;assignedTo?:number};
type IncidentCandidate = {
  id:number; reference:string; title:string; severity:string;
  site_name:string; branch:number; branch_name:string;
};
type Responder = {
  id:number; name:string; role:string;
  backup?:boolean;backup_priority?:number|null;backup_scope?:"site"|"branch"|null;
  roster_status?:string;active_response_assignments?:number;capacity_available?:boolean;
};
type CaseEvent = {
  id:number; action:string; actor:string; note:string;
  recorded_at:string; assigned_to:number|null; assigned_name:string|null;
};
type CommandCase = {
  id:number; incident_id:number; reference:string; title:string;
  severity:string; incident_status:string; organisation:number;
  branch:number; branch_name:string; site_name:string;
  state:Stage; assigned_to:number|null; assigned_name:string|null;
  assignment_status:"unassigned"|"pending"|"accepted"|"declined"|"overdue";
  assignment_generation:number; assignment_due_at:string|null;
  assignment_responded_at:string|null;
  opened_at:string; acknowledged_at:string|null; responding_at:string|null;
  contained_at:string|null; closed_at:string|null; events:CaseEvent[];
};

const root="/api/v1/control-room/";
const nextAction:Partial<Record<Stage,{action:Action;label:string}>>={
  queued:{action:"acknowledge",label:"Acknowledge"},
  acknowledged:{action:"assign",label:"Assign responder"},
  assigned:{action:"start_response",label:"Start response"},
  responding:{action:"contain",label:"Mark contained"},
  contained:{action:"close",label:"Close response"},
};
const stageNames:Record<Stage,string>={
  queued:"Awaiting response", acknowledged:"Acknowledged",
  assigned:"Officer assigned", responding:"Response underway",
  contained:"Situation contained", closed:"Control-room closed",
};
function cookie(){
  if(typeof document==="undefined")return "";
  const match=document.cookie.match(/(?:^|; )csrftoken=([^;]*)/);
  return match?decodeURIComponent(match[1]):"";
}
async function read<T>(url:string, init:RequestInit={}):Promise<T>{
  const r=await fetch(url,{
    cache:"no-store",credentials:"same-origin",...init,
    headers:{"Content-Type":"application/json",
      ...(init.body?{"X-CSRFToken":cookie()}:{}),
      ...init.headers},
  });
  let data:Record<string,unknown>={};
  try{data=await r.json() as Record<string,unknown>}catch{}
  if(!r.ok)throw new Error(
    typeof data.detail==="string"?data.detail:
    Object.entries(data).map(([k,v])=>`${k}: ${String(v)}`).join(" · ")||
      `Request failed (${r.status})`
  );
  return data as T;
}
function actionFor(item:CommandCase):{action:Action;label:string}|null{
  if(item.state==="assigned"){
    if(item.assignment_status==="accepted")return {action:"start_response",label:"Start response"};
    if(["unassigned","declined","overdue"].includes(item.assignment_status))
      return {action:"reassign",label:"Reassign responder"};
    return null;
  }
  return nextAction[item.state]||null;
}
function date(value:string|null){
  if(!value)return "—";
  return new Date(value).toLocaleString("en-GH",{timeZone:"Africa/Accra",dateStyle:"medium",timeStyle:"short"});
}

export default function ControlRoomStudio({orgId,branchId}:{
  orgId:number;branchId:number|null;
}){
  const [cases,setCases]=useState<CommandCase[]>([]);
  const [candidates,setCandidates]=useState<IncidentCandidate[]>([]);
  const [responders,setResponders]=useState<Responder[]>([]);
  const [showAll,setShowAll]=useState(false);
  const [incidentId,setIncidentId]=useState("");
  const [intakeNote,setIntakeNote]=useState("");
  const [actionTarget,setActionTarget]=useState<{id:number;action:Action}|null>(null);
  const [actionNote,setActionNote]=useState("");
  const [responderId,setResponderId]=useState("");
  const [busy,setBusy]=useState(false);
  const [loading,setLoading]=useState(true);
  const [error,setError]=useState("");
  const [notice,setNotice]=useState("");
  const [refreshed,setRefreshed]=useState("");
  const [escalationRefresh,setEscalationRefresh]=useState(0);
  const [evidenceCase,setEvidenceCase]=useState<number|null>(null);
  const [pendingConfirmation,setPendingConfirmation]=useState<PendingConfirmation|null>(null);

  const refresh=useCallback(async()=>{
    setLoading(true);setError("");
    const params=new URLSearchParams({organisation:String(orgId),status:showAll?"all":"active"});
    const candidatesParams=new URLSearchParams({organisation:String(orgId)});
    if(branchId){params.set("branch",String(branchId));candidatesParams.set("branch",String(branchId))}
    try{
      const [caseResult,candidateResult]=await Promise.all([
        read<{results:CommandCase[];as_of:string}>(root+"cases/?"+params),
        read<{results:IncidentCandidate[]}>(root+"candidates/?"+candidatesParams),
      ]);
      setCases(caseResult.results);setCandidates(candidateResult.results);
      setRefreshed(caseResult.as_of);
    }catch(e){setError(e instanceof Error?e.message:"Control-room records unavailable.")}
    finally{setLoading(false)}
  },[orgId,branchId,showAll]);
  useEffect(()=>{void refresh()},[refresh]);
  // A confirmation prepared for one branch must not carry into another branch.
  useEffect(()=>{
    setPendingConfirmation(null);
    setActionTarget(null);
  },[orgId,branchId]);

  const counts=useMemo(()=>({
    queued:cases.filter(x=>x.state==="queued").length,
    active:cases.filter(x=>x.state!=="closed").length,
    responding:cases.filter(x=>x.state==="responding").length,
  }),[cases]);

  function openCase(e:React.FormEvent){
    e.preventDefault();
    if(busy||!incidentId||intakeNote.trim().length<10)return;
    const candidate=candidates.find(x=>x.id===Number(incidentId));
    if(!candidate)return;
    setError("");setNotice("");
    setPendingConfirmation({
      kind:"intake",incident:candidate.id,reference:candidate.reference,
      title:candidate.title,branch:candidate.branch_name,
      note:intakeNote.trim(),
    });
  }

  async function submitIntake(request:Extract<PendingConfirmation,{kind:"intake"}>){
    if(busy)return;
    setBusy(true);setError("");setNotice("");
    try{
      await read(root+"cases/",{
        method:"POST",body:JSON.stringify({
          incident:request.incident,note:request.note,
        }),
      });
      setPendingConfirmation(null);
      setIntakeNote("");setIncidentId("");
      setNotice("Incident accepted into the digital control-room queue.");
      await refresh();
      setEscalationRefresh(x=>x+1);
    }catch(e){setError(e instanceof Error?e.message:"Unable to open case.")}
    finally{setBusy(false)}
  }

  async function prepare(caseItem:CommandCase, action:Action){
    setActionTarget({id:caseItem.id,action});
    setActionNote("");setResponderId("");setResponders([]);setError("");
    if(action==="assign"||action==="reassign"){
      try{
        const result=await read<{results:Responder[]}>(root+
          `backup-suggestions/?case=${caseItem.id}`);
        setResponders(result.results);
      }catch(e){setError(e instanceof Error?e.message:"Cannot load eligible backup responders.");}
    }
  }

  function act(e:React.FormEvent){
    e.preventDefault();
    if(!actionTarget||busy||actionNote.trim().length<10)return;
    if((actionTarget.action==="assign"||actionTarget.action==="reassign")&&!responderId)return;
    const payload:CaseActionPayload={
      caseId:actionTarget.id,action:actionTarget.action,
      note:actionNote.trim(),
      ...(["assign","reassign"].includes(actionTarget.action)?
        {assignedTo:Number(responderId)}:{}),
    };
    if(payload.action==="start_response"||payload.action==="close"){
      const selected=cases.find(item=>item.id===payload.caseId);
      if(!selected)return;
      setError("");setNotice("");
      setPendingConfirmation({
        kind:"case_action",caseId:payload.caseId,
        action:payload.action,reference:selected.reference,
        title:selected.title,note:payload.note,
      });
      return;
    }
    void saveAction(payload);
  }

  async function saveAction(payload:CaseActionPayload){
    if(busy)return;
    setBusy(true);setError("");setNotice("");
    try{
      await read(root+`cases/${payload.caseId}/action/`,{
        method:"POST",
        body:JSON.stringify({
          action:payload.action,note:payload.note,
          ...(payload.assignedTo?{assigned_to:payload.assignedTo}:{}),
        }),
      });
      setPendingConfirmation(null);
      setNotice("Response action recorded with timestamp and audit history.");
      setActionTarget(null);setActionNote("");setResponderId("");
      await refresh();
      setEscalationRefresh(x=>x+1);
    }catch(err){setError(err instanceof Error?err.message:"Response action could not be saved.")}
    finally{setBusy(false)}
  }

  return <section className="command-room">
    <div className="command-room-hero">
      <span className="command-room-icon"><Headset size={25}/></span>
      <div><strong>Security control room</strong><p>Coordinate incident response across your authorized branches and sites.</p></div>
      <span className="command-room-classification">INTERNAL OPERATIONS</span>
    </div>
    <p className="command-room-warning"><Radio size={16}/>
      Recording an assignment or response does not send an SMS, place a call, or dispatch emergency services.
      Control-room closure does not automatically resolve the original incident.
    </p>
    <div className="command-room-stats">
      <div><span>Open coordination cases</span><strong>{counts.active}</strong></div>
      <div><span>Awaiting acknowledgement</span><strong>{counts.queued}</strong></div>
      <div><span>Response underway</span><strong>{counts.responding}</strong></div>
    </div>
    <RetentionReviewQueue key={`${orgId}-${branchId??"all"}`} orgId={orgId} branchId={branchId}/>
    <ControlRoomAlertBoard orgId={orgId} branchId={branchId}/>
    <ContractResponseTargets key={"contract-targets:"+orgId+":"+String(branchId)} orgId={orgId} branchId={branchId}/>
    <ControlRoomTraining key={"training:"+orgId+":"+String(branchId)} orgId={orgId} branchId={branchId}/>
    <CommandOperations key={"command-ops:"+orgId+":"+String(branchId)} orgId={orgId} branchId={branchId}/>
    <HandoverEscalationQueue key={orgId+"-"+(branchId??"all")} orgId={orgId} branchId={branchId} onReviewed={()=>{setEscalationRefresh(x=>x+1);void refresh();}}/>
    <ControlRoomEscalations orgId={orgId} branchId={branchId} refreshKey={escalationRefresh}/>
    <ControlRoomBackupRosters orgId={orgId} branchId={branchId} onRosterChange={()=>setEscalationRefresh(x=>x+1)}/>
    <div className="command-room-grid">
      <form className="command-room-intake" onSubmit={e=>void openCase(e)}>
        <h3><FileWarning size={17}/> Open response case</h3>
        <p>Choose a previously logged, unresolved incident. One command case per incident.</p>
        <label>Recorded security incident
          <select required value={incidentId} onChange={e=>setIncidentId(e.target.value)}>
            <option value="">Select an incident</option>
            {candidates.map(item=><option value={item.id} key={item.id}>
              {item.reference} · {item.title} · {item.site_name}
            </option>)}
          </select>
        </label>
        <label>Intake instructions and context
          <textarea rows={3} required minLength={10} maxLength={1000}
            placeholder="Record why this incident requires control-room coordination."
            value={intakeNote} onChange={e=>setIntakeNote(e.target.value)}/>
        </label>
        <button type="submit" className="command-room-primary"
          disabled={busy||!incidentId||intakeNote.trim().length<10}>
          Open response case <ArrowRight size={16}/>
        </button>
        {!candidates.length&&<small>No eligible incidents in this selected branch. Log an incident or escalate a patrol exception first.</small>}
      </form>
      <div className="command-room-list">
        <header className="command-room-list-head">
          <div><h3>Response board</h3><p>Time-stamped actions and accountable handovers</p></div>
          <div>
            <select value={showAll?"all":"active"} aria-label="Case visibility" onChange={e=>setShowAll(e.target.value==="all")}>
              <option value="active">Active</option><option value="all">All cases</option>
            </select>
            <button aria-label="Refresh control-room cases" onClick={()=>void refresh()} disabled={loading||busy}><RefreshCw size={17}/></button>
          </div>
        </header>
        {error&&<div className="command-room-error"><AlertCircle size={16}/>{error}</div>}
        {notice&&<div className="command-room-notice"><CheckCircle2 size={16}/>{notice}</div>}
        {loading?<div className="command-room-empty"><RefreshCw size={18}/> Refreshing control-room cases…</div>:
          !cases.length?<div className="command-room-empty"><ClipboardCheck size={22}/> No cases match this view.</div>:
          cases.map(item=><article className="command-room-case" key={item.id}>
            <div className="command-room-case-head">
              <div><span className="command-room-ref">{item.reference} · {item.severity.toUpperCase()}</span>
                <h4>{item.title}</h4>
                <p><MapPin size={13}/>{item.site_name} · {item.branch_name}</p>
              </div>
              <span className={`command-room-status ${item.state}`}>{stageNames[item.state]}</span>
            </div>
            <div className="command-room-detail">
              <span><Clock3 size={14}/> Opened {date(item.opened_at)}</span>
              <span><UserRoundCheck size={14}/> {item.assigned_name||"No responder assigned"}</span>
            </div>
            {item.state==="assigned"&&<div className="command-room-assignment-status">
              <strong>Responder: {item.assignment_status.replaceAll("_"," ")}</strong>
              <small>Acceptance deadline {date(item.assignment_due_at)}</small>
              <small>Response {date(item.assignment_responded_at)}</small>
              {item.assignment_status==="pending"&&<em>Awaiting the assigned responder's explicit decision. This is not a confirmed dispatch.</em>}
              {(["unassigned","declined","overdue"].includes(item.assignment_status))&&<em>Manager action required: issue a new responder acceptance request.</em>}
            </div>}
            {item.state!=="closed"&&<div className="command-room-actions">
              {actionFor(item)&&<button onClick={()=>void prepare(item,actionFor(item)!.action)}
                disabled={busy} className="command-room-primary">
                {actionFor(item)!.label} <ArrowRight size={15}/></button>}
              <button className="command-room-secondary" disabled={busy} onClick={()=>void prepare(item,"note")}>
                Add coordination note
              </button>
            </div>}
            {actionTarget?.id===item.id&&<form className="command-room-action-form" onSubmit={e=>void act(e)}>
              <strong>{actionTarget.action==="note"?"Record coordination note":actionFor(item)?.label}</strong>
              {(actionTarget.action==="assign"||actionTarget.action==="reassign")&&<label>Choose responder
                <select value={responderId} required onChange={e=>setResponderId(e.target.value)}>
                  <option value="">Select control-room operator or supervisor</option>
                  {responders.map(x=><option key={x.id} value={x.id} disabled={x.capacity_available===false}>
                    {x.backup?`★ ${x.backup_scope==="site"?"Site":"Branch"} backup #${x.backup_priority} · `:""}{x.name} · {x.role.replaceAll("_"," ")} · {(x.roster_status??"not measured").replaceAll("_"," ")}{x.capacity_available===false?" · busy":""}
                  </option>)}
                </select>
              </label>}
              {(actionTarget.action==="assign"||actionTarget.action==="reassign")&&
                <small className="cr-backup-disclaimer">Backup rankings reflect roster preference and current access eligibility, not on-duty availability, confirmation of receipt, or physical dispatch.</small>}
              <label>Reason, instruction, or findings
                <textarea required rows={3} minLength={10} maxLength={1000}
                  placeholder="Describe the action in at least 10 characters"
                  value={actionNote} onChange={e=>setActionNote(e.target.value)}/>
              </label>
              <div><button type="button" className="command-room-secondary" onClick={()=>setActionTarget(null)} disabled={busy}>Cancel</button>
                <button type="submit" className="command-room-primary"
                  disabled={busy||actionNote.trim().length<10||(["assign","reassign"].includes(actionTarget.action)&&!responderId)}>
                  {busy?"Saving…":"Confirm action"}
                </button></div>
            </form>}
            <button type="button" className="cr-evidence-case-toggle"
              aria-expanded={evidenceCase===item.id}
              onClick={()=>setEvidenceCase(evidenceCase===item.id?null:item.id)}>
              <FileWarning size={16}/> {evidenceCase===item.id?"Hide incident evidence":"View incident evidence & CCTV"}
            </button>
            {evidenceCase===item.id&&<ControlRoomEvidence caseId={item.id} orgId={orgId}/>}
            <details className="command-room-timeline">
              <summary>Timeline · {item.events.length} event{item.events.length===1?"":"s"}</summary>
              <ol>{item.events.map(event=><li key={event.id}>
                <div><strong>{event.action.replaceAll("_"," ")}</strong><small>{date(event.recorded_at)} · {event.actor}</small></div>
                <p>{event.note}</p>
                {event.assigned_name&&<small>Assigned to {event.assigned_name}</small>}
              </li>)}</ol>
            </details>
            {item.state==="closed"&&<div className="command-room-closed"><ShieldCheck size={16}/> Coordination closed; original incident status remains separate: {item.incident_status}</div>}
          </article>)}
        <p className="command-room-footer">Up to 150 cases in this view · Refreshed {date(refreshed)} · Internal actions only</p>
      </div>
    </div>
    {pendingConfirmation&&<ActionConfirmDialog
      title={pendingConfirmation.kind==="intake"?"Open incident response case":
        pendingConfirmation.action==="start_response"?"Confirm response start":"Close control-room case"}
      description={pendingConfirmation.kind==="intake"?
        "Create an internal coordination case for this already-recorded incident. No external dispatch, call, SMS or emergency response will occur.":
        pendingConfirmation.action==="start_response"?
        "Record that the internal responder's work has begun. This does not confirm physical arrival or dispatch emergency services.":
        "Close the digital coordination workflow. The original security incident remains open until it is separately resolved."}
      confirmLabel={pendingConfirmation.kind==="intake"?"Open coordination case":
        pendingConfirmation.action==="start_response"?"Record response start":"Close coordination case"}
      tone={pendingConfirmation.kind==="intake"?"standard":
        pendingConfirmation.action==="close"?"danger":"caution"}
      busy={busy}
      error={error}
      details={<>
        <div><span>Incident</span><strong>{pendingConfirmation.reference}</strong></div>
        <div><span>Summary</span><strong>{pendingConfirmation.title}</strong></div>
        {pendingConfirmation.kind==="intake"&&
          <div><span>Branch</span><strong>{pendingConfirmation.branch}</strong></div>}
        <div><span>Audit note</span><p>{pendingConfirmation.note}</p></div>
      </>}
      onCancel={()=>{setPendingConfirmation(null);setError("");}}
      onConfirm={()=>{
        if(pendingConfirmation.kind==="intake")void submitIntake(pendingConfirmation);
        else void saveAction({
          caseId:pendingConfirmation.caseId,action:pendingConfirmation.action,
          note:pendingConfirmation.note,
        });
      }}
    />}
  </section>;
}
