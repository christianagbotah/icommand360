"use client";

import {useCallback,useEffect,useRef,useState} from "react";
import {AlertTriangle,CalendarClock,ChevronLeft,ChevronRight,FileLock2,RefreshCw,ShieldCheck} from "lucide-react";
import ControlRoomEvidence from "./ControlRoomEvidence";

type View="due"|"next30"|"held"|"all";
type Entry={
  id:number;case_id:number;reference:string;branch_name:string;title:string;
  kind:"photo"|"document"|"cctv_reference";review_on:string|null;
  days_until_review:number|null;
  state:"overdue"|"due_today"|"upcoming"|"scheduled"|"hold_without_date";
  legal_hold:boolean;review_status:"pending"|"verified"|"rejected";last_reviewed_at:string|null;
};
type Queue={
  as_of:string;view:View;page:number;limit:number;total:number;next_page:number|null;
  counts:{due:number;next30:number;held:number;held_without_date:number};
  results:Entry[];notice:string;
};
const labels:Record<View,string>={
  due:"Due and overdue",next30:"Next 30 days",held:"Legal holds",all:"All scheduled",
};

function readableDay(value:string|null){
  if(!value)return "No review date assigned";
  return new Date(value+"T00:00:00Z").toLocaleDateString("en-GH",{timeZone:"Africa/Accra",day:"numeric",month:"short",year:"numeric"});
}

export default function RetentionReviewQueue({orgId,branchId}:{
  orgId:number;branchId:number|null;
}){
  const [allowed,setAllowed]=useState(false);
  const [view,setView]=useState<View>("due");
  const [page,setPage]=useState(1);
  const [queue,setQueue]=useState<Queue|null>(null);
  const [busy,setBusy]=useState(true);
  const [error,setError]=useState("");
  const [expandedEvidenceId,setExpandedEvidenceId]=useState<number|null>(null);
  const activeRequest=useRef(0);

  useEffect(()=>{
    let cancelled=false;
    setAllowed(false);setQueue(null);setExpandedEvidenceId(null);setPage(1);
    void fetch("/api/v1/me/",{credentials:"same-origin",cache:"no-store"}).then(async res=>{
      if(!res.ok)throw new Error("Account permissions unavailable");
      return res.json();
    }).then(data=>{
      const grants=Array.isArray(data.grants)?data.grants:[];
      if(!cancelled)setAllowed(Boolean(data.is_superuser)||grants.some((grant:{
        organisation_id:number;role:string;branch_id:number|null;
        region_id:number|null;client_id:number|null;site_id:number|null;
      })=>grant.organisation_id===orgId&&["admin","executive"].includes(grant.role)&&
        grant.branch_id===null&&grant.region_id===null&&grant.client_id===null&&grant.site_id===null));
    }).catch(()=>{if(!cancelled)setAllowed(false)});
    return ()=>{cancelled=true;activeRequest.current+=1};
  },[orgId]);

  const refresh=useCallback(async(quiet=false)=>{
    if(!allowed)return;
    const seq=++activeRequest.current;
    if(!quiet)setBusy(true);
    const params=new URLSearchParams({organisation:String(orgId),view,page:String(page)});
    if(branchId!==null)params.set("branch",String(branchId));
    try{
      const result=await fetch("/api/v1/control-room/evidence/retention-reviews/?"+params,{
        credentials:"same-origin",cache:"no-store",
      });
      const data=await result.json() as Queue&{detail?:string};
      if(!result.ok)throw new Error(data.detail||"Cannot load retention review queue.");
      if(seq===activeRequest.current){setQueue(data);setError("");}
    }catch(e){
      if(seq===activeRequest.current)setError(e instanceof Error?e.message:"Review queue unavailable.");
    }finally{
      if(seq===activeRequest.current&&!quiet)setBusy(false);
    }
  },[orgId,branchId,view,page,allowed]);

  useEffect(()=>{void refresh();return ()=>{activeRequest.current+=1}},[refresh]);
  useEffect(()=>{
    if(!allowed)return;
    const timer=setInterval(()=>{
      if(document.visibilityState==="visible")void refresh(true);
    },60000);
    return ()=>clearInterval(timer);
  },[allowed,refresh]);

  if(!allowed)return null;
  return <section className="cr-retention-board" aria-label="Evidence custody review inbox">
    <header className="cr-retention-header">
      <div>
        <h3><CalendarClock size={18}/> Evidence retention reviews</h3>
        <p>Head Office custody schedule across {branchId===null?"all branches":"the selected branch"}.
          A review date is not a destruction or automatic release instruction.</p>
      </div>
      <button type="button" aria-label="Refresh custody reviews" disabled={busy}
        onClick={()=>void refresh()}><RefreshCw size={16}/></button>
    </header>
    {queue&&<div className="cr-retention-metrics" aria-label="Review totals">
      <div><span>Due or overdue</span><strong>{queue.counts.due}</strong></div>
      <div><span>Next 30 days</span><strong>{queue.counts.next30}</strong></div>
      <div><span>Under legal hold</span><strong>{queue.counts.held}</strong></div>
      <div><span>Held · no date</span><strong>{queue.counts.held_without_date}</strong></div>
    </div>}
    <div className="cr-retention-tabs" aria-label="Review filters">
      {(Object.keys(labels) as View[]).map(item=><button key={item} type="button"
        aria-pressed={view===item} onClick={()=>{setQueue(null);setBusy(true);setView(item);setPage(1);setExpandedEvidenceId(null)}}>
        {labels[item]}</button>)}
    </div>
    {error&&<p role="alert" className="command-room-error"><AlertTriangle size={15}/>{error}</p>}
    {busy?<p className="cr-retention-empty">Loading protected retention review records…</p>:
      !queue?.results.length?<p className="cr-retention-empty">No evidence items match this review category.</p>:
      <div className="cr-retention-list">
        {queue.results.map(item=><article className="cr-retention-item" key={item.id}>
          <div className="cr-retention-item-top">
            <div>
              <strong>{item.title}</strong>
              <p>{item.reference} · {item.branch_name} · {item.kind.replaceAll("_"," ")}</p>
              <small>Next review {readableDay(item.review_on)} · {item.review_status.replaceAll("_"," ")}</small>
              {item.last_reviewed_at&&<small>Previous custody review {new Date(item.last_reviewed_at).toLocaleString("en-GH",{timeZone:"Africa/Accra",dateStyle:"medium",timeStyle:"short"})}</small>}
            </div>
            <div className="cr-retention-states">
              {item.legal_hold&&<span className="held"><FileLock2 size={13}/> Legal hold</span>}
              <span className={item.state==="overdue"||item.state==="due_today"?"due":"scheduled"}>
                {item.state==="overdue"?`${Math.abs(item.days_until_review??0)} days overdue`:
                  item.state==="due_today"?"Due today":item.state==="hold_without_date"?"No date set":
                  `In ${item.days_until_review} days`}
              </span>
            </div>
          </div>
          <button type="button" className="cr-retention-open"
            aria-expanded={expandedEvidenceId===item.id}
            onClick={()=>setExpandedEvidenceId(expandedEvidenceId===item.id?null:item.id)}>
            <ShieldCheck size={15}/> {expandedEvidenceId===item.id?"Close case evidence":"Review case evidence"}
          </button>
          {expandedEvidenceId===item.id&&<ControlRoomEvidence caseId={item.case_id}
            orgId={orgId} onCustodyChanged={()=>void refresh(true)}/>}
        </article>)}
      </div>}
    {queue&&queue.total>queue.limit&&<div className="cr-retention-pagination">
      <span>Page {page} · {queue.total} matching records · {queue.limit} per page</span>
      <div>
        <button type="button" disabled={busy||page===1} onClick={()=>{setQueue(null);setBusy(true);setPage(p=>p-1)}}>
          <ChevronLeft size={15}/> Previous</button>
        <button type="button" disabled={busy||!queue.next_page} onClick={()=>{setQueue(null);setBusy(true);setPage(p=>p+1)}}>
          Next <ChevronRight size={15}/></button>
      </div>
    </div>}
    <p className="cr-retention-footnote">Internal, read-only review reminders. Records remain preserved,
      including overdue items and legal holds. This view does not notify anyone outside the portal,
      connect to CCTV equipment, authorize deletion, or certify evidence retention compliance.</p>
  </section>;
}
