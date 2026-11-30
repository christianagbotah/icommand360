"use client";
import {useCallback,useEffect,useRef,useState} from "react";
import {AlertTriangle,CalendarCheck,RefreshCw} from "lucide-react";
import {OfflineDutyReview} from "./OfflineDutyQueue";
import AttendanceReviewInbox from "./AttendanceReviewInbox";
import StaffingPlanner from "./StaffingPlanner";

type State="all"|"unconfirmed_check_in"|"overdue_check_out";
type Window="7d"|"30d";
type RecordItem={
  assignment_id:number;branch_name:string;site_name:string;officer_name:string;
  shift_starts_at:string;shift_ends_at:string;attendance:string;
  check_in:string|null;check_out:string|null;exception_type:Exclude<State,"all">;
  pending_correction:boolean;
};
type Summary=Record<State,number>;
type Quality={scheduled_duties:number;recorded_check_in:number;recorded_complete:number;recorded_absent:number;recorded_completeness_pct:number|null;independently_verified_presence:null;verification_status:"not_measured"};
type BranchQuality=Quality&{"shift__organisation_id":number;"shift__branch_id":number|null;"shift__branch__name":string|null};
type ResponseBody={results:RecordItem[];summary:Summary;total:number;has_more:boolean;quality:Quality;branch_quality:BranchQuality[];branch_quality_total:number};
const pageSize=25;
const labels:Record<State,string>={
  all:"All exceptions",unconfirmed_check_in:"No confirmed check-in",
  overdue_check_out:"Check-out overdue"
};
const emptySummary=():Summary=>({all:0,unconfirmed_check_in:0,overdue_check_out:0});
function time(v:string|null){return v?new Date(v).toLocaleString("en-GH",{timeZone:"Africa/Accra",dateStyle:"medium",timeStyle:"short"}):"—";}

export default function AttendanceCoverage({organisation,branch}:{
  organisation:number|null;branch:number|null;
}){
  const [status,setStatus]=useState<State>("all"),[window,setWindow]=useState<Window>("7d");
  const [offset,setOffset]=useState(0),[items,setItems]=useState<RecordItem[]>([]);
  const [summary,setSummary]=useState<Summary>(emptySummary);
  const [total,setTotal]=useState(0),[more,setMore]=useState(false);
  const [quality,setQuality]=useState<Quality|null>(null),[branchQuality,setBranchQuality]=useState<BranchQuality[]>([]),[branchTotal,setBranchTotal]=useState(0);
  const [loading,setLoading]=useState(true),[error,setError]=useState("");
  const generation=useRef(0);
  const reload=useCallback(async()=>{
    const current=++generation.current;
    setLoading(true);setError("");setItems([]);setQuality(null);setBranchQuality([]);setBranchTotal(0);
    const query=new URLSearchParams({status,window,offset:String(offset),limit:String(pageSize)});
    if(organisation!==null)query.set("organisation",String(organisation));
    if(branch!==null)query.set("branch",String(branch));
    try{
      const res=await fetch("/api/v1/attendance/coverage/?"+query.toString(),{
        credentials:"same-origin",cache:"no-store"
      });
      const payload=await res.json() as ResponseBody&{detail?:string};
      if(!res.ok)throw new Error(payload.detail||"Attendance exception monitoring unavailable.");
      if(current!==generation.current)return;
      if(offset>=payload.total&&offset>0){setOffset(Math.max(0,offset-pageSize));return}
      setItems(payload.results);setSummary(payload.summary);
      setTotal(payload.total);setMore(payload.has_more);setQuality(payload.quality);setBranchQuality(payload.branch_quality);setBranchTotal(payload.branch_quality_total);
    }catch(e){
      if(current!==generation.current)return;
      setSummary(emptySummary());setTotal(0);setMore(false);
      setError(e instanceof Error?e.message:"Attendance exception monitoring unavailable.");
    }finally{if(current===generation.current)setLoading(false)}
  },[organisation,branch,offset,status,window]);
  useEffect(()=>{void reload();return()=>{generation.current++}},[reload]);
  useEffect(()=>{setOffset(0)},[organisation,branch]);
  return <section className="attendance-watchlist" aria-label="Shift timestamp exception watchlist">
    <header className="attendance-corrections-header">
      <div><h3><CalendarCheck size={20}/>Shift attendance watchlist</h3>
        <p>Review missing duty timestamps in your authorized branches.
          These observations are not verified absence or proof of presence.</p></div>
      <button type="button" className="secondary" onClick={()=>void reload()} disabled={loading}>
        <RefreshCw size={16}/> Refresh
      </button>
    </header>
    <StaffingPlanner key={"staffing:"+String(organisation)+":"+String(branch)} organisation={organisation} branch={branch}/>
    <AttendanceReviewInbox key={"reminders:"+String(organisation)+":"+String(branch)} organisation={organisation} branch={branch}/>
    <OfflineDutyReview key={"receipts:"+String(organisation)+":"+String(branch)} organisation={organisation} branch={branch}/>
    <p className="attendance-corrections-disclaimer">
      No recorded check-in after the shift ends is <strong>unconfirmed</strong>, not an absence finding.
      Missing check-out is highlighted only 12 hours after duty ends.
      This watchlist is read-only and never changes payroll or disciplinary records.
    </p>
    {quality&&<section aria-label="Recorded duty coverage quality" className="handover-start panel">
      <div className="handover-section-head"><div><h4>Recorded duty coverage</h4><p>Ended scheduled duty assignments in the selected period, before exception filtering.</p></div></div>
      <div className="handover-form-grid">
        <div><small>Scheduled duties</small><h3>{quality.scheduled_duties.toLocaleString("en-GH")}</h3></div>
        <div><small>Recorded check-ins</small><h3>{quality.recorded_check_in.toLocaleString("en-GH")}</h3></div>
        <div><small>Complete recorded timestamps</small><h3>{quality.recorded_complete.toLocaleString("en-GH")}</h3></div>
        <div><small>Record completeness</small><h3>{quality.recorded_completeness_pct===null?"—":quality.recorded_completeness_pct.toFixed(1)+"%"}</h3></div>
      </div>
      <p>Recorded absent: {quality.recorded_absent.toLocaleString("en-GH")}. Independently verified physical presence: <strong>Not measured</strong>.</p>
      {branchQuality.length>1&&<div className="command-inbox-list">{branchQuality.map(b=><article key={String(b.shift__organisation_id)+":"+String(b.shift__branch_id)}>
        <div><strong>{b.shift__branch__name||"Head office"}</strong><p>{b.recorded_complete} complete / {b.scheduled_duties} ended duties · {b.recorded_check_in} check-ins · {b.recorded_absent} recorded absent</p></div>
        <span>{b.recorded_completeness_pct===null?"—":b.recorded_completeness_pct.toFixed(1)+"%"}</span>
      </article>)}</div>}
      {branchTotal>100&&<small>First 100 branch groups shown; consolidated totals include all authorized groups.</small>}
      <small>Completeness measures timestamp records, not staffing adequacy, physical attendance, contractual SLA or payroll eligibility.</small>
    </section>}
    <div className="attendance-corrections-summary">
      {(["all","unconfirmed_check_in","overdue_check_out"] as State[]).map(value=>
        <button key={value} type="button" aria-pressed={status===value}
          disabled={loading} onClick={()=>{setStatus(value);setOffset(0)}}>
          <strong>{summary[value].toLocaleString("en-GH")}</strong><span>{labels[value]}</span>
        </button>
      )}
    </div>
    <div className="attendance-watchlist-controls">
      <label>Review period <select value={window} onChange={e=>{
        setWindow(e.target.value as Window);setOffset(0);
      }}><option value="7d">Past 7 days</option><option value="30d">Past 30 days</option></select></label>
      <small>As of latest refresh · {total.toLocaleString("en-GH")} scoped exceptions</small>
    </div>
    {error&&<p role="alert" className="attendance-corrections-error"><AlertTriangle size={16}/>{error}</p>}
    {loading&&<p role="status">Checking authorized shift records…</p>}
    {!loading&&!error&&items.length===0&&<p>No matching recorded-timestamp exceptions.</p>}
    {!loading&&items.map(item=><article key={item.assignment_id} className="attendance-corrections-case">
      <div className="attendance-corrections-case-head">
        <div><strong>{item.officer_name} · {item.site_name}</strong>
          <small>{item.branch_name} · {time(item.shift_starts_at)} – {time(item.shift_ends_at)}</small></div>
        <span className="attendance-corrections-status status-pending">{labels[item.exception_type]}</span>
      </div>
      <p>Recorded attendance: <strong>{item.attendance}</strong>
        {" · "}Check-in: {time(item.check_in)} · Check-out: {time(item.check_out)}</p>
      {item.pending_correction&&<small>A correction request is pending independent review.</small>}
    </article>)}
    {!loading&&!error&&total>0&&<nav className="attendance-corrections-pages" aria-label="Shift exception pages">
      <span>Showing {offset+1}–{offset+items.length} of {total.toLocaleString("en-GH")}</span>
      <div className="attendance-corrections-actions">
        <button className="secondary" type="button" disabled={offset===0}
          onClick={()=>setOffset(v=>Math.max(0,v-pageSize))}>Previous</button>
        <button className="secondary" type="button" disabled={!more}
          onClick={()=>setOffset(v=>v+pageSize)}>Next</button>
      </div>
    </nav>}
  </section>;
}
