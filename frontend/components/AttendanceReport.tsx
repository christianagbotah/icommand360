"use client";
import {useCallback,useEffect,useRef,useState} from "react";
import {CalendarRange,RefreshCw,ShieldAlert} from "lucide-react";

type Window="7d"|"30d";
type Status="completed"|"checked_in"|"awaiting_check_in"|"ended_unconfirmed"|
  "overdue_check_out"|"recorded_absent"|"requires_review";
type Totals=Record<Status|"total"|"needs_followup",number>;
type BranchRow=Totals&{branch:number|null;branch_name:string};
type SiteRow=Totals&{site:number;site_name:string;branch:number|null;branch_name:string};
type Report={
  as_of:string;window:Window;summary:Totals;branches:BranchRow[];branches_total:number;
  branches_truncated:boolean;sites:SiteRow[];sites_total:number;site_has_more:boolean;
};
const pageSize=20;
const categories:{key:Status;label:string;note:string}[]=[
  {key:"completed",label:"Check-out recorded",note:"Check-in and check-out both saved"},
  {key:"checked_in",label:"Checked in",note:"Check-out window has not expired"},
  {key:"awaiting_check_in",label:"Awaiting check-in",note:"Scheduled shift not yet ended"},
  {key:"ended_unconfirmed",label:"No check-in recorded",note:"Duty ended; needs follow-up"},
  {key:"overdue_check_out",label:"Overdue check-out",note:"More than 12 hours after duty end"},
  {key:"recorded_absent",label:"Marked absent",note:"Recorded status, not independently proven"},
  {key:"requires_review",label:"Inconsistent records",note:"Stored timestamps need manual review"},
];
const emptyTotals=():Totals=>({
  total:0,completed:0,checked_in:0,awaiting_check_in:0,
  ended_unconfirmed:0,overdue_check_out:0,recorded_absent:0,requires_review:0,needs_followup:0
});
const count=(n:number)=>n.toLocaleString("en-GH");
function Table({rows,title}:{rows:(BranchRow|SiteRow)[];title:string}){
  return <div className="attendance-report-table-wrap">
    <h4>{title}</h4>
    <div className="attendance-report-table-scroller">
      <table className="attendance-report-table">
        <thead><tr><th scope="col">Operating unit</th><th scope="col">Duties</th>
          <th scope="col">Check-outs recorded</th><th scope="col">Unconfirmed check-in</th>
          <th scope="col">Overdue check-out</th><th scope="col">Needs follow-up</th></tr></thead>
        <tbody>{rows.map(row=><tr key={"site" in row?"site-"+row.site:"branch-"+row.branch}>
          <th scope="row"><strong>{"site" in row?row.site_name:row.branch_name}</strong>
            {"site" in row&&<small>{row.branch_name}</small>}</th>
          <td>{count(row.total)}</td><td>{count(row.completed)}</td>
          <td>{count(row.ended_unconfirmed)}</td><td>{count(row.overdue_check_out)}</td>
          <td><strong>{count(row.needs_followup)}</strong></td>
        </tr>)}</tbody>
      </table>
    </div>
    {rows.length===0&&<p>No scheduled duties in the selected reporting period.</p>}
  </div>;
}

export default function AttendanceReport({organisation,branch}:{
  organisation:number|null;branch:number|null;
}){
  const [window,setWindow]=useState<Window>("7d");
  const [offset,setOffset]=useState(0);
  const [report,setReport]=useState<Report|null>(null);
  const [loading,setLoading]=useState(true),[error,setError]=useState("");
  const generation=useRef(0);
  const reload=useCallback(async()=>{
    const current=++generation.current;
    setLoading(true);setError("");
    const query=new URLSearchParams({window,site_limit:String(pageSize),site_offset:String(offset)});
    if(organisation!==null)query.set("organisation",String(organisation));
    if(branch!==null)query.set("branch",String(branch));
    try{
      const res=await fetch("/api/v1/attendance/report/?"+query.toString(),{
        cache:"no-store",credentials:"same-origin"
      });
      const json=await res.json() as Report&{detail?:string};
      if(!res.ok)throw new Error(json.detail||"Duty coverage report unavailable.");
      if(current!==generation.current)return;
      if(offset>=json.sites_total&&offset>0){setOffset(Math.max(0,offset-pageSize));return}
      setReport(json);
    }catch(e){
      if(current!==generation.current)return;
      setReport(null);
      setError(e instanceof Error?e.message:"Duty coverage report unavailable.");
    }finally{if(current===generation.current)setLoading(false)}
  },[organisation,branch,window,offset]);
  useEffect(()=>{void reload();return()=>{generation.current++}},[reload]);
  useEffect(()=>{setOffset(0)},[organisation,branch]);
  const totals=report?.summary??emptyTotals();
  return <section className="attendance-report" aria-label="Branch attendance coverage report">
    <header className="attendance-corrections-header">
      <div><h3><CalendarRange size={20}/>Branch duty coverage report</h3>
        <p>Recorded shift-attendance status across authorized branches and security posts.</p></div>
      <button type="button" className="secondary" disabled={loading} onClick={()=>void reload()}>
        <RefreshCw size={16}/> Refresh
      </button>
    </header>
    <div className="attendance-watchlist-controls">
      <label>Reporting window<select value={window} onChange={e=>{
        setWindow(e.target.value as Window);setOffset(0);
      }}><option value="7d">Past 7 days</option><option value="30d">Past 30 days</option></select></label>
      <small>{report?"Last checked "+new Date(report.as_of).toLocaleString("en-GH",{timeZone:"Africa/Accra"}):"Read-only operational metrics"}</small>
    </div>
    <p className="attendance-corrections-disclaimer">
      These figures summarize <strong>recorded data, not verified physical presence</strong>.
      A missing or recorded check-in alone cannot prove a guard attended or missed a post.
      No automated absence, disciplinary or payroll action is taken.
    </p>
    {error&&<p role="alert" className="attendance-corrections-error"><ShieldAlert size={16}/>{error}</p>}
    {loading&&<p role="status">Calculating authorized duty coverage…</p>}
    {!loading&&!error&&<>
      <div className="attendance-report-summary" aria-label="Attendance classification totals">
        <div><strong>{count(totals.total)}</strong><span>Scheduled duties started</span>
          <small>Includes every recorded category below</small></div>
        {categories.map(({key,label,note})=>
          <div key={key}><strong>{count(totals[key])}</strong>
            <span>{label}</span><small>{note}</small></div>
        )}
      </div>
      <p className="attendance-report-followup">
        <ShieldAlert size={17}/>
        <strong>{count(totals.needs_followup)} records need supervisor follow-up</strong>
        <span>(unconfirmed check-ins, overdue check-outs or inconsistent records)</span>
      </p>
      <Table title="Branch comparison" rows={report?.branches??[]}/>
      {report?.branches_truncated&&<p>Showing the first 50 authorized branches.
        Select a branch in the page scope filter to inspect it individually.</p>}
      <Table title="Security post comparison" rows={report?.sites??[]}/>
      {!!report?.sites_total&&<nav className="attendance-corrections-pages"
        aria-label="Security post coverage pages">
        <span>Sites {offset+1}–{offset+(report.sites?.length??0)} of {count(report.sites_total)}</span>
        <div className="attendance-corrections-actions">
          <button type="button" className="secondary" disabled={offset===0}
            onClick={()=>setOffset(v=>Math.max(0,v-pageSize))}>Previous</button>
          <button type="button" className="secondary" disabled={!report.site_has_more}
            onClick={()=>setOffset(v=>v+pageSize)}>Next</button>
        </div>
      </nav>}
    </>}
  </section>;
}
