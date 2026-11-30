"use client";

import {useCallback,useEffect,useRef,useState} from "react";
import {AlertTriangle,ArrowRight,CheckCircle2,ClipboardList,Clock3,FileCheck2,PackageCheck,Plus,RefreshCw,ShieldCheck,Trash2,Users} from "lucide-react";
import {useConfirmAction} from "./ConfirmationProvider";
import HandoverPolicyEditor from "./HandoverPolicyEditor";
import HandoverReminderInbox from "./HandoverReminderInbox";
import {HandoverEscalationPanel} from "./HandoverEscalations";
import HandoverDraftRecovery,{type Draft} from "./HandoverDraftRecovery";
import EquipmentRegister,{EquipmentReconciliationPanel} from "./EquipmentCustody";

type Equipment={name:string;quantity:number;condition:"good"|"worn"|"faulty"|"missing";note:string};
type Duty={id:number;site_name:string;ends_at:string;incoming:{id:number;officer:string;starts_at:string}[]};
type IncidentSnapshot={id?:number;reference?:string;title?:string;severity?:string;status?:string;truncated?:boolean;notice?:string};
type Handover={
  id:number;organisation:number;branch:number;branch_name:string;site_name:string;
  outgoing_officer:string;incoming_officer:string;outgoing_ends_at:string;incoming_starts_at:string;
  outgoing_summary:string;incident_notes:string;incident_snapshot:IncidentSnapshot[];equipment_manifest:Equipment[];
  status:"pending_receiver"|"pending_supervisor"|"approved"|"rejected";
  receiver_note:string;supervisor_note:string;received_at:string|null;reviewed_at:string|null;
  created_at:string;can_receive:boolean;can_review:boolean;
  followup_due_at:string|null;followup_overdue:boolean;followup_notice:string;
  prior_rejected_handover_id:number|null;
};
type Filter="all"|Handover["status"]|"overdue_receiver"|"overdue_supervisor"|"overdue_all";
type ListResponse={results:Handover[];total:number;summary:Record<Filter,number>;has_more:boolean;next_offset:number|null;can_export:boolean};
type Decision="acknowledge"|"reject_receiver"|"approve"|"reject_supervisor";
type HandoverAuditEvent={event_id:number;occurred_at:string;label:string;actor:string;event_type:string};
const filters:Filter[]=["all","pending_receiver","pending_supervisor","overdue_all","overdue_receiver","overdue_supervisor","approved","rejected"];
const labels:Record<Filter,string>={
  all:"All handovers",pending_receiver:"Awaiting incoming",pending_supervisor:"Supervisor review",
  overdue_all:"Follow-up overdue",overdue_receiver:"Incoming overdue",overdue_supervisor:"Supervisor overdue",
  approved:"Approved",rejected:"Rejected",
};
const progress:Record<Handover["status"],number>={pending_receiver:1,pending_supervisor:2,approved:3,rejected:0};
const blankEquipment=():Equipment=>({name:"",quantity:1,condition:"good",note:""});
const timestamp=(value:string|null)=>value?new Date(value).toLocaleString("en-GH",{timeZone:"Africa/Accra",dateStyle:"medium",timeStyle:"short"}):"—";
const csrf=()=>typeof document==="undefined"?"":decodeURIComponent(
  (document.cookie.match(/(?:^|; )csrftoken=([^;]*)/)||[])[1]||""
);
async function fetchJson<T>(url:string,options:RequestInit={}):Promise<T>{
  const response=await fetch(url,{cache:"no-store",credentials:"same-origin",...options,headers:{
    ...(options.body?{"Content-Type":"application/json","X-CSRFToken":csrf()}:{}),...options.headers,
  }});
  let data:Record<string,unknown>={};
  try{data=await response.json() as Record<string,unknown>}catch{}
  if(!response.ok)throw new Error(typeof data.detail==="string"?data.detail:
    Object.entries(data).map(([k,v])=>k+": "+String(v)).join(" • ")||"Request failed ("+response.status+").");
  return data as T;
}
export default function ShiftHandovers(props:{organisation:number|null;branch:number|null}){
  return <ScopedShiftHandovers key={String(props.organisation)+":"+String(props.branch)} {...props}/>;
}
function ScopedShiftHandovers({organisation,branch}:{organisation:number|null;branch:number|null}){
  const confirm=useConfirmAction();
  const [rows,setRows]=useState<Handover[]>([]),[duties,setDuties]=useState<Duty[]>([]);
  const [filter,setFilter]=useState<Filter>("all"),[offset,setOffset]=useState(0);
  const [counts,setCounts]=useState<Record<Filter,number>>({
    all:0,pending_receiver:0,pending_supervisor:0,
    overdue_all:0,overdue_receiver:0,overdue_supervisor:0,
    approved:0,rejected:0,
  });
  const [total,setTotal]=useState(0),[hasMore,setHasMore]=useState(false),[canExport,setCanExport]=useState(false);
  const [loading,setLoading]=useState(true),[busy,setBusy]=useState(false);
  const [error,setError]=useState(""),[notice,setNotice]=useState("");
  const [outgoing,setOutgoing]=useState<number|null>(null),[incoming,setIncoming]=useState<number|null>(null);
  const [summary,setSummary]=useState(""),[incidentNotes,setIncidentNotes]=useState("");
  const [equipment,setEquipment]=useState<Equipment[]>([]);
  const [account,setAccount]=useState<string|null>(null);
  const [submissionId,setSubmissionId]=useState<string|null>(null);
  const [online,setOnline]=useState(true);
  const submitLock=useRef(false);
  const accountRef=useRef<string|null>(null);
  const persist=useRef<((draft:Draft)=>Promise<void>)|null>(null);
  const clearSaved=useRef<(()=>void)|null>(null);
  useEffect(()=>{const sync=()=>setOnline(navigator.onLine);sync();window.addEventListener("online",sync);window.addEventListener("offline",sync);return()=>{window.removeEventListener("online",sync);window.removeEventListener("offline",sync);};},[]);
  const [decision,setDecision]=useState<{id:number;action:Decision}|null>(null),[note,setNote]=useState("");
  const generation=useRef(0);
  const auditGeneration=useRef(0);
  const [auditOpen,setAuditOpen]=useState<number|null>(null);
  const [auditRecords,setAuditRecords]=useState<HandoverAuditEvent[]>([]);
  const [auditBusy,setAuditBusy]=useState(false),[auditError,setAuditError]=useState("");
  const reload=useCallback(async()=>{
    const token=++generation.current;
    setLoading(true);setError("");
    try{
      const params=new URLSearchParams({status:filter,limit:"20",offset:String(offset)});
      if(organisation)params.set("organisation",String(organisation));
      if(branch)params.set("branch",String(branch));
      const scope=new URLSearchParams();if(organisation)scope.set("organisation",String(organisation));if(branch)scope.set("branch",String(branch));
      const [response,candidates]=await Promise.all([
        fetchJson<ListResponse>("/api/v1/shift-handovers/?"+params),
        fetchJson<{results:Duty[];draft_account:string}>("/api/v1/shift-handovers/candidates/?"+scope),
      ]);
      if(token!==generation.current)return;
      if(offset>0&&offset>=response.total){setOffset(v=>Math.max(0,v-20));return;}
      if(accountRef.current!==null&&accountRef.current!==candidates.draft_account){setOutgoing(null);setIncoming(null);setSummary("");setIncidentNotes("");setEquipment([]);setSubmissionId(null);}
      accountRef.current=candidates.draft_account;setAccount(candidates.draft_account);
      setRows(response.results);setTotal(response.total);setCounts(response.summary);
      setHasMore(response.has_more);setCanExport(response.can_export);setDuties(candidates.results);
    }catch(e){if(token===generation.current){setError(e instanceof Error?e.message:"Unable to load handovers.");setRows([]);setDuties([]);setCanExport(false);setTotal(0);setHasMore(false);setCounts({all:0,pending_receiver:0,pending_supervisor:0,overdue_all:0,overdue_receiver:0,overdue_supervisor:0,approved:0,rejected:0});}
    }finally{if(token===generation.current)setLoading(false);}
  },[organisation,branch,filter,offset]);
  useEffect(()=>{void reload();return()=>{generation.current+=1;}},[reload]);
  useEffect(()=>{setOffset(0);setDecision(null);},[organisation,branch]);
  useEffect(()=>{
    auditGeneration.current+=1;setAuditOpen(null);setAuditRecords([]);setAuditError("");
  },[organisation,branch,offset,filter]);
  async function toggleAudit(id:number){
    if(auditOpen===id){auditGeneration.current+=1;setAuditOpen(null);setAuditRecords([]);return;}
    const token=++auditGeneration.current;
    setAuditOpen(id);setAuditRecords([]);setAuditError("");setAuditBusy(true);
    try{
      const response=await fetchJson<{results:HandoverAuditEvent[]}>(
        "/api/v1/shift-handovers/"+id+"/events/");
      if(token===auditGeneration.current)setAuditRecords(response.results);
    }catch(e){
      if(token===auditGeneration.current){
        setAuditError(e instanceof Error?e.message:"Unable to read handover history.");
      }
    }finally{if(token===auditGeneration.current)setAuditBusy(false);}
  }
  const selected=duties.find(d=>d.id===outgoing);
  const eligible=duties.filter(d=>d.incoming.length>0);

  useEffect(()=>{const reconnect=()=>void reload();window.addEventListener("online",reconnect);return()=>window.removeEventListener("online",reconnect);},[reload]);
  const draft:Draft={outgoing,incoming,summary,incidentNotes,equipment,submissionId};
  function restoreDraft(d:Draft){setOutgoing(d.outgoing);setIncoming(d.incoming);setSummary(d.summary);setIncidentNotes(d.incidentNotes);setEquipment(d.equipment);setSubmissionId(d.submissionId);}
  async function submit(e:React.FormEvent){
    e.preventDefault();
    if(busy||submitLock.current||!online||!account||outgoing===null||incoming===null||summary.trim().length<12)return;
    // Keep the submit control focusable until the confirmation settles.
    // The synchronous ref prevents duplicate submissions while the dialog is open.
    submitLock.current=true;
    setError("");setNotice("");
    try{
    if(!(await confirm({
      title:"Record officer shift handover",tone:"caution",confirmLabel:"Submit for receipt",
      description:"The recorded briefing, equipment declaration and open incident snapshot will await the incoming officer and independent supervisor. No proof of physical presence, inventory transfer, payroll update or incident closure is implied.",
    })))return;
      setBusy(true);
      const scope=new URLSearchParams();if(organisation)scope.set("organisation",String(organisation));if(branch)scope.set("branch",String(branch));
      const fresh=await fetchJson<{results:Duty[];draft_account:string}>("/api/v1/shift-handovers/candidates/?"+scope);
      if(fresh.draft_account!==account||accountRef.current!==account){accountRef.current=null;setAccount(null);setOutgoing(null);setIncoming(null);setSummary("");setIncidentNotes("");setEquipment([]);setSubmissionId(null);throw new Error("Account changed. Reopen this workspace before submitting.");}
      if(!submissionId&&!fresh.results.some(x=>x.id===outgoing&&x.incoming.some(y=>y.id===incoming)))throw new Error("Duty pairing is no longer eligible. Refresh and select a current duty.");
      const key=submissionId??crypto.randomUUID();setSubmissionId(key);
      await persist.current?.({...draft,submissionId:key});
      const result=await fetchJson<{replayed?:boolean;handover:Handover}>("/api/v1/shift-handovers/",{method:"POST",body:JSON.stringify({
        client_submission_id:key,outgoing_assignment_id:outgoing,incoming_assignment_id:incoming,
        outgoing_summary:summary.trim(),incident_notes:incidentNotes.trim(),
        equipment_manifest:equipment.map(item=>({...item,name:item.name.trim(),note:item.note.trim()})),
      })});
      clearSaved.current?.();setOutgoing(null);setIncoming(null);setSummary("");setIncidentNotes("");setEquipment([]);setSubmissionId(null);
      setFilter("all");setOffset(0);setNotice(result.replayed?"Recovered existing handover #"+result.handover.id+" ("+labels[result.handover.status]+"). No duplicate created.":"Handover submitted for incoming officer acknowledgment.");
      await reload();
    }catch(e){setError(e instanceof Error?e.message:"Handover submission failed.");
    }finally{setBusy(false);submitLock.current=false;}
  }

  async function process(e:React.FormEvent){
    e.preventDefault();
    if(busy||!decision||note.trim().length<10)return;
    if(!(await confirm({
      title:"Record signed handover decision",tone:"caution",confirmLabel:"Record decision",
      description:"Your account identity and written decision will be audited. Manual acknowledgment is not independent verification of physical equipment, officer location or incident resolution.",
    })))return;
    setBusy(true);setError("");setNotice("");
    try{
      await fetchJson("/api/v1/shift-handovers/"+decision.id+"/action/",{
        method:"POST",body:JSON.stringify({action:decision.action,note:note.trim()}),
      });
      setDecision(null);setNote("");setFilter("all");setOffset(0);
      setNotice("Decision recorded with a timestamped audit event.");
      await reload();
    }catch(e){setError(e instanceof Error?e.message:"Decision could not be saved.");
    }finally{setBusy(false);}
  }

  function editEquipment(i:number,key:keyof Equipment,value:string|number){
    setEquipment(items=>items.map((item,j)=>j===i?{...item,[key]:value}:item));
  }
  function showDecision(id:number,action:Decision){setDecision({id,action});setNote("");}

  return <div className="handover-studio">
    <section className="handover-hero">
      <div><span className="handover-eyebrow"><ClipboardList size={17}/> DUTY CONTINUITY & CONTROL</span>
        <h2>Every change of guard, accounted for.</h2>
        <p>Outgoing briefing → incoming acknowledgment → independent supervisor approval.</p></div>
      <button type="button" className="secondary" onClick={()=>void reload()} disabled={busy||loading}>
        <RefreshCw size={16}/> Refresh
      </button>
    </section>
    <p className="handover-disclaimer"><ShieldCheck size={17}/>
      Manual declarations only—not verified GPS, biometrics, physical custody, payroll or closed incidents.</p>
    {error&&<p className="handover-alert" role="alert"><AlertTriangle size={17}/>{error}</p>}
    {notice&&<p className="handover-ok" role="status"><CheckCircle2 size={17}/>{notice}</p>}
    {canExport&&organisation!==null&&<HandoverPolicyEditor
      organisation={organisation} branch={branch}/>}
    {canExport&&<EquipmentRegister key={String(organisation)+":"+String(branch)} organisation={organisation} branch={branch}/>}
    <HandoverReminderInbox/>
    <section className="handover-start panel">
      <div className="handover-section-head"><div><h3><Plus size={18}/> Start a shift handover</h3>
        <p>Declare outstanding issues and equipment to the incoming guard.</p></div>
        <span className="handover-meta">{eligible.length} eligible duties</span></div>
      <HandoverDraftRecovery key={String(account)} scope={account===null?null:JSON.stringify([account,organisation,branch])} draft={draft} onRestore={restoreDraft} online={online} disabled={busy} persist={persist} clearSaved={clearSaved}/>
      {!online&&<p className="handover-alert" role="status">Offline: keep drafting. Reconnect and explicitly submit; no background submission.</p>}
      {submissionId&&<p className="handover-review-note">Submission may already have reached the server. Retry the unchanged briefing or check the register before discarding this draft.</p>}
      {eligible.length===0&&!outgoing?<p className="handover-empty">No eligible same-site outgoing and incoming duties. First roster two officers on consecutive shifts at a security site.</p>:
        <form className="handover-form" onSubmit={e=>void submit(e)}>
          <div className="handover-form-grid">
            <label>Outgoing duty<select required value={outgoing??""}
              onChange={e=>{setOutgoing(e.target.value?Number(e.target.value):null);setIncoming(null);}}>
              <option value="">Select your outgoing duty…</option>
              {outgoing!==null&&!selected&&<option value={outgoing}>Previously selected duty (server will recheck)</option>}
              {eligible.map(d=><option key={d.id} value={d.id}>{d.site_name} · ends {timestamp(d.ends_at)}</option>)}
            </select></label>
            <label>Incoming officer<select required value={incoming??""} disabled={!outgoing}
              onChange={e=>setIncoming(e.target.value?Number(e.target.value):null)}>
              <option value="">Select the incoming officer…</option>
              {incoming!==null&&!selected?.incoming.some(x=>x.id===incoming)&&<option value={incoming}>Previously selected incoming duty</option>}
              {(selected?.incoming||[]).map(item=><option key={item.id} value={item.id}>
                {item.officer} · starts {timestamp(item.starts_at)}
              </option>)}
            </select></label>
          </div>
          <label>Outgoing briefing<textarea required minLength={12} maxLength={2000} rows={3} value={summary}
            onChange={e=>setSummary(e.target.value)}
            placeholder="Post condition, security alerts, shift responsibilities and outstanding action…"/></label>
          <label>Unresolved incident instructions<textarea maxLength={2000} rows={2}
            value={incidentNotes} onChange={e=>setIncidentNotes(e.target.value)}
            placeholder="Specific follow-up required from incoming staff (optional)…"/></label>
          <div className="handover-equipment-heading"><div><strong><PackageCheck size={17}/> Declared equipment</strong>
            <small>A written inventory declaration, not a verified physical transfer.</small></div>
            <button className="secondary" type="button" disabled={equipment.length>=20}
              onClick={()=>setEquipment(items=>[...items,blankEquipment()])}><Plus size={15}/> Add item</button></div>
          {equipment.map((item,i)=><div className="handover-equipment-row" key={i}>
            <label>Item<input required minLength={2} maxLength={100} placeholder="Radio, torch, keys…" value={item.name}
              onChange={e=>editEquipment(i,"name",e.target.value)}/></label>
            <label>Qty<input required type="number" min={1} max={10000} step={1} value={item.quantity}
              onChange={e=>editEquipment(i,"quantity",Number(e.target.value))}/></label>
            <label>Condition<select value={item.condition} onChange={e=>editEquipment(i,"condition",e.target.value)}>
              <option value="good">Good</option><option value="worn">Worn</option>
              <option value="faulty">Faulty</option><option value="missing">Missing</option></select></label>
            <label>Remarks<input maxLength={200} value={item.note} placeholder="Optional"
              onChange={e=>editEquipment(i,"note",e.target.value)}/></label>
            <button className="handover-remove" type="button" aria-label={"Remove equipment item "+(i+1)}
              onClick={()=>setEquipment(items=>items.filter((_,j)=>i!==j))}><Trash2 size={17}/></button>
          </div>)}
          <div className="handover-form-footer"><span><Clock3 size={15}/> 12 hours before to 72 hours after the outgoing duty ends</span>
            <button className="primary" type="submit" disabled={busy||!online||!account||!incoming||summary.trim().length<12}>
              {busy?"Submitting…":"Submit handover"}<ArrowRight size={17}/></button></div>
        </form>}
    </section>
    <section className="handover-queue panel">
      <div className="handover-section-head"><div><h3><Users size={19}/> Handover register & approvals</h3>
        <p>Only your own duties and the branches you supervise.</p></div>
        <span className="handover-meta">{total.toLocaleString("en-GH")} records</span></div>
      {canExport&&<div className="handover-export-actions">
        <a className="secondary" download
          href={"/api/v1/shift-handovers/export/?"+
            new URLSearchParams({
              days:"30",
              status:filter,
              ...(organisation?{organisation:String(organisation)}:{}),
              ...(branch?{branch:String(branch)}:{}),
            })}>
          Export authorized 30-day register (CSV)
        </a>
        <small>Summary metadata only. No confidential handover notes or evidence bytes.</small>
      </div>}
      <div className="handover-filters" aria-label="Handover status counts">
        {filters.map(state=><button key={state} type="button" aria-pressed={filter===state}
          className={state===filter?"handover-filter-active":""} disabled={busy}
          onClick={()=>{setFilter(state);setOffset(0);setDecision(null);}}>
          <strong>{(counts[state]||0).toLocaleString("en-GH")}</strong><span>{labels[state]}</span>
        </button>)}
      </div>
      {loading?<p className="handover-empty">Loading handovers…</p>:rows.length===0?
        <p className="handover-empty">No handovers in this operating scope or state.</p>:
        <div className="handover-cases">{rows.map(h=><article key={h.id} className="handover-case">
          <header className="handover-case-top"><div><small>{h.branch_name} · HANDOVER #{h.id}</small>
            <h4>{h.site_name}</h4><small>{timestamp(h.created_at)}</small></div>
            <span className={"handover-state handover-state-"+h.status}>{labels[h.status]}</span></header>
          {h.followup_due_at&&<p className={h.followup_overdue?"handover-alert":"handover-review-note"} role="status">
            <Clock3 size={16}/>{h.followup_overdue?"Internal follow-up overdue":"Internal follow-up due"}:
            {" "}{timestamp(h.followup_due_at)}
            {" "}· illustrative timing, not contractual SLA or proof of physical handover
          </p>}
          <div className="handover-officers"><div><span>Outgoing officer</span><strong>{h.outgoing_officer}</strong>
            <small>Ends {timestamp(h.outgoing_ends_at)}</small></div><ArrowRight size={20}/>
            <div><span>Incoming officer</span><strong>{h.incoming_officer}</strong>
              <small>Starts {timestamp(h.incoming_starts_at)}</small></div></div>
          <div className="handover-progress">
            {["Briefing recorded","Received by replacement","Independently approved"].map((step,i)=>
              <span key={step} className={progress[h.status]>=i+1?"handover-step-done":""}>
                <i>{progress[h.status]>=i+1?<CheckCircle2 size={15}/>:i+1}</i>{step}
              </span>)}
          </div>
          {h.status==="rejected"&&<p className="handover-alert"><AlertTriangle size={16}/> Rejected. Review the explanations before requesting a new handover.</p>}
          {h.prior_rejected_handover_id&&<p className="handover-review-note">
            <strong>Corrected submission:</strong> This record follows rejected handover
            {" "}#{h.prior_rejected_handover_id}. The original rejection remains in the audit register.
          </p>}
          <div className="handover-briefing"><strong>Outgoing briefing</strong><p>{h.outgoing_summary}</p>
            {h.incident_notes&&<p><strong>Incident instructions: </strong>{h.incident_notes}</p>}</div>
          <div className="handover-snapshot-grid">
            <div><h5><FileCheck2 size={16}/> Open incidents at submission</h5>
              {h.incident_snapshot.length===0?<p>No unresolved incidents listed in the site register at submission.</p>:
                <ul>{h.incident_snapshot.map((item,i)=><li key={item.id??i}>
                  {item.truncated?item.notice:((item.reference||"Incident")+": "+(item.title||"")+" ("+(item.status||"")+")")}
                </li>)}</ul>}</div>
            <div><h5><PackageCheck size={16}/> Declared equipment</h5>
              {h.equipment_manifest.length===0?<p>No equipment declared.</p>:
                <ul>{h.equipment_manifest.map((item,i)=><li key={i}>
                  {item.quantity} × {item.name} · {item.condition}{item.note?" · "+item.note:""}
                </li>)}</ul>}</div>
          </div>
          {h.receiver_note&&<p className="handover-review-note"><strong>Incoming officer: </strong>{h.receiver_note}</p>}
          {h.supervisor_note&&<p className="handover-review-note"><strong>Supervisor: </strong>{h.supervisor_note}</p>}
          <EquipmentReconciliationPanel key={"equipment-"+h.id} handoverId={h.id}/>
          <HandoverEscalationPanel key={h.id+"-"+(organisation??"all")+"-"+(branch??"all")} handoverId={h.id}/>
          <div className="handover-audit">
            <button type="button" className="secondary" aria-expanded={auditOpen===h.id}
              onClick={()=>void toggleAudit(h.id)}>
              <Clock3 size={15}/>{auditOpen===h.id?"Close audit history":"View audited timeline"}
            </button>
            {auditOpen===h.id&&<div className="handover-audit-events">
              {auditBusy&&<p role="status">Retrieving authorized audit history…</p>}
              {auditError&&<p className="handover-alert" role="alert">{auditError}</p>}
              {!auditBusy&&!auditError&&auditRecords.length===0&&
                <p>No application audit events recorded for this handover.</p>}
              {!auditBusy&&!auditError&&auditRecords.length>0&&
                <ol>{auditRecords.map(event=><li key={event.event_id}>
                  <strong>{event.label}</strong>
                  <small>{timestamp(event.occurred_at)} · {event.actor}</small>
                </li>)}</ol>}
              <small>Application audit events are not forensic-certified signatures or proof of physical transfer.</small>
            </div>}
          </div>
          {(h.can_receive||h.can_review)&&<div className="handover-actions">
            {h.can_receive&&<>
              <button type="button" className="secondary" disabled={busy} onClick={()=>showDecision(h.id,"acknowledge")}>Acknowledge receipt</button>
              <button type="button" className="secondary" disabled={busy} onClick={()=>showDecision(h.id,"reject_receiver")}>Dispute handover</button></>}
            {h.can_review&&<>
              <button type="button" className="secondary" disabled={busy} onClick={()=>showDecision(h.id,"approve")}>Supervisor approve</button>
              <button type="button" className="secondary" disabled={busy} onClick={()=>showDecision(h.id,"reject_supervisor")}>Supervisor reject</button></>}
          </div>}
          {decision?.id===h.id&&<form className="handover-decision" onSubmit={e=>void process(e)}>
            <strong>Record {decision.action.replaceAll("_"," ")} decision</strong>
            <label>Written explanation<textarea required rows={3} minLength={10} maxLength={700}
              value={note} onChange={e=>setNote(e.target.value)}
              placeholder="Explain your signed acknowledgment or supervisory decision…"/></label>
            <div><button type="button" className="secondary" onClick={()=>setDecision(null)}>Cancel</button>
              <button type="submit" className="primary" disabled={busy||note.trim().length<10}>
                {busy?"Saving…":"Record decision"}<ShieldCheck size={16}/></button></div>
          </form>}
        </article>)}</div>}
      {!loading&&total>0&&<footer className="handover-pagination">
        <span>Showing {offset+1}–{offset+rows.length} of {total.toLocaleString("en-GH")}</span>
        <div><button type="button" className="secondary" disabled={busy||offset===0}
          onClick={()=>setOffset(v=>Math.max(0,v-20))}>Previous</button>
          <button type="button" className="secondary" disabled={busy||!hasMore}
            onClick={()=>setOffset(v=>v+20)}>Next</button></div>
      </footer>}
    </section>
  </div>;
}
