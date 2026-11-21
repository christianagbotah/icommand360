"use client";
import {useCallback,useEffect,useMemo,useState} from "react";
import {BadgeCheck,CheckCircle2,FileCheck2,LockKeyhole,RefreshCw,RotateCcw,ShieldCheck,TriangleAlert,X} from "lucide-react";

type SourceAllocation={allocation:number;invoice:number;invoice_number:string;amount:string;returned:string;available:string};
type Payment={return_allocations:SourceAllocation[];returned_total:string;id:number;organisation:number;branch:number;plan:number;plan_reference:string;supplier_name:string;bank_entry:number;bank_transaction_ref:string;bank_account:number;bank_posted_on:string;amount:string;status:string;decided_by:string|null;bank_return_confirmed:boolean;bank_return_pending:boolean;journal:number|null};
type Entry={id:number;branch:number;bank_account:number;transaction_ref:string;direction:string;amount:string;posted_on:string;description:string;matched:boolean};
type Return={allocations:Array<{allocation:number;invoice:number;invoice_number:string;amount:string}>;id:number;organisation:number;branch:number;reconciliation:number;plan:number;plan_reference:string;supplier_name:string;original_journal:number;original_bank_debit:string;bank_return_credit:string;bank_account:number;bank_account_name:string;bank_posted_on:string;amount:string;statement_label:string;evidence_sha256:string;evidence_imported_by:string;reason:string;status:"pending"|"confirmed"|"rejected";submitted_by:string;decided_by:string|null;decided_at:string|null;decision_note:string;journal:number|null;posting_date:string|null;evidence_basis:string};
type Props={organisationId:number;branchId:number|null;canHQ:boolean;username:string;onChanged:()=>void};
const cash=(v:number|string)=>"₵"+Number(v||0).toLocaleString("en-GH",{minimumFractionDigits:2,maximumFractionDigits:2});
const now=()=>new Date().toISOString().slice(0,10);
const csrf=()=>{const match=typeof document==="undefined"?null:document.cookie.match(/(?:^|; )csrftoken=([^;]*)/);return match?decodeURIComponent(match[1]):""};
async function api<T>(path:string,options?:RequestInit):Promise<T>{
  const result=await fetch("/api/v1"+path,{credentials:"same-origin",cache:"no-store",...options,
    headers:{...(options?.body?{"Content-Type":"application/json","X-CSRFToken":csrf()}:{}),...options?.headers}});
  let body:unknown=null;try{body=await result.json()}catch{}
  if(!result.ok){
    if(body&&typeof body==="object")
      throw new Error(Object.entries(body as Record<string,unknown>).map(([k,v])=>k+": "+(Array.isArray(v)?v.join("; "):String(v))).join(" · "));
    throw new Error("Bank return review failed (HTTP "+result.status+").");
  }
  return body as T;
}

export default function BankReturnsStudio({organisationId,branchId,canHQ,username,onChanged}:Props){
  const [payments,setPayments]=useState<Payment[]>([]);
  const [entries,setEntries]=useState<Entry[]>([]);
  const [returns,setReturns]=useState<Return[]>([]);
  const [selected,setSelected]=useState("");
  const [credit,setCredit]=useState("");
  const [reason,setReason]=useState("");
  const [splits,setSplits]=useState<Record<number,string>>({});
  const [loading,setLoading]=useState(false);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [success,setSuccess]=useState("");
  const [review,setReview]=useState<{item:Return;decision:"confirm"|"reject"}|null>(null);
  const [reviewNote,setReviewNote]=useState("");
  const [postingDate,setPostingDate]=useState(now());
  const params=useMemo(()=>"?organisation="+organisationId+(branchId?"&branch="+branchId:""),[organisationId,branchId]);
  const load=useCallback(async()=>{
    setLoading(true);
    try{
      const [p,e,r]=await Promise.all([
        api<Payment[]>("/supplier-payment-reconciliations/"+params),
        api<Entry[]>("/bank-statement-entries/"+params),
        api<Return[]>("/supplier-bank-reversals/"+params)
      ]);
      setPayments(p);setEntries(e);setReturns(r);
    }catch(e){setError(e instanceof Error?e.message:"Bank return records could not be refreshed.")}
    finally{setLoading(false)}
  },[params]);
  useEffect(()=>{void load()},[load]);
  const eligible=payments.filter(p=>p.status==="confirmed"&&!p.bank_return_pending&&Number(p.returned_total)<Number(p.amount));
  const payment=eligible.find(p=>String(p.id)===selected);
  const bankCredits=entries.filter(e=>payment&&e.direction==="credit"&&!e.matched
    &&e.branch===payment.branch&&e.bank_account===payment.bank_account
    &&Number(e.amount)>0&&Number(e.amount)<=Number(payment.amount)-Number(payment.returned_total)
    &&e.posted_on>=payment.bank_posted_on
    &&e.description.toUpperCase().includes(payment.bank_transaction_ref.toUpperCase()));
  const matching=bankCredits.find(e=>String(e.id)===credit);
  const allocated=payment?.return_allocations||[];
  const allocatedRows=allocated.map(a=>({
    allocation:a.allocation,
    amount:allocated.length===1?(matching?.amount||"0"):splits[a.allocation]||"0",
    available:Number(a.available),
  })).filter(x=>Number(x.amount)>0);
  const invalidTyped=allocated.length>1&&allocated.some(a=>{
    const value=splits[a.allocation]?.trim();
    return !!value&&!/^\d+(\.\d{1,2})?$/.test(value);
  });
  const validSplit=!!matching&&!invalidTyped&&allocatedRows.length>0&&allocatedRows.every(x=>
    /^\d+(\.\d{1,2})?$/.test(x.amount)&&Number(x.amount)>0&&Number(x.amount)<=x.available
  )&&Math.round(allocatedRows.reduce((sum,x)=>sum+Number(x.amount),0)*100)===Math.round(Number(matching.amount)*100);
  const pending=returns.filter(r=>r.status==="pending").length;
  const confirmed=returns.filter(r=>r.status==="confirmed").length;
  async function submit<T>(path:string,payload:object,done:string){
    setBusy(true);setError("");setSuccess("");
    try{
      const result=await api<T>(path,{method:"POST",body:JSON.stringify(payload)});
      await load();onChanged();setSuccess(done);return result;
    }catch(e){setError(e instanceof Error?e.message:"The bank return was not processed.")}
    finally{setBusy(false)}
  }
  async function propose(e:React.FormEvent){
    e.preventDefault();
    if(!payment||!matching||!validSplit){setError("Allocate the exact returned bank credit across unpaid portions of its original payment invoices.");return;}
    const result=await submit<Return>("/supplier-bank-reversals/",{
      reconciliation:payment.id,bank_entry:matching.id,reason,
      allocations:allocatedRows.map(({allocation,amount})=>({allocation,amount}))
    },"Incoming bank credit linked for independent review. No journal or payable balance was changed.");
    if(result){setSelected("");setCredit("");setReason("");setSplits({});}
  }
  async function decide(){
    if(!review)return;
    const result=await submit<Return>(`/supplier-bank-reversals/${review.item.id}/decision/`,{
      decision:review.decision,
      reason:reviewNote,
      ...(review.decision==="confirm"?{posting_date:postingDate}:{})
    },review.decision==="confirm"?
      "Bank credit return independently reviewed: supplier AP restored and bank balance corrected, with both journals retained.":
      "Bank return evidence rejected. The original supplier settlement remains effective.");
    if(result){setReview(null);setReviewNote("");}
  }
  return <section className="panel workflow-panel bank-review-panel bank-return-panel">
    <div className="workflow-panel-top">
      <h3><RotateCcw size={18}/> Supplier bank returns and chargebacks</h3>
      <span>{pending} PENDING · {confirmed} POSTED RETURNS</span>
    </div>
    <p className="bank-return-intro">When a bank returns <strong>part or all</strong> of an earlier supplier payment, import the new incoming bank credit above. Allocate its exact amount to the original supplier invoices, then request separate HQ review. Each bank credit posts only its own returned portion. <strong>Manual CSV evidence is encrypted at rest but is not bank-API authenticated.</strong></p>
    {error&&<div className="form-error workflow-note"><TriangleAlert size={16}/>{error}</div>}
    {success&&<div className="studio-success workflow-note"><CheckCircle2 size={16}/>{success}</div>}
    <div className="workflow-columns">
      <form className="workflow-form" onSubmit={propose}>
        <label>Original posted supplier bank settlement
          <select required value={selected} onChange={e=>{setSelected(e.target.value);setCredit("");setSplits({});}}>
            <option value="">Choose original supplier payment with an unreturned balance</option>
            {eligible.map(p=><option key={p.id} value={p.id}>{p.plan_reference} · {p.supplier_name} · {cash(p.amount)}</option>)}
          </select>
        </label>
        {payment&&<div className="proc-close-breakdown">
          <div><span>Original outgoing bank reference</span><strong>{payment.bank_transaction_ref}</strong></div>
          <div><span>Original bank debit</span><strong>{cash(payment.amount)}</strong></div>
          <div><span>Original GL journal</span><strong>#{payment.journal}</strong></div>
          <div><span>Already returned</span><strong>{cash(payment.returned_total)}</strong></div>
          <div><span>Available for future bank return</span><strong>{cash(Number(payment.amount)-Number(payment.returned_total))}</strong></div>
        </div>}
        <label>New incoming bank credit
          <select value={credit} required onChange={e=>setCredit(e.target.value)} disabled={!payment}>
            <option value="">{payment?"Choose unused matching incoming credit":"Choose the original settlement first"}</option>
            {bankCredits.map(e=><option key={e.id} value={e.id}>{e.transaction_ref} · {e.posted_on} · {cash(e.amount)}</option>)}
          </select>
        </label>
        {payment&&!bankCredits.length&&<p className="workflow-footnote"><TriangleAlert size={15}/> No eligible incoming bank credit yet. The bank memo must quote the original outgoing reference, use the same bank account, and not exceed the remaining unreversed debit.</p>}
        {matching&&<div className="bank-match-source"><strong>{matching.transaction_ref}</strong><span>{matching.description}</span><small>Incoming bank credit · {matching.posted_on}</small></div>}
        {matching&&<div className="bank-partial-allocation">
          <strong>Allocate this returned credit to the original invoice(s)</strong>
          <p>Only the amounts selected here restore supplier liabilities. The total must equal {cash(matching.amount)}.</p>
          {allocated.map(item=><label key={item.allocation}>
            {item.invoice_number} · originally paid {cash(item.amount)} · remaining {cash(item.available)}
            <input type="number" inputMode="decimal" min="0" max={item.available} step="0.01"
              value={allocated.length===1?matching.amount:splits[item.allocation]||""}
              readOnly={allocated.length===1} disabled={Number(item.available)<=0}
              onChange={e=>setSplits(v=>({...v,[item.allocation]:e.target.value}))}
              placeholder="Returned amount ₵" aria-label={`Returned amount for invoice ${item.invoice_number}`}/>
          </label>)}
          <div className="workflow-footnote"><ShieldCheck size={15}/> Attributed: {cash(allocatedRows.reduce((sum,x)=>sum+Number(x.amount),0))} / {cash(matching.amount)}
            {validSplit?" · Amounts balanced":" · Enter valid amounts to balance"}</div>
        </div>}
        <label>Reason and supporting source information
          <textarea required rows={3} minLength={12} maxLength={500} value={reason}
            onChange={e=>setReason(e.target.value)}
            placeholder="State bank return / chargeback reason and original transfer reference"/>
        </label>
        <button type="submit" className="primary" disabled={busy||!matching||!validSplit||reason.trim().length<12}>
          <RotateCcw size={16}/> Request independent bank-return review
        </button>
        <div className="workflow-footnote"><LockKeyhole size={16}/> Submitting a bank return request does not change accounts payable or post a journal.</div>
      </form>
      <div className="proc-list bank-return-list">
        {returns.map(r=><article className="proc-card" key={r.id}>
          <div className="proc-card-head"><strong>{r.bank_return_credit}</strong>
            <span className={`workflow-status ${r.status==="confirmed"?"approved":r.status==="pending"?"pending":"rejected"}`}>{r.status==="confirmed"?"GL corrected":r.status}</span>
          </div>
          <small>{r.plan_reference} · {r.supplier_name}</small>
          <div className="proc-price"><strong>{cash(r.amount)}</strong><span>Incoming credit · {r.bank_posted_on}</span></div>
          <div className="proc-audit">Original bank debit: {r.original_bank_debit} · Journal #{r.original_journal}</div>
          <div className="proc-audit">Evidence: {r.statement_label} · SHA-256 {r.evidence_sha256.slice(0,16)}…</div>
          <div className="proc-audit">Imported by {r.evidence_imported_by}; requested by {r.submitted_by}</div>
          <div className="proc-card-detail">{r.reason}</div>
          {!!r.allocations.length&&<div className="bank-return-breakdown">
            {r.allocations.map(a=><div key={a.allocation}><span>{a.invoice_number}</span><strong>{cash(a.amount)}</strong></div>)}
          </div>}
          {r.status==="confirmed"&&<div className="workflow-footnote">
            <BadgeCheck size={15}/> Journal #{r.journal} records this bank credit against the original payment. The original and all correcting entries remain auditable; only attributed AP is restored.
          </div>}
          {r.decided_by&&<div className="proc-audit">Reviewed by {r.decided_by}{r.decision_note?" · "+r.decision_note:""}</div>}
          {r.status==="pending"&&canHQ&&
            ![r.submitted_by,r.evidence_imported_by,payments.find(p=>p.id===r.reconciliation)?.decided_by].includes(username)&&
            <div className="proc-actions">
              <button type="button" disabled={busy} onClick={()=>{setReview({item:r,decision:"confirm"});setReviewNote("");setPostingDate(now());}}>
                <BadgeCheck size={15}/> Confirm return & correct GL</button>
              <button type="button" disabled={busy} onClick={()=>{setReview({item:r,decision:"reject"});setReviewNote("");}}>
                Reject evidence</button>
            </div>}
        </article>)}
        {!loading&&!returns.length&&<div className="section-empty">
          <RotateCcw size={22}/><strong>No bank return cases</strong>
          <span>Independently reviewed returned bank payments and their correcting journals will appear here.</span>
        </div>}
      </div>
    </div>
    {review&&<div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget&&!busy)setReview(null);}}>
      <section className="modal workflow-decision-modal" role="dialog" aria-modal="true" aria-label="Independently review incoming bank return">
        <header className="modal-head"><div><small>INDEPENDENT HQ BANK RETURN REVIEW</small>
          <h2>{review.decision==="confirm"?"Confirm source-linked bank correction":"Reject bank credit evidence"}</h2></div>
          <button type="button" className="icon-button" onClick={()=>setReview(null)} disabled={busy} aria-label="Close"><X size={18}/></button>
        </header>
        <div className="workflow-form">
          <p><strong>{review.item.bank_return_credit}</strong> reverses {review.item.original_bank_debit} · {cash(review.item.amount)}</p>
          <div className="workflow-footnote"><ShieldCheck size={16}/> Independently examine the originating bank's incoming credit. The original payment remains in the immutable audit record. Confirmation posts bank debit and AP credit; this is not authenticated by a bank API.</div>
          {review.decision==="confirm"&&<label>Correction journal posting date<input type="date" required max={now()}
            value={postingDate} onChange={e=>setPostingDate(e.target.value)}/></label>}
          <label>Independent review notes<textarea rows={3} maxLength={500} value={reviewNote}
            onChange={e=>setReviewNote(e.target.value)} placeholder="Bank evidence verification and reason for decision"/></label>
          <div className="workflow-decision-actions">
            <button type="button" className="secondary" onClick={()=>setReview(null)} disabled={busy}>Cancel</button>
            <button type="button" className="primary" onClick={()=>void decide()} disabled={busy||(review.decision==="reject"&&reviewNote.trim().length<8)}>
              <FileCheck2 size={16}/> {review.decision==="confirm"?"Confirm & post correcting journal":"Reject evidence"}
            </button>
          </div>
        </div>
      </section>
    </div>}
  </section>;
}
