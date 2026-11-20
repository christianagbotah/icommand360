"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Archive, ArrowRight, BadgeCheck, Check, CheckCircle2,
  CircleAlert, ClipboardCheck, FileText, LockKeyhole, RefreshCw, ShieldCheck, X
} from "lucide-react";

type Order={
  id:number;branch:number;branch_name:string;number:string;status:string;
  supplier_name:string;created_by:string;decided_by:string|null;
  budget:number|null;budget_category:string|null;budget_month:string|null;
  budget_committed:string;budget_released:string;budget_reserved:string;
  total:string
};
type ClosurePreviewLine={
  order_line:number;description:string;ordered_quantity:string;
  verified_quantity:string;net_billed_quantity:string;
  ordered_value:string;retained_value:string;unused_value:string
};
type Closure={
  id:number;organisation:number;branch:number;branch_name:string;
  order:number;order_number:string;order_status:string;supplier_name:string;
  order_created_by:string;original_approved_by:string|null;
  budget:number|null;reason:string;evidence_reference:string;
  status:"pending"|"approved"|"rejected";
  submitted_by:string;decided_by:string|null;decided_at:string|null;
  decision_note:string;created_at:string;
  original_commitment:string;retained_commitment:string;released_commitment:string;
  preview:null|{
    original_value:string;retained_value:string;unused_value:string;
    proposed_release:string;lines:ClosurePreviewLine[]
  }
};
type Props={organisationId:number;branchId:number|null;username:string;canHQ:boolean;canBuy:boolean;onChanged:()=>void};
const money=(amount:string|number)=>"₵"+Number(amount||0).toLocaleString("en-GH",{minimumFractionDigits:2,maximumFractionDigits:2});
function cookie(){const m=typeof document==="undefined"?null:document.cookie.match(/(?:^|; )csrftoken=([^;]*)/);return m?decodeURIComponent(m[1]):""}
async function api<T>(url:string,options?:RequestInit):Promise<T>{
  const res=await fetch("/api/v1"+url,{credentials:"same-origin",cache:"no-store",...options,
    headers:{...(options?.body?{"Content-Type":"application/json"}:{}),
      ...(options?.method&&options.method!=="GET"?{"X-CSRFToken":cookie()}:{}),...(options?.headers||{})}});
  let body:unknown=null;try{body=await res.json()}catch{}
  if(!res.ok){
    if(body&&typeof body==="object"){
      const obj=body as Record<string,unknown>;
      throw new Error(Object.entries(obj).map(([k,v])=>k+": "+(Array.isArray(v)?v.join("; "):String(v))).join(" · "));
    }
    throw new Error("Closure request failed (HTTP "+res.status+").");
  }
  return body as T;
}
export default function PurchaseOrderClosuresStudio({organisationId,branchId,username,canHQ,canBuy,onChanged}:Props){
  const [orders,setOrders]=useState<Order[]>([]);
  const [closures,setClosures]=useState<Closure[]>([]);
  const [selected,setSelected]=useState("");
  const [reason,setReason]=useState("");
  const [reference,setReference]=useState("");
  const [busy,setBusy]=useState(false);
  const [loading,setLoading]=useState(false);
  const [error,setError]=useState("");
  const [success,setSuccess]=useState("");
  const [review,setReview]=useState<{item:Closure;decision:"approve"|"reject"}|null>(null);
  const [reviewNote,setReviewNote]=useState("");
  const query=useMemo(()=>`?organisation=${organisationId}${branchId?"&branch="+branchId:""}`,[organisationId,branchId]);
  const load=useCallback(async()=>{
    setLoading(true);setError("");
    try{
      const [po,cl]=await Promise.all([
        api<Order[]>("/purchase-orders/"+query),
        api<Closure[]>("/purchase-order-closures/"+query)
      ]);
      setOrders(po);setClosures(cl);
    }catch(e){setError(e instanceof Error?e.message:"Could not load purchase closures.")}
    finally{setLoading(false)}
  },[query]);
  useEffect(()=>{void load()},[load]);
  const pendingOrderIds=new Set(closures.filter(c=>c.status==="pending").map(c=>c.order));
  const eligible=orders.filter(o=>o.status==="approved"&&!pendingOrderIds.has(o.id));
  const chosen=eligible.find(o=>String(o.id)===selected);
  const pending=closures.filter(c=>c.status==="pending").length;
  const released=closures.filter(c=>c.status==="approved").reduce((n,c)=>n+Number(c.released_commitment),0);
  async function send<T>(url:string,data:object,message:string){
    setBusy(true);setError("");setSuccess("");
    try{
      const result=await api<T>(url,{method:"POST",body:JSON.stringify(data)});
      setSuccess(message);await load();onChanged();return result;
    }catch(e){setError(e instanceof Error?e.message:"Could not complete closure decision.")}
    finally{setBusy(false)}
  }
  async function propose(e:React.FormEvent){
    e.preventDefault();
    if(!chosen){setError("Select an eligible approved order.");return;}
    const result=await send<Closure>("/purchase-order-closures/",{
      order:chosen.id,reason,evidence_reference:reference
    },"Purchase order closure submitted for independent HQ review. No budget has yet been released.");
    if(result){setSelected("");setReason("");setReference("")}
  }
  async function decide(){
    if(!review)return;
    const result=await send<Closure>(`/purchase-order-closures/${review.item.id}/decision/`,{
      decision:review.decision,reason:reviewNote
    },review.decision==="approve"?
      "Order closed. Only budget unsupported by verified delivery or approved supplier liabilities was released.":
      "Closure request rejected; the approved order and its budget commitment remain unchanged.");
    if(result){setReview(null);setReviewNote("")}
  }
  return <div className="purchase-closure-studio">
    <section className="proc-credit-header">
      <div><h3>Close purchase orders and release unused allocations</h3>
        <p>Closure permanently ends new receiving on a purchase order. Late invoices remain possible only for independently verified, pre-closure deliveries. Only the portion unsupported by verified deliveries and posted supplier invoices can be released. Original commitments and accounting history remain preserved.</p>
      </div>
      <button className="secondary proc-credit-refresh" onClick={()=>void load()} disabled={loading}>
        <RefreshCw size={15}/>{loading?"Refreshing…":"Refresh"}
      </button>
    </section>
    <div className="proc-credit-summary">
      <div className="proc-credit-metric"><span>Closures awaiting independent HQ decision</span><strong>{pending}</strong></div>
      <div className="proc-credit-metric"><span>Budget released by approved closures</span><strong>{money(released)}</strong></div>
      <div className="proc-credit-metric"><span>Approved orders eligible to request closure</span><strong>{eligible.length}</strong></div>
    </div>
    {error&&<div className="form-error workflow-note"><CircleAlert size={16}/>{error}</div>}
    {success&&<div className="studio-success workflow-note"><CheckCircle2 size={16}/>{success}</div>}
    <div className="workflow-columns">
      <section className="panel workflow-panel">
        <div className="workflow-panel-top"><h3><ClipboardCheck size={18}/> Request order closure</h3><span>BRANCH PROCUREMENT</span></div>
        {canBuy?<form className="workflow-form" onSubmit={propose}>
          <p>The order must have no pending delivery verifications or supplier invoices. Close-out must be supported by the supplier's final delivery/cancellation or settlement documentation.</p>
          <label>Approved order<select required value={selected} onChange={e=>setSelected(e.target.value)}>
            <option value="">Select order for final closure</option>
            {eligible.map(o=><option value={o.id} key={o.id}>
              {o.number} · {o.branch_name} · {o.supplier_name} · {money(o.total)}
            </option>)}
          </select></label>
          {chosen&&<div className="proc-close-breakdown">
            <div><span>Original order value</span><strong>{money(chosen.total)}</strong></div>
            <div><span>Original budget authorization</span><strong>{money(chosen.budget_committed)}</strong></div>
            <div><span>Current budget commitment</span><strong>{money(chosen.budget_reserved)}</strong></div>
            <div><span>Budget source</span><strong>{chosen.budget?
              `${chosen.budget_category?.replaceAll("_"," ")} / ${chosen.budget_month?.slice(0,7)}`:
              "Legacy unbudgeted order"}</strong></div>
          </div>}
          <label>Supporting closure document reference<input required minLength={5} maxLength={120}
            placeholder="Signed GRN, supplier cancellation, final delivery note…" value={reference}
            onChange={e=>setReference(e.target.value)}/></label>
          <label>Reason for ending further procurement<textarea required rows={4} minLength={12}
            maxLength={500} value={reason} onChange={e=>setReason(e.target.value)}
            placeholder="What was received, what was cancelled, and why no additional goods or services are expected?"/></label>
          <button type="submit" className="primary" disabled={busy||!chosen}>
            Submit for independent HQ closure <ArrowRight size={16}/>
          </button>
          <div className="workflow-footnote"><ShieldCheck size={16}/>
            Submission does not release funding. The actual releasable amount is recalculated under locks during final HQ approval.
          </div>
        </form>:<div className="workflow-empty"><LockKeyhole size={20}/> Authorized purchasing and operations users can submit closure requests.</div>}
      </section>
      <section className="panel workflow-panel">
        <div className="workflow-panel-top"><h3><Archive size={18}/> Independent closure register</h3><span>{closures.length} AUDIT RECORDS</span></div>
        <div className="proc-list">
          {closures.map(c=><article key={c.id} className="proc-card">
            <div className="proc-card-head"><strong>{c.order_number}</strong>
              <span className={`workflow-status ${c.status==="approved"?"approved":c.status==="pending"?"pending":"rejected"}`}>{c.status}</span></div>
            <small>{c.supplier_name} · {c.branch_name} · Requested by {c.submitted_by}</small>
            <div className="proc-card-detail">Evidence: {c.evidence_reference}</div>
            <p>{c.reason}</p>
            {c.status==="pending"&&c.preview&&<div className="proc-close-breakdown">
              <div><span>Verified / invoiced value to retain</span><strong>{money(c.preview.retained_value)}</strong></div>
              <div><span>Potential unused budget release</span><strong>{money(c.preview.proposed_release)}</strong></div>
              <small>Preview only. Finance will recheck all accepted quantities and posted invoices before approval.</small>
              {c.preview.lines.map(l=><div key={l.order_line} className="proc-close-line">
                <span>{l.description} · Verified {l.verified_quantity}/{l.ordered_quantity}</span>
                <strong>Retain {money(l.retained_value)}</strong>
              </div>)}
            </div>}
            {c.status==="pending"&&!c.preview&&<div className="proc-audit">
              <CircleAlert size={15}/> A newer receipt or invoice may require resolution before closing.
            </div>}
            {c.status==="approved"&&<div className="proc-close-breakdown">
              <div><span>Original budget commitment</span><strong>{money(c.original_commitment)}</strong></div>
              <div><span>Retained for verified obligations</span><strong>{money(c.retained_commitment)}</strong></div>
              <div><span>Released to branch budget</span><strong>{money(c.released_commitment)}</strong></div>
            </div>}
            {c.status==="pending"&&canHQ&&<div className="proc-actions">
              {c.preview&&c.submitted_by!==username&&c.order_created_by!==username&&
                c.original_approved_by!==username&&
                <button onClick={()=>{setError("");setReview({item:c,decision:"approve"});setReviewNote("")}}>
                  <Check size={15}/> Close and release eligible budget</button>}
              <button onClick={()=>{setError("");setReview({item:c,decision:"reject"});setReviewNote("")}}>
                <X size={15}/> Reject</button>
            </div>}
            {c.decided_by&&<div className="proc-audit"><BadgeCheck size={15}/>
              Decided by {c.decided_by}{c.decision_note?" · "+c.decision_note:""}</div>}
          </article>)}
          {!loading&&!closures.length&&<div className="section-empty">
            <Archive size={27}/><strong>No purchase order closures</strong>
            <span>Requests, final decisions, retained obligations and released budget allocations appear here.</span>
          </div>}
        </div>
      </section>
    </div>
    {review&&<div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget&&!busy)setReview(null)}}>
      <section className="modal workflow-decision-modal" role="dialog" aria-modal="true" aria-label="Independent PO closure review">
        <header className="modal-head"><div><small>HEAD OFFICE · AUDITED FINAL DECISION</small>
          <h2>{review.decision==="approve"?"Finalize purchase order closure":"Reject closure request"}</h2></div>
          <button className="icon-button" aria-label="Close" onClick={()=>setReview(null)} disabled={busy}><X size={20}/></button>
        </header>
        <div className="workflow-form">
          <p><strong>{review.item.order_number}</strong> · {review.item.supplier_name}</p>
          {review.item.preview?<div className="proc-close-breakdown">
            <div><span>Potential release</span><strong>{money(review.item.preview.proposed_release)}</strong></div>
            <div><span>Value to retain</span><strong>{money(review.item.preview.retained_value)}</strong></div>
          </div>:<div className="form-error"><CircleAlert size={16}/> No reconciled closure preview is available. Resolve outstanding receipts or invoices first.</div>}
          <div className="workflow-footnote"><LockKeyhole size={16}/>
            Approval permanently stops new delivery. Later supplier bills must match previously verified deliveries; no additional quantities can be received. All amounts are recalculated on the server; the original PO and ledger entries are preserved.
          </div>
          <label>HQ review note {review.decision==="reject"?"(required)":""}
            <textarea rows={3} maxLength={500} minLength={review.decision==="reject"?8:undefined}
              value={reviewNote} onChange={e=>setReviewNote(e.target.value)}
              placeholder="Closure evidence checked, reason for refusal or confirmation"/>
          </label>
          <div className="workflow-decision-actions">
            <button className="secondary" disabled={busy} onClick={()=>setReview(null)}>Cancel</button>
            <button className="primary" disabled={busy||(review.decision==="approve"&&!review.item.preview)||(review.decision==="reject"&&reviewNote.trim().length<8)}
              onClick={()=>void decide()}><FileText size={15}/> Confirm {review.decision==="approve"?"final closure":"rejection"}</button>
          </div>
          {error&&<div className="form-error"><CircleAlert size={16}/>{error}</div>}
        </div>
      </section>
    </div>}
  </div>;
}
