"use client";
import {ghanaInputToUtc} from "../lib/ghanaFormat";
import {useCallback,useEffect,useRef,useState} from "react";
import {AlertTriangle,CalendarClock,CheckCircle2,RefreshCw,ShieldCheck} from "lucide-react";
import {useConfirmAction} from "./ConfirmationProvider";
import OfflineDutyQueue from "./OfflineDutyQueue";
import {LocalDutyLocationPreview} from "./LocationPolicyStudio";

type Attendance="present"|"late"|"absent";
type Correction={
  id:number;assignment_id:number;site_name:string;officer_name:string;branch_name:string;
  stale_source:boolean;can_review:boolean;
  starts_at:string;ends_at:string;status:"pending"|"approved"|"rejected";reason:string;
  original:{attendance:string;check_in:string|null;check_out:string|null};
  proposed:{attendance:string;check_in:string|null;check_out:string|null};
  submitted_at:string;review_note:string;reviewed_at:string|null;
};
type Duty={id:number;site_name:string;starts_at:string;ends_at:string;
  attendance:string;check_in:string|null;check_out:string|null};
type Evidence={id:number;action:string;occurred_at:string};
type StatusFilter="pending"|"approved"|"rejected"|"all";
type ReviewSummary=Record<StatusFilter,number>;
type CorrectionList={results:Correction[];summary:ReviewSummary;total:number;
  limit:number;offset:number;has_more:boolean;next_offset:number|null};
const emptySummary=():ReviewSummary=>({pending:0,approved:0,rejected:0,all:0});
const pageSize=25;
function format(value:string|null){return value?new Date(value).toLocaleString("en-GH",{timeZone:"Africa/Accra",dateStyle:"medium",timeStyle:"short"}):"—";}
function csrf(){return typeof document!=="undefined"?
  decodeURIComponent((document.cookie.match(/(?:^|; )csrftoken=([^;]*)/)||[])[1]||""):"";}
async function fetchJson<T>(url:string,init:RequestInit={}):Promise<T>{
  const response=await fetch(url,{cache:"no-store",credentials:"same-origin",...init,
    headers:{...(init.body?{"Content-Type":"application/json","X-CSRFToken":csrf()}:{}),...init.headers}});
  let body:Record<string,unknown>={};
  try{body=await response.json() as Record<string,unknown>}catch{}
  if(!response.ok)throw new Error(typeof body.detail==="string"?body.detail:
    Object.entries(body).map(([k,v])=>k+": "+String(v)).join("; ")||"Request failed.");
  return body as T;
}
const toISO=ghanaInputToUtc;

export default function AttendanceCorrections({mode,organisation,branch}:{
  mode:"mine"|"review";organisation:number|null;branch:number|null;
}){
  const confirm=useConfirmAction();
  const [items,setItems]=useState<Correction[]>([]);
  const [duties,setDuties]=useState<Duty[]>([]);
  const [filter,setFilter]=useState<StatusFilter>("pending");
  const [offset,setOffset]=useState(0);
  const [summary,setSummary]=useState<ReviewSummary>(emptySummary);
  const [total,setTotal]=useState(0),[hasMore,setHasMore]=useState(false);
  const newestLoad=useRef(0);
  const actionLock=useRef(false),mounted=useRef(false);
  useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;};},[]);
  const [loading,setLoading]=useState(true),[busy,setBusy]=useState(false);
  const [error,setError]=useState(""),[notice,setNotice]=useState("");
  const [assignment,setAssignment]=useState<number|null>(null);
  const [attendance,setAttendance]=useState<Attendance>("present");
  const [checkIn,setCheckIn]=useState(""),[checkOut,setCheckOut]=useState(""),[reason,setReason]=useState("");
  const [review,setReview]=useState<{id:number;action:"approve"|"reject"}|null>(null);
  const [note,setNote]=useState("");
  const [evidence,setEvidence]=useState<Evidence[]>([]),[selectedEvidence,setSelectedEvidence]=useState<number[]>([]);
  const [evidenceBusy,setEvidenceBusy]=useState(false),[evidenceError,setEvidenceError]=useState("");
  const evidenceVersion=useRef(0);
  useEffect(()=>{
    const generation=++evidenceVersion.current;setEvidence([]);setSelectedEvidence([]);setEvidenceError("");setEvidenceBusy(false);
    if(!review)return;
    setEvidenceBusy(true);
    fetchJson<{results:Evidence[]}>("/api/v1/attendance/corrections/"+review.id+"/evidence/").then(data=>{
      if(generation===evidenceVersion.current)setEvidence(data.results);
    }).catch(e=>{if(generation===evidenceVersion.current)setEvidenceError(e instanceof Error?e.message:"Unable to load audit references.");})
      .finally(()=>{if(generation===evidenceVersion.current)setEvidenceBusy(false);});
    return()=>{evidenceVersion.current++;};
  },[review]);
  const reload=useCallback(async()=>{
    const generation=++newestLoad.current;
    setLoading(true);setError("");setItems([]);setDuties([]);
    try{
      const params=new URLSearchParams({
        status:mode==="mine"?"all":filter,limit:String(pageSize),offset:String(offset)
      });
      if(organisation)params.set("organisation",String(organisation));
      if(branch!==null)params.set("branch",String(branch));
      const res=await fetchJson<CorrectionList>("/api/v1/attendance/corrections/?"+params);
      if(generation!==newestLoad.current)return;
      // After an independent decision, the last page may become empty. Move
      // back instead of stranding a manager on a page beyond the total.
      if(offset>=res.total&&offset>0){setOffset(Math.max(0,offset-pageSize));return}
      setItems(res.results);setSummary(res.summary);setTotal(res.total);setHasMore(res.has_more);
      if(mode==="mine"){
        const rosterParams=new URLSearchParams();
        if(organisation)rosterParams.set("organisation",String(organisation));
        if(branch!==null)rosterParams.set("branch",String(branch));
        const roster=await fetchJson<{results:Duty[]}|Duty[]>("/api/v1/my-shifts/?"+rosterParams);
        if(generation!==newestLoad.current)return;
        setDuties(Array.isArray(roster)?roster:roster.results);
      }
    }catch(e){
      if(generation===newestLoad.current){
        setError(e instanceof Error?e.message:"Unable to load attendance records.");
        setSummary(emptySummary());setTotal(0);setHasMore(false);
      }
    }finally{if(generation===newestLoad.current)setLoading(false)}
  },[mode,organisation,branch,filter,offset]);
  useEffect(()=>{void reload();return()=>{newestLoad.current+=1}},[reload]);
  useEffect(()=>{setOffset(0);setReview(null);setAssignment(null);setNote("");},[mode,organisation,branch]);

  async function sendRequest(e:React.FormEvent){
    e.preventDefault();
    if(assignment===null||actionLock.current||loading||reason.trim().length<10||!duties.some(d=>d.id===assignment))return;
    const generation=newestLoad.current;
    const payload={assignment_id:assignment,reason:reason.trim(),attendance,
      check_in:attendance==="absent"?null:toISO(checkIn),
      check_out:attendance==="absent"?null:toISO(checkOut)};
    actionLock.current=true;setBusy(true);setError("");setNotice("");
    try{
      if(!(await confirm({title:"Submit attendance correction",
        description:"The original record remains unchanged until an independent supervisor reviews this claim. This does not prove your physical location or adjust payroll.",
        confirmLabel:"Request review",tone:"caution"}))||!mounted.current||generation!==newestLoad.current)return;
      await fetchJson("/api/v1/attendance/corrections/",{method:"POST",body:JSON.stringify(payload)});
      if(!mounted.current||generation!==newestLoad.current)return;
      setAssignment(null);setReason("");setCheckIn("");setCheckOut("");
      setNotice("Request sent. Original attendance unchanged until independent review.");
      await reload();
    }catch(e){if(mounted.current&&generation===newestLoad.current)setError(e instanceof Error?e.message:"Could not submit request.");}
    finally{actionLock.current=false;if(mounted.current)setBusy(false)}
  }
  async function sendDecision(e:React.FormEvent){
    e.preventDefault();
    if(!review||actionLock.current||loading||evidenceBusy||note.trim().length<10)return;
    const generation=evidenceVersion.current,loadGeneration=newestLoad.current;
    const id=review.id,payload={action:review.action,note:note.trim(),evidence_event_ids:[...selectedEvidence]};
    actionLock.current=true;setBusy(true);setError("");setNotice("");
    try{
      if(!(await confirm({title:review.action==="approve"?"Approve correction":"Reject correction",
        description:"Record a supervisor decision. Approval updates the duty record with a before/after audit entry; no physical presence verification or payroll adjustment is implied.",
        confirmLabel:"Record decision",tone:"caution"}))||!mounted.current||generation!==evidenceVersion.current||loadGeneration!==newestLoad.current)return;
      await fetchJson("/api/v1/attendance/corrections/"+id+"/decision/",{method:"POST",body:JSON.stringify(payload)});
      if(!mounted.current||loadGeneration!==newestLoad.current)return;
      setReview(null);setNote("");
      setNotice("Reviewer decision saved. Payroll must be reconciled independently.");
      await reload();
    }catch(e){if(mounted.current&&loadGeneration===newestLoad.current)setError(e instanceof Error?e.message:"Could not save reviewer decision.");}
    finally{actionLock.current=false;if(mounted.current)setBusy(false)}
  }
  const pending=new Set(items.filter(item=>item.status==="pending").map(item=>item.assignment_id));
  return <section className="attendance-corrections" aria-label="Attendance corrections">
    <header className="attendance-corrections-header">
      <div><h3><CalendarClock size={20}/>{mode==="mine"?"My attendance correction requests":"Supervisor attendance reviews"}</h3>
        <p>{mode==="mine"?"Request a correction to a missed or disputed duty timestamp.":
          "Review branch requests independently, with the original and proposed values preserved for audit."}</p></div>
      <button className="secondary" type="button" disabled={busy||loading} onClick={()=>void reload()}><RefreshCw size={16}/> Refresh</button>
    </header>
    <p className="attendance-corrections-disclaimer"><ShieldCheck size={16}/>
      Manual review is not verified GPS, biometrics or independent proof of presence. No automatic payroll changes.
    </p>
    {error&&<p role="alert" className="attendance-corrections-error"><AlertTriangle size={16}/>{error}</p>}
    {notice&&<p role="status" className="attendance-corrections-success"><CheckCircle2 size={16}/>{notice}</p>}
    {mode==="mine"&&<div className="attendance-corrections-roster">
      <h4>Your duty roster</h4>
      <LocalDutyLocationPreview duties={duties}/>
      <OfflineDutyQueue key={String(organisation)+":"+String(branch)} kind="duty" operatingScope={String(organisation)+":"+String(branch)} targets={duties.map(d=>({id:d.id,label:d.site_name+" · "+format(d.starts_at)}))}/>
      <div className="attendance-corrections-duty-grid">
        {duties.slice(0,40).map(duty=><article className="attendance-corrections-duty" key={duty.id}>
          <strong>{duty.site_name}</strong><small>{format(duty.starts_at)} – {format(duty.ends_at)}</small>
          <small>Recorded: {duty.attendance} · In: {format(duty.check_in)} · Out: {format(duty.check_out)}</small>
          <button className="secondary" type="button" disabled={busy||pending.has(duty.id)}
            onClick={()=>setAssignment(assignment===duty.id?null:duty.id)}>
            {pending.has(duty.id)?"Review pending":assignment===duty.id?"Close form":"Request correction"}
          </button>
        </article>)}
      </div>
      {assignment!==null&&<form className="attendance-corrections-form" onSubmit={e=>void sendRequest(e)}>
        <h4>Duty #{assignment}: proposed correction</h4>
        <label>Claimed status<select value={attendance} onChange={e=>setAttendance(e.target.value as Attendance)}>
          <option value="present">Present</option><option value="late">Late</option><option value="absent">Absent</option>
        </select></label>
        {attendance!=="absent"&&<>
          <label>Claimed check-in (Ghana time)<input type="datetime-local" required value={checkIn} onChange={e=>setCheckIn(e.target.value)}/></label>
          <label>Claimed checkout (Ghana time, optional)<input type="datetime-local" value={checkOut} onChange={e=>setCheckOut(e.target.value)}/></label>
        </>}
        <label>Reason<textarea required minLength={10} maxLength={700} rows={3} value={reason}
          onChange={e=>setReason(e.target.value)} placeholder="Explain why the original duty record is inaccurate…"/></label>
        <button className="primary" disabled={busy||reason.trim().length<10} type="submit">
          {busy?"Submitting…":"Send for independent review"}</button>
      </form>}
    </div>}
    {mode==="review"&&<div className="attendance-corrections-review-tools">
      <div className="attendance-corrections-summary" aria-label="Scoped review counts">
        {(["pending","approved","rejected","all"] as StatusFilter[]).map(status=>
          <button type="button" key={status} disabled={loading||busy} aria-pressed={filter===status}
            className={filter===status?"attendance-corrections-summary-active":""}
            onClick={()=>{setFilter(status);setOffset(0);setReview(null)}}>
            <strong>{summary[status].toLocaleString("en-GH")}</strong><span>{status==="all"?"All requests":status}</span>
          </button>
        )}
      </div>
      <label>Review filter <select value={filter}
        onChange={e=>{setFilter(e.target.value as StatusFilter);setOffset(0);setReview(null)}}>
        <option value="pending">Pending approvals</option><option value="approved">Approved</option>
        <option value="rejected">Rejected</option><option value="all">All decisions</option>
      </select></label>
    </div>}
    <h4>{mode==="mine"?"Your request history":"Branch approval queue"}</h4>
    {loading&&<p>Loading requests…</p>}
    {!loading&&items.length===0&&<p>No attendance corrections in this view.</p>}
    {!loading&&items.map(item=><article className="attendance-corrections-case" key={item.id}>
      <div className="attendance-corrections-case-head"><div><strong>{item.officer_name} · {item.site_name}</strong>
        <small>{item.branch_name} · {format(item.starts_at)} – {format(item.ends_at)}</small></div>
        <span className={"attendance-corrections-status status-"+item.status}>{item.status}</span></div>
      <p><strong>Officer reason:</strong> {item.reason}</p>
      <div className="attendance-corrections-comparison">
        <div><span>Recorded</span><strong>{item.original.attendance}</strong><small>In: {format(item.original.check_in)}</small><small>Out: {format(item.original.check_out)}</small></div>
        <div><span>Proposed</span><strong>{item.proposed.attendance}</strong><small>In: {format(item.proposed.check_in)}</small><small>Out: {format(item.proposed.check_out)}</small></div>
      </div>
      <small>Requested: {format(item.submitted_at)}{item.reviewed_at?" · Reviewed: "+format(item.reviewed_at):""}</small>
      {item.review_note&&<p><strong>Reviewer note:</strong> {item.review_note}</p>}
      {item.stale_source&&<p className="attendance-corrections-warning" role="status">
        <AlertTriangle size={16}/>The duty record changed after submission. Approval is blocked;
        a separate reviewer may reject this stale request with a documented note.
      </p>}
      {mode==="review"&&item.status==="pending"&&!item.can_review&&<small>
        You are not the independent reviewer for this request.
      </small>}
      {mode==="review"&&item.status==="pending"&&item.can_review&&<div className="attendance-corrections-actions">
        {!item.stale_source&&<button className="secondary" disabled={busy}
          onClick={()=>{setReview({id:item.id,action:"approve"});setNote("");}}>Approve</button>}
        <button className="secondary" disabled={busy}
          onClick={()=>{setReview({id:item.id,action:"reject"});setNote("");}}>
          {item.stale_source?"Reject stale request":"Reject"}
        </button>
      </div>}
      {mode==="review"&&review?.id===item.id&&<form className="attendance-corrections-form" onSubmit={e=>void sendDecision(e)}>
        <strong>{review.action==="approve"?"Approve correction":"Reject correction"}</strong>
        <label>Independent review note<textarea value={note} onChange={e=>setNote(e.target.value)} rows={3}
          required minLength={10} maxLength={700} placeholder="Document the basis for your decision…"/></label>
        <fieldset className="attendance-corrections-comparison"><legend>Internal audit references (optional)</legend>
          <small>Self-attested duty timestamps only. No evidence upload or independent proof of presence.</small>
          {evidenceBusy&&<p role="status">Loading eligible audit records…</p>}
          {evidenceError&&<p role="alert">{evidenceError}</p>}
          {!evidenceBusy&&!evidenceError&&evidence.length===0&&<p>No eligible self-attestation records. Explain the basis for the decision.</p>}
          {evidence.map(event=><label key={event.id}><input type="checkbox" checked={selectedEvidence.includes(event.id)}
            disabled={busy||(!selectedEvidence.includes(event.id)&&selectedEvidence.length>=20)}
            onChange={e=>setSelectedEvidence(ids=>e.target.checked?[...ids,event.id]:ids.filter(id=>id!==event.id))}/>
            {event.action==="self_check_in"?"Check-in":"Checkout"} · {format(event.occurred_at)} · #{event.id}</label>)}
        </fieldset>
        <div className="attendance-corrections-actions">
          <button type="button" className="secondary" onClick={()=>setReview(null)}>Cancel</button>
          <button type="submit" className="primary" disabled={busy||evidenceBusy||note.trim().length<10}>Record decision</button>
        </div>
      </form>}
    </article>)}
    {!loading&&total>0&&<nav className="attendance-corrections-pages" aria-label="Attendance request pages">
      <span>Showing {offset+1}–{offset+items.length} of {total.toLocaleString("en-GH")} requests</span>
      <div className="attendance-corrections-actions">
        <button className="secondary" type="button" disabled={busy||offset===0}
          onClick={()=>{setOffset(v=>Math.max(0,v-pageSize));setReview(null)}}>Previous</button>
        <button className="secondary" type="button" disabled={busy||!hasMore}
          onClick={()=>{setOffset(v=>v+pageSize);setReview(null)}}>Next</button>
      </div>
    </nav>}
  </section>;
}
