"use client";
import {useEffect,useRef,useState} from "react";
import {useConfirmAction} from "./ConfirmationProvider";
import {formatMoney} from "../lib/ghanaFormat";
type Candidate={id:number;officer:string;branch:string;duty:string};
type Proposal={id:number;correction:number;officer:string;branch:string;period:string;direction:string;amount:string;currency:string;reason:string;state:string;hr_note:string;finance_note:string;source_attendance:{original:[string,string|null,string|null];corrected:[string,string|null,string|null]};source_payroll:{run:number;payslip:number;net_pay:string};can_review:boolean;posted:boolean};
type Result={results:Proposal[];total:number;candidates:Candidate[];candidate_total:number;notice:string};
const root="/api/v1/payroll/adjustment-proposals/";
const states:Record<string,string>={pending_hr:"Awaiting HR review",pending_finance:"Awaiting HQ finance",reviewed:"Reviewed · not posted",rejected:"Rejected"};
class ApiError extends Error{constructor(message:string,public status:number){super(message);}}
async function api<T>(url:string,body?:object):Promise<T>{
 const token=decodeURIComponent((document.cookie.match(/(?:^|; )csrftoken=([^;]*)/)||[])[1]||"");
 const response=await fetch(url,{cache:"no-store",credentials:"same-origin",...(body?{method:"POST",headers:{"Content-Type":"application/json","X-CSRFToken":token},body:JSON.stringify(body)}:{})});
 const result=await response.json();
 if(!response.ok)throw new ApiError(typeof result.detail==="string"?result.detail:Object.entries(result).map(([k,v])=>k+": "+String(v)).join(" · "),response.status);
 return result as T;
}
export default function PayrollAdjustmentProposals(props:{orgId:number;branchId:number|null}){
 return <Scoped key={props.orgId+":"+String(props.branchId)} {...props}/>;
}
function Scoped({orgId,branchId}:{orgId:number;branchId:number|null}){
 const confirm=useConfirmAction();
 const [open,setOpen]=useState(false),[data,setData]=useState<Result|null>(null),[loading,setLoading]=useState(false),[error,setError]=useState(""),[notice,setNotice]=useState(""),[page,setPage]=useState(1),[candidatePage,setCandidatePage]=useState(1),[revision,setRevision]=useState(0);
 const [correction,setCorrection]=useState(""),[direction,setDirection]=useState("no_change"),[amount,setAmount]=useState("0.00"),[reason,setReason]=useState(""),[selected,setSelected]=useState<number|null>(null),[note,setNote]=useState(""),[busy,setBusy]=useState(false);
 const generation=useRef(0),lock=useRef(false),retry=useRef<{key:string;body:string}|null>(null);
 useEffect(()=>{
   const v=++generation.current;setData(null);setError("");setSelected(null);if(!open){setLoading(false);return;}
   setLoading(true);
   const query=new URLSearchParams({organisation:String(orgId),page:String(page),candidate_page:String(candidatePage)});
   if(branchId!==null)query.set("branch",String(branchId));
   api<Result>(root+"?"+query).then(r=>{if(v===generation.current)setData(r);})
    .catch(e=>{if(v===generation.current)setError(e instanceof Error?e.message:"Unable to load proposals.");})
    .finally(()=>{if(v===generation.current)setLoading(false);});
   return()=>{generation.current++;};
 },[orgId,branchId,open,page,candidatePage,revision]);
 async function save(action?:"review"|"reject"){
   if(lock.current)return;lock.current=true;setBusy(true);setError("");setNotice("");
   const v=generation.current;
   try{
     if(!(await confirm({title:action?"Record independent payroll review":"Propose manual payroll adjustment",description:"This records a proposal or internal review only. It does not amend wages, deductions, payroll, bank or mobile money payments. Statutory assessment and separate posting authorization are still required.",confirmLabel:action?"Record decision":"Submit proposal",tone:"caution"}))||v!==generation.current)return;
     if(action){
       if(selected===null||note.trim().length<10)return;
       await api(root+selected+"/decision/",{action,note});
     }else{
       const payload={correction:Number(correction),direction,amount,reason},body=JSON.stringify(payload);
       if(retry.current&&retry.current.body!==body)throw new Error("Retry the unchanged proposal first.");
       const key=retry.current?.key??crypto.randomUUID();retry.current={key,body};
       await api(root,{...payload,submission_id:key});retry.current=null;
     }
     if(v!==generation.current)return;
     setNotice(action?"Decision recorded. No payroll was posted.":"Proposal submitted for independent HR review.");
     if(!action){setCorrection("");setDirection("no_change");setAmount("0.00");setReason("");}
     setNote("");setRevision(x=>x+1);
   }catch(e){
     if(!action&&e instanceof ApiError&&[400,401,403,404,409].includes(e.status))retry.current=null;
     if(v===generation.current)setError(e instanceof Error?e.message:"Request failed.");
   }finally{lock.current=false;setBusy(false);}
 }
 return <section className="handover-start panel" aria-label="Attendance to payroll reconciliation">
   <div className="handover-section-head"><div><h3>Attendance to payroll reconciliation</h3><p>Approved attendance corrections · Separate HR and HQ finance decisions</p></div><button type="button" className="secondary" disabled={busy} aria-expanded={open} onClick={()=>setOpen(v=>!v)}>{open?"Hide adjustment review":"Open adjustment review"}</button></div>
   {open&&<><p className="handover-empty">Manual proposals only. No automatic wage adjustment, payment or statutory calculation.</p>{loading&&<p role="status">Loading review register…</p>}{error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}
   {data&&<><div className="handover-pagination"><strong>{data.total} recorded proposals</strong><button type="button" className="secondary" disabled={busy} onClick={()=>setRevision(v=>v+1)}>Refresh proposals</button></div>
   {data.results.map(item=><article key={item.id} className="handover-case"><div className="handover-case-top"><div><strong>{item.officer} · {item.branch}</strong><p>Correction #{item.correction} · Period {item.period.slice(0,7)}</p></div><span className="handover-state">{states[item.state]??item.state}</span></div><p>{item.direction.replaceAll("_"," ")} · {formatMoney(item.amount,item.currency)} · Not posted</p><p>{item.reason}</p><div className="handover-briefing"><strong>Frozen source</strong><p>Attendance: {item.source_attendance.original[0]} → {item.source_attendance.corrected[0]} · Draft net pay {formatMoney(item.source_payroll.net_pay,item.currency)} · Payslip #{item.source_payroll.payslip}</p></div>{item.hr_note&&<p>HR: {item.hr_note}</p>}{item.finance_note&&<p>Finance: {item.finance_note}</p>}
   {item.can_review&&<button type="button" className="secondary" disabled={busy} onClick={()=>{setSelected(item.id);setNote("");}}>Review proposal #{item.id}</button>}
   {selected===item.id&&<div className="handover-decision"><label>Independent rationale<textarea maxLength={700} value={note} disabled={busy} onChange={e=>setNote(e.target.value)}/></label><div><button type="button" className="secondary" disabled={busy||note.trim().length<10} onClick={()=>void save("reject")}>Reject</button><button type="button" className="primary" disabled={busy||note.trim().length<10} onClick={()=>void save("review")}>Record review</button></div></div>}</article>)}
   <div className="handover-pagination"><span>Proposal page {page}</span><div><button type="button" className="secondary" disabled={busy||page<=1} onClick={()=>setPage(v=>v-1)}>Previous</button><button type="button" className="secondary" disabled={busy||page*25>=data.total} onClick={()=>setPage(v=>v+1)}>Next</button></div></div>
   {data.candidate_total>0&&<><h4>Prepare an independent HR proposal</h4><p>Only ended duties with approved corrections are listed. A matching draft payslip and unchanged source are required at submission.</p>
   <form className="handover-form-grid" onSubmit={e=>{e.preventDefault();void save();}}>
   <label>Attendance correction<select required value={correction} disabled={busy||!!retry.current} onChange={e=>setCorrection(e.target.value)}><option value="">Choose correction</option>{data.candidates.map(c=><option key={c.id} value={c.id}>#{c.id} · {c.officer} · {c.branch} · {new Date(c.duty).toLocaleDateString("en-GH",{timeZone:"Africa/Accra"})}</option>)}</select></label>
   <label>Proposal direction<select value={direction} disabled={busy||!!retry.current} onChange={e=>{setDirection(e.target.value);setAmount(e.target.value==="no_change"?"0.00":"");}}><option value="no_change">No change</option><option value="increase">Proposed increase</option><option value="decrease">Proposed decrease</option></select></label>
   <label>Proposed amount (₵)<input required value={amount} inputMode="decimal" pattern="[0-9]+([.][0-9]{1,2})?" maxLength={14} disabled={busy||!!retry.current||direction==="no_change"} onChange={e=>setAmount(e.target.value)}/></label>
   <label>Rationale<textarea required minLength={10} maxLength={700} value={reason} disabled={busy||!!retry.current} onChange={e=>setReason(e.target.value)}/></label>
   <button type="submit" className="primary" disabled={busy||!correction||reason.trim().length<10}>{retry.current?"Retry unchanged proposal":"Submit for HR review"}</button>
   </form><div className="handover-pagination"><span>Correction page {candidatePage} · {data.candidate_total} candidates</span><div><button className="secondary" type="button" disabled={busy||!!retry.current||candidatePage<=1} onClick={()=>{setCorrection("");setCandidatePage(v=>v-1);}}>Previous corrections</button><button className="secondary" type="button" disabled={busy||!!retry.current||candidatePage*50>=data.candidate_total} onClick={()=>{setCorrection("");setCandidatePage(v=>v+1);}}>Next corrections</button></div></div></>}
   </>}</>}
 </section>;
}
