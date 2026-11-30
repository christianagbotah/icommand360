"use client";
import {useEffect,useRef,useState} from "react";
import {formatMoney} from "../lib/ghanaFormat";
import {useConfirmAction} from "./ConfirmationProvider";

type Contract={id:number;number:string;title:string;client:string;branch:string;monthly_value:string;currency:string;scheduled?:boolean};
type Snapshot={billing_month:string;number:string;subtotal:string;tax:string;total:string;currency:string;issued_on:string;due_on:string;contract_number:string;service_start?:string;service_end?:string;service_days?:number;month_days?:number;billing_basis?:string};
type Review={id:number;snapshot:Snapshot;reason:string;state:string;decision_note:string|null;invoice:number|null;can_review:boolean};
type Data={contracts:Contract[];contract_count:number;scheduled_count?:number;results:Review[];total:number;eligible:{allowed:boolean;reason:string|null;preview?:Snapshot;scheduled?:boolean}|null;today:string;notice:string};
const root="/api/v1/receivables/contract-invoice-drafts/";
function previousMonth(){const now=new Date();return new Date(Date.UTC(now.getUTCFullYear(),now.getUTCMonth()-1,1)).toISOString().slice(0,7);}
class ApiError extends Error{constructor(message:string,public status:number){super(message);}}
async function api<T>(path:string,body?:object):Promise<T>{
 const csrf=decodeURIComponent((document.cookie.match(/(?:^|; )csrftoken=([^;]*)/)||[])[1]||"");
 const response=await fetch(path,{cache:"no-store",credentials:"same-origin",...(body?{method:"POST",headers:{"Content-Type":"application/json","X-CSRFToken":csrf},body:JSON.stringify(body)}:{})});
 const d=await response.json();if(!response.ok)throw new ApiError(typeof d.detail==="string"?d.detail:Object.entries(d).map(([key,value])=>key+": "+String(value)).join(" · "),response.status);return d;
}
export default function ContractInvoiceDrafts({orgId,branchId}:{orgId:number;branchId:number|null}){
 const [open,setOpen]=useState(false),[month,setMonth]=useState(previousMonth),[contract,setContract]=useState(""),[query,setQuery]=useState(""),[page,setPage]=useState(1),[data,setData]=useState<Data|null>(null),[refresh,setRefresh]=useState(0);
 const [basis,setBasis]=useState("full_month"),[scheduledOnly,setScheduledOnly]=useState(false);
 const [tax,setTax]=useState(""),[due,setDue]=useState(""),[reason,setReason]=useState(""),[coverage,setCoverage]=useState(false),[review,setReview]=useState<number|null>(null),[note,setNote]=useState(""),[confirmed,setConfirmed]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState(""),[notice,setNotice]=useState("");
 const confirm=useConfirmAction(),generation=useRef(0),lock=useRef(false),retry=useRef<{key:string;body:string}|null>(null);
 useEffect(()=>{const n=++generation.current;setData(null);setReview(null);setError("");setConfirmed(false);
  if(!open)return;
  const q=new URLSearchParams({organisation:String(orgId),month,page:String(page),q:query,scheduled_only:scheduledOnly?"1":"0"});if(branchId!==null)q.set("branch",String(branchId));if(contract)q.set("contract",contract);
  api<Data>(root+"?"+q).then(d=>{if(n===generation.current){setData(d);setDue(v=>v||d.today);}}).catch(e=>{if(n===generation.current)setError(String(e));});
  return()=>{generation.current++;};
 },[open,orgId,branchId,month,contract,query,page,refresh,scheduledOnly]);
 async function submit(action?:"create_draft"|"reject"){
  if(lock.current||!data)return;lock.current=true;setBusy(true);setError("");setNotice("");const n=generation.current;
  try{
   if(!(await confirm({title:action==="create_draft"?"Create reviewed invoice draft":action==="reject"?"Reject billing proposal":"Propose monthly invoice draft",description:"This does not issue a customer invoice, send a message, collect payment or post a journal. Confirm independently that the selected service period was not already billed and that the subtotal and tax basis are correct.",confirmLabel:"Record decision",tone:"caution"}))||n!==generation.current)return;
   if(action){if(review===null||note.trim().length<10||(action==="create_draft"&&!confirmed))return;
    const result=await api<Review>(root+review+"/decision/",{action,note,coverage_confirmed:confirmed});
    if(n===generation.current){setNotice(result.state==="draft_created"?"Draft "+result.snapshot.number+" created; not issued or posted. Refresh the invoice register to view it.":"Billing proposal rejected.");if(result.state==="draft_created"&&scheduledOnly)setContract("");}
   }else{
    const body={contract:Number(contract),month,tax,due_on:due,reason,billing_basis:basis,coverage_confirmed:coverage},serialized=JSON.stringify(body);
    if(retry.current&&retry.current.body!==serialized)throw new Error("Retry the unchanged proposal before editing.");
    const key=retry.current?.key??crypto.randomUUID();retry.current={key,body:serialized};
    await api(root,{...body,submission_id:key});retry.current=null;
    if(n===generation.current){setTax("");setReason("");setCoverage(false);setNotice("Proposal recorded for independent finance review.");}
   }
   if(n===generation.current){setNote("");setConfirmed(false);setRefresh(v=>v+1);}
  }catch(e){if(!action&&e instanceof ApiError&&[400,401,403,404,409].includes(e.status))retry.current=null;if(n===generation.current)setError(String(e));}
  finally{lock.current=false;setBusy(false);}
 }
 const selected=data?.contracts.find(c=>String(c.id)===contract),blocked=busy||!!retry.current;
 return <section className="handover-start panel" aria-label="Monthly contract billing"><h4>Monthly contract invoice drafts</h4><p>Prepare a completed past billing month, including partial service periods for independent review before creating an unissued draft.</p><button className="secondary" type="button" disabled={busy} aria-expanded={open} onClick={()=>setOpen(v=>!v)}>{open?"Hide billing drafts":"Open billing drafts"}</button>
 {open&&<><div className="handover-form-grid"><label>Completed billing month<input type="month" value={month} max={previousMonth()} disabled={blocked} onChange={e=>{setMonth(e.target.value);setPage(1);setCoverage(false);}}/></label><label><input type="checkbox" checked={scheduledOnly} disabled={blocked} onChange={e=>{setScheduledOnly(e.target.checked);setContract("");setPage(1);setCoverage(false);}}/> Scheduled reviews only ({data?.scheduled_count??0})</label><label>Find a contract<input value={query} maxLength={100} disabled={blocked} onChange={e=>{setQuery(e.target.value);setContract("");setPage(1);setCoverage(false);}}/></label><label>Contract<select value={contract} disabled={blocked} onChange={e=>{setContract(e.target.value);setPage(1);setCoverage(false);setTax("");setReason("");}}><option value="">Select contract</option>{data?.contracts.map(c=><option key={c.id} value={c.id}>{c.number} · {c.client} · {c.branch}{c.scheduled?" · Scheduled":""}</option>)}</select></label><button type="button" className="secondary" disabled={busy} onClick={()=>setRefresh(v=>v+1)}>Refresh billing review</button></div>
 {error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}{!data&&!error&&<p role="status">Loading billing review…</p>}
 {data&&<><small>{data.contract_count>100?"First 100 matching contracts; refine the search. ":""}{data.notice}</small>
 {selected&&<><p><strong>Recorded monthly value: {formatMoney(selected.monthly_value,selected.currency)}</strong></p>{data.eligible&&!data.eligible.allowed&&<p role="status">{data.eligible.reason}</p>}
 {data.eligible?.preview&&<p role="status">Service {data.eligible.preview.service_start} to {data.eligible.preview.service_end} · {data.eligible.preview.service_days}/{data.eligible.preview.month_days} days · Proposed subtotal {formatMoney(data.eligible.preview.subtotal,data.eligible.preview.currency)}{data.eligible.scheduled?" · Scheduled billing review due":""}</p>}
 {data.eligible?.allowed&&<form className="handover-form-grid" onSubmit={e=>{e.preventDefault();void submit();}}><label>Reviewed billing basis<select value={basis} disabled={blocked} onChange={e=>{setBasis(e.target.value);setCoverage(false);}}><option value="full_month">Full month only</option><option value="calendar_days">Calendar days (contract-approved proration)</option></select></label><label>Independently determined tax (₵)<input required inputMode="decimal" pattern="[0-9]+([.][0-9]{1,2})?" value={tax} disabled={blocked} onChange={e=>setTax(e.target.value)}/></label><label>Proposed due date<input required type="date" min={data.today} value={due} disabled={blocked} onChange={e=>setDue(e.target.value)}/></label><label>Billing review reference and rationale<textarea required minLength={10} maxLength={700} value={reason} disabled={blocked} onChange={e=>setReason(e.target.value)}/></label><label><input type="checkbox" required checked={coverage} disabled={blocked} onChange={e=>setCoverage(e.target.checked)}/> I reviewed prior invoices and confirmed that the recorded monthly value is tax-exclusive and the selected service period is unbilled; the selected billing basis matches the contract.</label><button className="primary" type="submit" disabled={busy||!coverage}>{retry.current?"Retry unchanged proposal":"Submit billing proposal"}</button></form>}
 <h5>Billing review history · {data.total}</h5>{data.results.map(r=><article className="handover-review-note" key={r.id}><strong>{r.snapshot.number} · {r.state.replaceAll("_"," ")}</strong><p>{r.snapshot.billing_month} · Subtotal {formatMoney(r.snapshot.subtotal,r.snapshot.currency)} · Tax {formatMoney(r.snapshot.tax,r.snapshot.currency)} · Total {formatMoney(r.snapshot.total,r.snapshot.currency)}</p><p>Proposed issue {r.snapshot.issued_on} · Due {r.snapshot.due_on}</p><p>{r.reason}</p>{r.decision_note&&<p>{r.decision_note}</p>}{r.can_review&&<button className="secondary" type="button" disabled={busy} onClick={()=>{setReview(r.id);setNote("");setConfirmed(false);}}>Independent review</button>}
 {review===r.id&&<div className="handover-form-grid"><label>Independent decision rationale<textarea minLength={10} maxLength={700} value={note} disabled={busy} onChange={e=>setNote(e.target.value)}/></label><label><input type="checkbox" checked={confirmed} disabled={busy} onChange={e=>setConfirmed(e.target.checked)}/> Independently confirmed the selected service period is unbilled, and the tax-exclusive subtotal and tax are correct.</label><button type="button" className="primary" disabled={busy||!confirmed||note.trim().length<10} onClick={()=>void submit("create_draft")}>Create unissued draft</button><button className="secondary" type="button" disabled={busy||note.trim().length<10} onClick={()=>void submit("reject")}>Reject</button></div>}</article>)}
 <div className="handover-pagination"><button type="button" disabled={busy||page<=1} onClick={()=>setPage(v=>v-1)}>Previous</button><button type="button" disabled={busy||page*25>=data.total} onClick={()=>setPage(v=>v+1)}>Next</button></div></>}</>}
 </>}
 </section>;
}
