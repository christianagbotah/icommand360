"use client";
import {ghanaInputToUtc} from "../lib/ghanaFormat";

import {useCallback,useEffect,useRef,useState} from "react";
import {
  AlertTriangle,Camera,CheckCircle2,ClipboardCheck,Download,FileLock2,
  FileText,HardDriveDownload,RefreshCw,ShieldCheck,ShieldX,UploadCloud,Video
} from "lucide-react";

type EvidenceKind="photo"|"document"|"cctv_reference";
type EvidenceStatus="pending"|"verified"|"rejected";
type EvidenceRecord={
  id:number;case_id:number;incident_reference:string;
  kind:EvidenceKind;title:string;description:string;source_camera:string;
  source_reference:string;recorded_at:string|null;original_filename:string;
  content_type:string;byte_size:number;sha256:string|null;has_attachment:boolean;
  submitted_by:string;submitted_at:string;status:EvidenceStatus;
  reviewed_by:string|null;reviewed_at:string|null;review_note:string;
  scan_status:"not_applicable"|"unscanned"|"clean"|"infected"|"error";
  scan_checked_at:string|null;
  legal_hold:boolean;legal_hold_at:string|null;legal_hold_by:string|null;
  legal_hold_reason:string;retention_review_on:string|null;
  retention_last_reviewed_at:string|null;retention_last_reviewed_by:string|null;
  retention_last_review_note:string;
};
type EvidenceResponse={results:EvidenceRecord[];limit:number;notice:string};
const root="/api/v1/control-room/";
function cookie(){
  if(typeof document==="undefined")return "";
  const match=document.cookie.match(/(?:^|; )csrftoken=([^;]*)/);
  return match?decodeURIComponent(match[1]):"";
}
async function fetchEvidence<T>(url:string, init:RequestInit={}):Promise<T>{
  const response=await fetch(url,{
    cache:"no-store",credentials:"same-origin",...init,
    headers:{
      ...(init.body?{"X-CSRFToken":cookie()}:{}),
      ...(init.body&&typeof init.body==="string"?{"Content-Type":"application/json"}:{}),
      ...init.headers
    },
  });
  let result:Record<string,unknown>={};
  try{result=await response.json() as Record<string,unknown>}catch{}
  if(!response.ok)throw new Error(
    typeof result.detail==="string"?result.detail:
      Object.entries(result).map(([key,value])=>`${key}: ${String(value)}`).join(" · ")||
      `Request failed (HTTP ${response.status})`
  );
  return result as T;
}
function date(value:string|null){
  if(!value)return "—";
  return new Date(value).toLocaleString("en-GH",{timeZone:"Africa/Accra",dateStyle:"medium",timeStyle:"short"});
}
function kindLabel(kind:EvidenceKind){
  return kind==="photo"?"Photo":kind==="document"?"PDF document":"CCTV recorder reference";
}

export default function ControlRoomEvidence({caseId,orgId,onCustodyChanged}:{
  caseId:number;orgId:number;onCustodyChanged?:()=>void;
}){
  const [items,setItems]=useState<EvidenceRecord[]>([]);
  const [username,setUsername]=useState("");
  const [canManageCustody,setCanManageCustody]=useState(false);
  const [custodyId,setCustodyId]=useState<number|null>(null);
  const [custodyAction,setCustodyAction]=useState<"place_hold"|"release_hold"|"set_retention_review"|"record_retention_review">("place_hold");
  const [custodyNote,setCustodyNote]=useState("");
  const [custodyDate,setCustodyDate]=useState("");
  const [custodyBusy,setCustodyBusy]=useState(false);
  const [loading,setLoading]=useState(true);
  const [submitting,setSubmitting]=useState(false);
  const [reviewBusy,setReviewBusy]=useState(false);
  const [message,setMessage]=useState("");
  const [error,setError]=useState("");
  const [kind,setKind]=useState<EvidenceKind>("photo");
  const [title,setTitle]=useState("");
  const [description,setDescription]=useState("");
  const [camera,setCamera]=useState("");
  const [reference,setReference]=useState("");
  const [recordedAt,setRecordedAt]=useState("");
  const [file,setFile]=useState<File|null>(null);
  const fileRef=useRef<HTMLInputElement>(null);
  const [reviewId,setReviewId]=useState<number|null>(null);
  const [decision,setDecision]=useState<"verified"|"rejected">("verified");
  const [reviewNote,setReviewNote]=useState("");
  const [showForm,setShowForm]=useState(false);

  const load=useCallback(async(silent=false)=>{
    if(!silent)setLoading(true);
    try{
      const result=await fetchEvidence<EvidenceResponse>(root+`cases/${caseId}/evidence/`);
      setItems(result.results);
      if(!silent)setError("");
    }catch(e){setError(e instanceof Error?e.message:"Evidence records could not be loaded.")}
    finally{if(!silent)setLoading(false)}
  },[caseId]);
  useEffect(()=>{void load()},[load]);
  useEffect(()=>{
    let active=true;
    void fetchEvidence<{
      username:string;is_superuser:boolean;
      grants:{organisation_id:number;role:string;branch_id:number|null;site_id:number|null;client_id:number|null;region_id:number|null}[];
    }>("/api/v1/me/").then(x=>{
      if(active){
        setUsername(x.username);
        setCanManageCustody(x.is_superuser||x.grants.some(g=>
          g.organisation_id===orgId&&["executive","admin"].includes(g.role)&&
          !g.branch_id&&!g.site_id&&!g.client_id&&!g.region_id
        ));
      }
    }).catch(()=>{});
    return ()=>{active=false};
  },[orgId]);
  useEffect(()=>{
    const timer=setInterval(()=>{
      if(document.visibilityState==="visible")void load(true);
    },60000);
    return ()=>clearInterval(timer);
  },[load]);

  function resetForm(){
    setTitle("");setDescription("");setCamera("");setReference("");setRecordedAt("");
    setFile(null);if(fileRef.current)fileRef.current.value="";
  }

  async function submit(event:React.FormEvent){
    event.preventDefault();
    if(submitting||title.trim().length<3||description.trim().length<10)return;
    setError("");setMessage("");setSubmitting(true);
    try{
      let body:FormData|string;
      if(kind==="cctv_reference"){
        if(!camera.trim()||!reference.trim()||!recordedAt)throw new Error("Enter the camera, recorder reference and time.");
        const d=ghanaInputToUtc(recordedAt);
        if(!d)throw new Error("Choose a valid footage date and time.");
        body=JSON.stringify({
          kind,title:title.trim(),description:description.trim(),
          source_camera:camera.trim(),source_reference:reference.trim(),
          recorded_at:d,
        });
      }else{
        if(!file)throw new Error("Choose an image or PDF file.");
        if(file.size>8*1024*1024||file.size===0)throw new Error("File must be between 1 byte and 8 MB.");
        body=new FormData();
        body.append("kind",kind);
        body.append("title",title.trim());
        body.append("description",description.trim());
        body.append("file",file);
      }
      const saved=await fetchEvidence<{evidence:EvidenceRecord}>(root+`cases/${caseId}/evidence/`,{
        method:"POST",body,
      });
      setMessage(saved.evidence.has_attachment&&saved.evidence.scan_status!=="clean"?
        "File recorded in quarantine. Downloads and positive verification remain blocked until malware scanning succeeds.":
        "Evidence recorded with an audit event. Independent review is still required.");
      resetForm();setShowForm(false);
      await load(true);
    }catch(e){setError(e instanceof Error?e.message:"Evidence submission was not saved.")}
    finally{setSubmitting(false)}
  }

  async function review(event:React.FormEvent){
    event.preventDefault();
    if(reviewBusy||reviewId===null||reviewNote.trim().length<10)return;
    setReviewBusy(true);setError("");setMessage("");
    try{
      await fetchEvidence(root+`evidence/${reviewId}/review/`,{
        method:"POST",body:JSON.stringify({
          decision,note:reviewNote.trim(),
        })
      });
      setMessage(`Independent review recorded: ${decision}. Original evidence preserved.`);
      setReviewId(null);setReviewNote("");
      await load(true);
    }catch(e){setError(e instanceof Error?e.message:"Unable to record this review.")}
    finally{setReviewBusy(false)}
  }

  async function custody(event:React.FormEvent){
    event.preventDefault();
    if(custodyBusy||custodyId===null||custodyNote.trim().length<10)return;
    setCustodyBusy(true);setError("");setMessage("");
    try{
      const data:Record<string,unknown>={action:custodyAction,note:custodyNote.trim()};
      if(custodyAction==="set_retention_review")data.review_on=custodyDate||null;
      if(custodyAction==="record_retention_review"){
        if(!custodyDate)throw new Error("Choose a future date for the next review.");
        data.review_on=custodyDate;
      }
      await fetchEvidence(root+`evidence/${custodyId}/custody/`,{
        method:"POST",body:JSON.stringify(data)
      });
      setMessage(custodyAction==="record_retention_review"?
        "Manual custody review recorded and next review scheduled. All evidence and legal holds are preserved.":
        "Head Office custody action saved and audited. No evidence was deleted.");
      setCustodyId(null);setCustodyNote("");setCustodyDate("");
      await load(true);
      onCustodyChanged?.();
    }catch(e){setError(e instanceof Error?e.message:"Could not update evidence custody.")}
    finally{setCustodyBusy(false)}
  }

  const pending=items.filter(item=>item.status==="pending").length;
  const verified=items.filter(item=>item.status==="verified").length;
  return <section className="cr-evidence-vault">
    <header>
      <div><h4><FileLock2 size={18}/> Incident evidence vault</h4>
        <p>Private custody records for this incident · {items.length} item{items.length===1?"":"s"} · {pending} pending · {verified} verified</p></div>
      <div className="cr-evidence-actions">
        <button type="button" onClick={()=>{setShowForm(!showForm);setError("");}}>
          <UploadCloud size={15}/> {showForm?"Close submission":"Add evidence"}
        </button>
        <button type="button" title="Refresh evidence" aria-label="Refresh evidence"
          onClick={()=>void load()} disabled={loading||submitting||reviewBusy}>
          <RefreshCw size={15}/>
        </button>
      </div>
    </header>
    <p className="cr-evidence-advisory"><ShieldCheck size={15}/>
      Files require a successful malware scan before download or positive verification. A private scanner is configured, but real-client uploads remain gated by independent offsite recovery and data-protection approval. CCTV references do not fetch or play footage.
    </p>
    {error&&<p role="alert" className="command-room-error"><AlertTriangle size={15}/>{error}</p>}
    {message&&<p role="status" className="command-room-notice"><CheckCircle2 size={15}/>{message}</p>}
    {showForm&&<form className="cr-evidence-form" onSubmit={event=>void submit(event)}>
      <div className="cr-evidence-form-row">
        <label>Evidence type
          <select value={kind} onChange={event=>{setKind(event.target.value as EvidenceKind);setFile(null);}}>
            <option value="photo">Photo (JPEG, PNG, WebP)</option>
            <option value="document">Document (PDF)</option>
            <option value="cctv_reference">CCTV recorder reference</option>
          </select>
        </label>
        <label>Evidence title
          <input required maxLength={160} minLength={3} value={title}
            placeholder="e.g. Entrance camera frame, 19:45"
            onChange={event=>setTitle(event.target.value)}/>
        </label>
      </div>
      <label>Description and custody context
        <textarea required minLength={10} maxLength={2000} rows={3}
          value={description} onChange={event=>setDescription(event.target.value)}
          placeholder="What this record shows, where it came from and who obtained it"/>
      </label>
      {kind==="cctv_reference"?
        <div className="cr-evidence-form-row">
          <label><Video size={14}/> Recorder / camera identifier
            <input required minLength={2} maxLength={130} value={camera}
              placeholder="NVR-01 / Camera 04"
              onChange={event=>setCamera(event.target.value)}/>
          </label>
          <label>Recorded clip identifier
            <input required minLength={3} maxLength={300} value={reference}
              placeholder="Clip number, recorder channel and time range"
              onChange={event=>setReference(event.target.value)}/>
          </label>
          <label>Recording timestamp (Ghana time)
            <input type="datetime-local" required value={recordedAt}
              onChange={event=>setRecordedAt(event.target.value)}/>
          </label>
        </div>
      :<label className="cr-evidence-file">Private attachment
        <input type="file" ref={fileRef} required accept={kind==="document"?".pdf,application/pdf":".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp"}
          onChange={event=>setFile(event.target.files?.[0]||null)}/>
        {file&&<small>{file.name} · {(file.size/1024).toFixed(1)} KB · Uploaded data is never served publicly</small>}
      </label>}
      <div className="cr-evidence-form-footer">
        <button type="button" onClick={()=>{setShowForm(false);resetForm();}} disabled={submitting}>Cancel</button>
        <button type="submit" disabled={submitting||title.trim().length<3||description.trim().length<10}>
          {submitting?"Saving evidence…":"Record evidence"} <UploadCloud size={14}/>
        </button>
      </div>
    </form>}
    {loading?<p className="cr-evidence-empty">Loading private evidence records…</p>:
      !items.length?<p className="cr-evidence-empty">No evidence recorded for this case. Add a secure attachment or CCTV reference above.</p>:
      <div className="cr-evidence-list">{items.map(item=><article key={item.id} className="cr-evidence-card">
        <div className="cr-evidence-card-heading">
          <span className="cr-evidence-kind">
            {item.kind==="photo"?<Camera size={16}/>:item.kind==="document"?<FileText size={16}/>:<Video size={16}/>}
            {kindLabel(item.kind)}
          </span>
          <span className={`cr-evidence-status ${item.status}`}>
            {item.status==="pending"?"Awaiting review":
             item.status==="verified"?(item.kind==="cctv_reference"?"Reference reviewed":"Independently verified"):"Rejected — retained"}
          </span>
        </div>
        <strong>{item.title}</strong>
        <p>{item.description}</p>
        <small>Submitted {date(item.submitted_at)} by {item.submitted_by}</small>
        {item.has_attachment?
          <div className="cr-evidence-details">
            <span><HardDriveDownload size={13}/> {item.original_filename} · {(item.byte_size/1024).toFixed(1)} KB</span>
            <span className="cr-evidence-sha">SHA-256: <code>{item.sha256}</code></span>
            <span className={item.scan_status==="clean"?"cr-evidence-scan-clean":"cr-evidence-quarantine"}>
              {item.scan_status==="clean"?
                "Scanner reported clean; file integrity will be checked again at download.":
                item.scan_status==="infected"?"Malware detected — download prohibited.":
                item.scan_status==="error"?"Scan unavailable or failed — file quarantined.":
                "Not yet scanned — file quarantined."}
            </span>
            {item.scan_status==="clean"?
              <a href={root+`evidence/${item.id}/download/`}>
                <Download size={14}/> Protected download
              </a>:
              <small>Download and positive verification unavailable until a successful scan.</small>}
          </div>:
          <div className="cr-evidence-details">
            <span>Recorder/camera: <strong>{item.source_camera}</strong></span>
            <span>Clip reference: <strong>{item.source_reference}</strong></span>
            <span>Recorded {date(item.recorded_at)}</span>
            <span className="cr-evidence-cctv-note">Recorder reference only; no video was uploaded or retrieved.</span>
          </div>}
        {(item.legal_hold||item.retention_review_on)&&<div className="cr-evidence-custody-state">
          {item.legal_hold&&<span><FileLock2 size={14}/> Legal hold by {item.legal_hold_by} since {date(item.legal_hold_at)}</span>}
          {item.retention_review_on&&<span>Retention review due {item.retention_review_on} (no automatic deletion)</span>}
        </div>}
        {item.retention_last_reviewed_at&&<div className="cr-evidence-review-result">
          <ClipboardCheck size={15}/>
          <div><strong>Last manual custody review · {item.retention_last_reviewed_by} · {date(item.retention_last_reviewed_at)}</strong>
            {item.retention_last_review_note&&<p>{item.retention_last_review_note}</p>}
            <small>Retention review only: no disposal authorization or alteration of a legal hold.</small>
          </div>
        </div>}
        {canManageCustody&&<button type="button" className="cr-evidence-custody-toggle"
          disabled={custodyBusy}
          onClick={()=>{
            setCustodyId(custodyId===item.id?null:item.id);
            setCustodyAction(item.legal_hold?"release_hold":"place_hold");
            setCustodyNote("");setCustodyDate(item.retention_review_on||"");setError("");
          }}>
          <ShieldCheck size={14}/> {custodyId===item.id?"Close custody controls":"Manage legal hold / retention"}
        </button>}
        {custodyId===item.id&&canManageCustody&&<form className="cr-evidence-review-form" onSubmit={event=>void custody(event)}>
          <label>Custody action
            <select value={custodyAction} onChange={event=>{
              const next=event.target.value as typeof custodyAction;
              setCustodyAction(next);
              setCustodyDate(next==="record_retention_review"?"":item.retention_review_on||"");
            }}>
              {!item.legal_hold&&<option value="place_hold">Place legal hold</option>}
              {item.legal_hold&&<option value="release_hold">Release active legal hold</option>}
              <option value="set_retention_review">Set / clear retention review date</option>
              {(item.retention_review_on||item.legal_hold)&&item.submitted_by!==username&&
                <option value="record_retention_review">Record completed manual review (retain evidence)</option>}
            </select>
          </label>
          {(custodyAction==="set_retention_review"||custodyAction==="record_retention_review")&&
            <label>{custodyAction==="record_retention_review"?
              "Required: next future review date (evidence is retained)":
              "Future review date (blank clears the reminder only)"}
              <input type="date" required={custodyAction==="record_retention_review"}
                value={custodyDate} onChange={event=>setCustodyDate(event.target.value)}/>
            </label>}
          {custodyAction==="record_retention_review"&&
            <p className="cr-evidence-manual-review-help">
              This records an independent Head Office custody review only. It does not verify the file,
              authorize deletion, release a legal hold or certify legal compliance.
            </p>}
          <label>Recorded Head Office reason
            <textarea rows={3} required minLength={10} maxLength={1000}
              value={custodyNote} onChange={event=>setCustodyNote(event.target.value)}
              placeholder={custodyAction==="record_retention_review"?
                "Document the inspection and why the evidence must remain preserved":
                "Explain the hold, release or retention-review change"}/>
          </label>
          <div><button type="button" disabled={custodyBusy} onClick={()=>setCustodyId(null)}>Cancel</button>
            <button type="submit" disabled={custodyBusy||custodyNote.trim().length<10||
              (custodyAction==="record_retention_review"&&!custodyDate)}>
              {custodyBusy?"Recording…":custodyAction==="record_retention_review"?
                "Record review and retain evidence":"Confirm custody update"}
            </button></div>
        </form>}
        {item.reviewed_at&&<div className="cr-evidence-review-result">
          {item.status==="verified"?<CheckCircle2 size={15}/>:<ShieldX size={15}/>}
          <div><strong>{item.status==="verified"?(item.kind==="cctv_reference"?"CCTV reference metadata reviewed":"Independent verification"):"Independent rejection"} · {item.reviewed_by} · {date(item.reviewed_at)}</strong>
            <p>{item.review_note}</p></div>
        </div>}
        {item.status==="pending"&&username&&item.submitted_by!==username&&
          <div className="cr-evidence-review-actions">
            <button type="button" disabled={reviewBusy} onClick={()=>{
              setReviewId(reviewId===item.id?null:item.id);setReviewNote("");
              setDecision(item.has_attachment&&item.scan_status!=="clean"?"rejected":"verified");setError("");
            }}><ClipboardCheck size={14}/> Independent review</button>
          </div>}
        {item.status==="pending"&&item.submitted_by===username&&
          <small className="cr-evidence-self-review">A different authorized reviewer must verify or reject this record.</small>}
        {reviewId===item.id&&<form className="cr-evidence-review-form" onSubmit={event=>void review(event)}>
          <label>Verification decision
            <select value={decision} onChange={event=>setDecision(event.target.value as "verified"|"rejected")}>
              <option value="verified" disabled={item.has_attachment&&item.scan_status!=="clean"}>
                Verified — independently inspected
              </option>
              <option value="rejected">Rejected — unreliable or insufficient</option>
            </select>
          </label>
          <label>Independent review note
            <textarea required minLength={10} maxLength={1000} rows={3}
              value={reviewNote} onChange={event=>setReviewNote(event.target.value)}
              placeholder="Document what you examined and the grounds for your decision"/>
          </label>
          <div><button type="button" disabled={reviewBusy} onClick={()=>setReviewId(null)}>Cancel</button>
            <button type="submit" disabled={reviewBusy||reviewNote.trim().length<10}>
              {reviewBusy?"Recording decision…":"Confirm review"}
            </button></div>
        </form>}
      </article>)}</div>}
    <small className="cr-evidence-footer">No evidence deletion occurs from retention dates or legal-hold release. Head Office custody changes are audited. Scanning/quarantine is required before file access; an antivirus verdict is not forensic certification. Encrypted off-server evidence backups are not yet configured.</small>
  </section>;
}
