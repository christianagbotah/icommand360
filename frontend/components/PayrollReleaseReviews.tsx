"use client";
import {useEffect,useRef,useState} from "react";
import {useConfirmAction} from "./ConfirmationProvider";
import {formatMoney} from "../lib/ghanaFormat";
type Snapshot={run:number;period:string;source_status:string;payslip_count:number;basic:string;allowances:string;deductions:string;net_pay:string;currency:string;rows_sha256:string};
type Review={id:number;kind:"payout"|"statutory";channel:string;state:string;snapshot:Snapshot;approval_reference:string;policy_version:string;reason:string;review_note:string;can_review:boolean};
type Run={id:number;period:string;status:string;branch:string};
type Data={results:Review[];total:number;runs:Run[];notice:string};
type Summary={kind:string;channel:string;snapshot:Snapshot;external_payment_sent:false;statutory_return_filed:false;certified:false;notice:string};
const root="/api/v1/payroll/release-reviews/";
class ApiError extends Error{constructor(message:string,public status:number){super(message);}}
async function api<T>(path:string,body?:object):Promise<T>{
 const csrf=decodeURIComponent((document.cookie.match(/(?:^|; )csrftoken=([^;]*)/)||[])[1]||"");
 const r=await fetch(root+path,{cache:"no-store",credentials:"same-origin",...(body?{method:"POST",headers:{"Content-Type":"application/json","X-CSRFToken":csrf},body:JSON.stringify(body)}:{})});
 const d=await r.json();if(!r.ok)throw new ApiError(typeof d.detail==="string"?d.detail:Object.entries(d).map(([k,v])=>k+": "+String(v)).join(" · "),r.status);return d;
}
const initial={run:"",kind:"payout",channel:"bank",approval_reference:"",policy_version:"",reason:""};
export default function PayrollReleaseReviews({orgId,branchId}:{orgId:number;branchId:number|null}){
 const confirm=useConfirmAction();
 const [open,setOpen]=useState(false),[data,setData]=useState<Data|null>(null),[page,setPage]=useState(1),[revision,setRevision]=useState(0),[draft,setDraft]=useState(initial),[busy,setBusy]=useState(false),[error,setError]=useState(""),[notice,setNotice]=useState(""),[selected,setSelected]=useState<number|null>(null),[note,setNote]=useState(""),[summary,setSummary]=useState<Summary|null>(null);
 const generation=useRef(0),lock=useRef(false),retry=useRef<{key:string;body:string}|null>(null);
 useEffect(()=>{const v=++generation.current;setData(null);setSelected(null);setError("");setSummary(null);if(!open)return;
 const q=new URLSearchParams({organisation:String(orgId),page:String(page)});if(branchId!==null)q.set("branch",String(branchId));
 api<Data>("?"+q).then(d=>{if(v===generation.current)setData(d);}).catch(e=>{if(v===generation.current)setError(String(e));});return()=>{generation.current++;};},[orgId,branchId,open,page,revision]);
 const set=(key:keyof typeof initial,value:string)=>setDraft(v=>({...v,[key]:value}));
 async function act(action?:"review"|"reject"|"revoke"){
  if(lock.current||!data)return;lock.current=true;setBusy(true);setError("");setNotice("");setSummary(null);const v=generation.current;
  try{
   if(!(await confirm({title:"Record payroll readiness review",description:"This is an internal review of recorded payroll totals. It does not initiate a bank or mobile money transfer, change wages, calculate statutory deductions or file a return. Provider/advisor authorization and separate execution controls remain required.",confirmLabel:"Record internal readiness",tone:"caution"}))||v!==generation.current)return;
   if(action){if(selected===null)return;await api(selected+"/decision/",{action,note});setNote("");}
   else{const payload={...draft,run:Number(draft.run)},body=JSON.stringify(payload);
     if(retry.current&&retry.current.body!==body)throw new Error("Retry the unchanged submission before editing.");
     const key=retry.current?.key??crypto.randomUUID();retry.current={key,body};
     await api("",{...payload,submission_id:key});retry.current=null;setDraft(initial);}
   if(v===generation.current){setNotice("Internal review recorded. Nothing sent or filed.");setRevision(x=>x+1);}
  }catch(e){if(!action&&e instanceof ApiError&&[400,401,403,404,409].includes(e.status))retry.current=null;if(v===generation.current)setError(String(e));}
  finally{lock.current=false;setBusy(false);}
 }
 async function readSummary(id:number){
  if(lock.current)return;lock.current=true;setBusy(true);setError("");setSummary(null);const v=generation.current;
  try{const result=await api<Summary>(id+"/summary/");if(v===generation.current)setSummary(result);}
  catch(e){if(v===generation.current)setError(String(e));}finally{lock.current=false;setBusy(false);}
 }
 const locked=busy||!!retry.current;
 return <section className="handover-start panel"><h3>Payroll release & statutory readiness</h3><p>HQ finance only. Independent internal review, not a payment or statutory report.</p><button type="button" className="secondary" disabled={busy} aria-expanded={open} onClick={()=>setOpen(v=>!v)}>{open?"Hide readiness register":"Open readiness register"}</button>
 {open&&<>{error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}{!data&&!error&&<p role="status">Loading reviews…</p>}
 {data&&<><p>{data.notice}</p><form className="handover-form-grid" onSubmit={e=>{e.preventDefault();void act();}}><label>Readiness type<select disabled={locked} value={draft.kind} onChange={e=>setDraft(v=>({...v,kind:e.target.value,channel:e.target.value==="payout"?"bank":"none",run:""}))}><option value="payout">Payout readiness</option><option value="statutory">Statutory source readiness</option></select></label><label>Recorded payroll run<select required disabled={locked} value={draft.run} onChange={e=>set("run",e.target.value)}><option value="">Choose eligible payroll</option>{data.runs.filter(r=>draft.kind==="statutory"||r.status==="approved").map(r=><option key={r.id} value={r.id}>{r.period.slice(0,7)} · {r.branch} · {r.status}</option>)}</select></label>
 {draft.kind==="payout"&&<label>Proposed channel<select disabled={locked} value={draft.channel} onChange={e=>set("channel",e.target.value)}><option value="bank">Bank</option><option value="momo">Mobile money</option><option value="mixed">Mixed</option></select></label>}<label>External provider/advisor approval reference<input required minLength={6} maxLength={80} value={draft.approval_reference} disabled={locked} onChange={e=>set("approval_reference",e.target.value)}/></label><label>Approved policy version reference<input required minLength={6} maxLength={80} value={draft.policy_version} disabled={locked} onChange={e=>set("policy_version",e.target.value)}/></label><label>Review rationale<textarea required minLength={10} maxLength={700} value={draft.reason} disabled={locked} onChange={e=>set("reason",e.target.value)}/></label><button type="submit" className="primary" disabled={busy||!draft.run}>{retry.current?"Retry unchanged review":"Submit for independent review"}</button></form>
 {data.results.map(r=><article className="handover-case" key={r.id}><div className="handover-case-top"><strong>{r.kind==="payout"?"Payout readiness":"Statutory source readiness"} · {r.snapshot.period.slice(0,7)}</strong><span className="handover-state">{r.state}</span></div><p>{r.snapshot.payslip_count} payslips · Recorded net {formatMoney(r.snapshot.net_pay,r.snapshot.currency)} · {r.channel} · No external action</p><p>Approval {r.approval_reference} · Policy {r.policy_version}</p><p>{r.reason}</p>{r.review_note&&<p>Review: {r.review_note}</p>}{r.state==="reviewed"&&<button type="button" className="secondary" disabled={busy} onClick={()=>void readSummary(r.id)}>Validate current internal summary</button>}
 {(r.can_review||r.state==="reviewed")&&<button type="button" className="secondary" disabled={busy} onClick={()=>{setSelected(r.id);setNote("");}}>Review decision</button>}{selected===r.id&&<><label>Independent rationale<textarea maxLength={700} value={note} disabled={busy} onChange={e=>setNote(e.target.value)}/></label>{r.can_review&&<><button type="button" className="primary" disabled={busy||note.trim().length<10} onClick={()=>void act("review")}>Record review</button><button type="button" className="secondary" disabled={busy||note.trim().length<10} onClick={()=>void act("reject")}>Reject</button></>}{r.state==="reviewed"&&<button type="button" className="secondary" disabled={busy||note.trim().length<10} onClick={()=>void act("revoke")}>Withdraw review</button>}</>}</article>)}
 {summary&&<section className="handover-briefing" aria-label="Validated internal payroll summary"><h4>Internal draft · {summary.snapshot.period}</h4><p>{summary.notice}</p><div className="handover-form-grid">{([["basic","Basic pay"],["allowances","Allowances"],["deductions","Recorded deductions"],["net_pay","Net pay"]] as const).map(([key,label])=><div key={key}><small>{label}</small><strong>{formatMoney(summary.snapshot[key],summary.snapshot.currency)}</strong></div>)}</div><p>Source fingerprint: <code style={{overflowWrap:"anywhere"}}>{summary.snapshot.rows_sha256}</code></p><button type="button" className="secondary" onClick={()=>setSummary(null)}>Close summary</button></section>}
 <div className="handover-pagination"><button type="button" className="secondary" disabled={busy||page<=1} onClick={()=>setPage(p=>p-1)}>Previous</button><button type="button" className="secondary" disabled={busy||page*25>=data.total} onClick={()=>setPage(p=>p+1)}>Next</button></div></>}</>}
 </section>;
}
