"use client";
import {useEffect,useRef,useState} from "react";
import {useConfirmAction} from "./ConfirmationProvider";
import {formatMoney} from "../lib/ghanaFormat";
type Invoice={id:number;number:string;client:string;branch:string;currency:string;total:string};
type Proposal={id:number;invoice_number:string;client:string;branch:string;currency:string;subtotal:string;tax:string;total:string;reason:string;state:string;review_note:string;can_review:boolean;can_withdraw?:boolean;withdrawal?:{note:string;occurred_at:string}|null;posted:boolean};
type Result={results:Proposal[];invoices:Invoice[];total:number;notice:string};
const root="/api/v1/receivables/credit-proposals/";
class ApiError extends Error{status:number;constructor(message:string,status:number){super(message);this.status=status;}}
async function api<T>(path:string,body?:object):Promise<T>{
 const csrf=decodeURIComponent((document.cookie.match(/(?:^|; )csrftoken=([^;]*)/)||[])[1]||"");
 const r=await fetch(path,{cache:"no-store",credentials:"same-origin",...(body?{method:"POST",headers:{"Content-Type":"application/json","X-CSRFToken":csrf},body:JSON.stringify(body)}:{})});
 const d=await r.json();if(!r.ok)throw new ApiError(typeof d.detail==="string"?d.detail:"Credit review request failed.",r.status);return d;
}
export default function CustomerCreditProposals({orgId,branchId}:{orgId:number;branchId:number|null}){
 const [open,setOpen]=useState(false),[data,setData]=useState<Result|null>(null),[page,setPage]=useState(1),[invoice,setInvoice]=useState(""),[subtotal,setSubtotal]=useState(""),[tax,setTax]=useState("0.00"),[reason,setReason]=useState(""),[selected,setSelected]=useState<number|null>(null),[note,setNote]=useState(""),[busy,setBusy]=useState(false),[error,setError]=useState(""),[refresh,setRefresh]=useState(0);
 const version=useRef(0),lock=useRef(false),submission=useRef<{key:string;serialized:string}|null>(null),confirm=useConfirmAction();
 useEffect(()=>{const v=++version.current;setData(null);setSelected(null);setError("");if(!open)return;
 const q=new URLSearchParams({organisation:String(orgId),page:String(page)});if(branchId!==null)q.set("branch",String(branchId));
 api<Result>(root+"?"+q).then(d=>{if(v===version.current)setData(d);}).catch(e=>{if(v===version.current)setError(String(e));});return()=>{version.current++;};},[orgId,branchId,open,page,refresh]);
 async function save(action?:"review"|"reject"|"withdraw"){
  if(lock.current)return;lock.current=true;setBusy(true);setError("");const v=version.current;
  try{
   if(!(await confirm({title:action==="withdraw"?"Release reviewed credit reservation":action?"Record independent credit review":"Propose customer invoice credit",description:action==="withdraw"?"Release only the unposted reservation. Original approval and financial records remain unchanged.":"This is an internal review only. No credit note, refund, invoice adjustment or accounting journal will be posted.",confirmLabel:action==="withdraw"?"Release reservation":"Record internal review",tone:"caution"}))||v!==version.current)return;
   if(action){if(selected===null||note.trim().length<10)return;await api(root+selected+"/decision/",{action,note});}
   else{
    const body={invoice:Number(invoice),subtotal,tax,reason},serialized=JSON.stringify(body);
    if(submission.current&&submission.current.serialized!==serialized)throw new Error("Prior submission outcome is uncertain. Retry the unchanged proposal before editing.");
    const key=submission.current?.key??crypto.randomUUID();submission.current={key,serialized};
    await api(root,{...body,submission_id:key});submission.current=null;
   }
   if(v===version.current){if(!action){setInvoice("");setSubtotal("");setTax("0.00");setReason("");}setNote("");setRefresh(x=>x+1);}
  }catch(e){if(!action&&e instanceof ApiError&&[400,401,403,404,409].includes(e.status))submission.current=null;if(v===version.current)setError(String(e));}finally{lock.current=false;setBusy(false);}
 }
 return <section className="handover-start panel" aria-label="Customer credit proposals"><h4>Customer invoice credit review</h4><button type="button" className="secondary" disabled={busy} onClick={()=>setOpen(!open)}>{open?"Hide credit proposals":"Open credit proposals"}</button>{open&&<><p>Review credits before accounting authorization. No customer document, refund or balance change.</p>{error&&<p role="alert">{error}</p>}{data&&<><p>{data.total} proposals · {data.notice}</p>{data.results.map(p=><article key={p.id} className="handover-review-note"><strong>{p.invoice_number} · {p.client} · {p.branch}</strong><p>{formatMoney(p.total,p.currency)} · Subtotal {formatMoney(p.subtotal,p.currency)} · Tax {formatMoney(p.tax,p.currency)}</p><p>{p.state} · Not posted · {p.reason}</p>{p.review_note&&<p>{p.review_note}</p>}{p.withdrawal&&<p>Reservation released: {p.withdrawal.note}</p>}{(p.can_review||p.can_withdraw)&&<button type="button" className="secondary" disabled={busy} onClick={()=>{setSelected(p.id);setNote("");}}>{p.can_withdraw?"Release reservation":"Review proposal"}</button>}{selected===p.id&&<div><label>Independent rationale<textarea value={note} maxLength={700} onChange={e=>setNote(e.target.value)}/></label>{p.can_review&&<><button type="button" className="secondary" disabled={busy||note.trim().length<10} onClick={()=>void save("reject")}>Reject</button><button type="button" className="primary" disabled={busy||note.trim().length<10} onClick={()=>void save("review")}>Record review</button></>}{p.can_withdraw&&<button type="button" className="secondary" disabled={busy||note.trim().length<10} onClick={()=>void save("withdraw")}>Release unposted reservation</button>}</div>}</article>)}<div className="handover-pagination"><button type="button" disabled={busy||page<=1} onClick={()=>setPage(p=>p-1)}>Previous</button><button type="button" disabled={busy||page*25>=data.total} onClick={()=>setPage(p=>p+1)}>Next</button></div>
 {data.invoices.length>0&&<form className="handover-form-grid" onSubmit={e=>{e.preventDefault();void save();}}><label>Original invoice<select required disabled={busy||!!submission.current} value={invoice} onChange={e=>setInvoice(e.target.value)}><option value="">Select original invoice</option>{data.invoices.map(i=><option key={i.id} value={i.id}>{i.number} · {i.client} · {formatMoney(i.total,i.currency)}</option>)}</select></label><label>Proposed subtotal credit<input required inputMode="decimal" value={subtotal} disabled={busy||!!submission.current} onChange={e=>setSubtotal(e.target.value)} pattern="[0-9]+([.][0-9]{1,2})?"/></label><label>Proposed tax credit<input required inputMode="decimal" value={tax} disabled={busy||!!submission.current} onChange={e=>setTax(e.target.value)} pattern="[0-9]+([.][0-9]{1,2})?"/></label><label>Credit rationale<textarea required minLength={10} maxLength={700} disabled={busy||!!submission.current} value={reason} onChange={e=>setReason(e.target.value)}/></label><button type="submit" className="primary" disabled={busy}>{submission.current?"Retry unchanged proposal":"Submit for independent review"}</button></form>}</>}</>}</section>;
}
