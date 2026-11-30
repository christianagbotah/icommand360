"use client";
import {useCallback,useEffect,useRef,useState} from "react";
type Row={id:number;kind:string;target_id:number;officer:string;site:string;branch:string;submitted_at:string;due_at:string;overdue:boolean};
type Summary={corrections_pending:number;corrections_overdue:number;receipts_pending:number;receipts_overdue:number};
type Data={results:Row[];summary:Summary;total:number;page:number;page_size:number;target_minutes:number;notice:string};
const time=(s:string)=>new Date(s).toLocaleString("en-GH",{dateStyle:"medium",timeStyle:"short",timeZone:"Africa/Accra"});
export default function AttendanceReviewInbox({organisation,branch}:{organisation:number|null;branch:number|null}){
  const [kind,setKind]=useState("correction"),[status,setStatus]=useState("overdue"),[page,setPage]=useState(1),[data,setData]=useState<Data|null>(null),[error,setError]=useState("");
  const version=useRef(0);
  const refresh=useCallback(async()=>{
    const seq=++version.current;const q=new URLSearchParams({kind,status,page:String(page)});if(organisation!==null)q.set("organisation",String(organisation));if(branch!==null)q.set("branch",String(branch));
    try{const res=await fetch("/api/v1/attendance/review-inbox/?"+q,{credentials:"same-origin",cache:"no-store"});if(!res.ok)throw new Error("Review inbox unavailable.");const result=await res.json() as Data;if(seq===version.current){if(page>1&&(page-1)*25>=result.total){setPage(Math.max(1,Math.ceil(result.total/25)));return;}setData(result);setError("");}}
    catch(e){if(seq===version.current){setData(null);setError(String(e));}}
  },[organisation,branch,kind,status,page]);
  useEffect(()=>{setData(null);void refresh();const timer=setInterval(()=>{if(document.visibilityState==="visible")void refresh();},60000);return()=>{clearInterval(timer);version.current++;};},[refresh]);
  return <section className="handover-start panel" aria-label="Attendance review reminders">
    <div className="handover-section-head"><div><h4>My attendance review reminders</h4><p>Independent reviews in your selected authorized scope, refreshed every minute while visible.</p></div><button type="button" className="secondary" onClick={()=>void refresh()}>Refresh reminders</button></div>
    {error&&<p role="alert">{error}</p>}{!data&&!error&&<p role="status">Loading review reminders…</p>}
    {data&&<><div className="handover-form-grid"><div><small>Pending corrections</small><h3>{data.summary.corrections_pending}</h3></div><div><small>Overdue corrections</small><h3>{data.summary.corrections_overdue}</h3></div><div><small>Pending delayed reports</small><h3>{data.summary.receipts_pending}</h3></div><div><small>Overdue delayed reports</small><h3>{data.summary.receipts_overdue}</h3></div></div><p>{data.notice}</p></>}
    <div className="handover-form-grid"><label>Review type<select value={kind} onChange={e=>{setKind(e.target.value);setPage(1);}}><option value="correction">Attendance corrections</option><option value="receipt">Delayed duty reports</option></select></label><label>Review status<select value={status} onChange={e=>{setStatus(e.target.value);setPage(1);}}><option value="overdue">Overdue only</option><option value="all">All pending</option></select></label></div>
    {data&&<><p>{data.total} matching reviews · Oldest first · Example internal target {data.target_minutes} minutes</p>{data.results.map(r=><article key={r.id} className="handover-review-note"><strong>{r.officer} · {r.site} · {r.branch}</strong><p>{r.kind==="correction"?"Correction":"Delayed report"} #{r.id} · Record #{r.target_id}</p><p>Submitted {time(r.submitted_at)} · Due {time(r.due_at)}{r.overdue?" · Overdue":""}</p></article>)}
      {!data.results.length&&<p>No matching pending independent reviews.</p>}
      <div className="handover-pagination"><button type="button" className="secondary" disabled={page<=1} onClick={()=>setPage(p=>p-1)}>Previous</button><button type="button" className="secondary" disabled={page*data.page_size>=data.total} onClick={()=>setPage(p=>p+1)}>Next</button></div>
      <small>Record decisions in Attendance corrections or Delayed duty and patrol review. This inbox is read-only; opening it does not acknowledge a report.</small></>}
  </section>;
}
