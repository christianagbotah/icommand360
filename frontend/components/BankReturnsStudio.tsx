"use client";
import {useCallback,useEffect,useMemo,useState} from "react";
import {BadgeCheck,CheckCircle2,FileCheck2,LockKeyhole,RefreshCw,RotateCcw,ShieldCheck,TriangleAlert,X} from "lucide-react";

type Payment={id:number;organisation:number;branch:number;plan:number;plan_reference:string;supplier_name:string;bank_entry:number;bank_transaction_ref:string;bank_account:number;bank_posted_on:string;amount:string;status:string;decided_by:string|null;bank_return_confirmed:boolean;bank_return_pending:boolean;journal:number|null};
type Entry={id:number;branch:number;bank_account:number;transaction_ref:string;direction:string;amount:string;posted_on:string;description:string;matched:boolean};
type Return={id:number;organisation:number;branch:number;reconciliation:number;plan:number;plan_reference:string;supplier_name:string;original_journal:number;original_bank_debit:string;bank_return_credit:string;bank_account:number;bank_account_name:string;bank_posted_on:string;amount:string;statement_label:string;evidence_sha256:string;evidence_imported_by:string;reason:string;status:"pending"|"confirmed"|"rejected";submitted_by:string;decided_by:string|null;decided_at:string|null;decision_note:string;journal:number|null;posting_date:string|null;evidence_basis:string};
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
  const eligible=payments.filter(p=>p.status==="confirmed"&&!p.bank_return_confirmed&&!p.bank_return_pending);
  const payment=eligible.find(p=>String(p.id)===selected);
  const bankCredits=entries.filter(e=>payment&&e.direction==="credit"&&!e.matched
    &&e.branch===payment.branch&&e.bank_account===payment.bank_account
    &&e.amount===payment.amount&&e.posted_on>=payment.bank_posted_on
    &&e.description.toUpperCase().includes(payment.bank_transaction_ref.toUpperCase()));
  const matching=bankCredits.find(e=>String(e.id)===credit);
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
    if(!payment||!matching){setError("Choose an eligible original settlement and matching incoming bank credit.");return;}
    const result=await submit<Return>("/supplier-bank-reversals/",{
      reconciliation:payment.id,bank_entry:matching.id,reason
    },"Incoming bank credit linked for independent review. No journal or payable balance was changed.");
    if(result){setSelected("");setCredit("");setReason("");}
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
    <p className="bank-return-intro">When a bank reverses a previously recorded supplier transfer, import the <strong>new incoming credit</strong> through the statement evidence form above, then match it here. Only an independently approved, full bank return may restore the liability. <strong>This is manual statement attestation, not bank-API authentication.</strong></p>
    {error&&<div className="form-error workflow-note"><TriangleAlert size={16}/>{error}</div>}
    {success&&<div className="studio-success workflow-note"><CheckCircle2 size={16}/>{success}</div>}
    <div className="workflow-columns">
      <form className="workflow-form" onSubmit={propose}>
        <label>Original posted supplier bank settlement
          <select required value={selected} onChange={e=>{setSelected(e.target.value);setCredit("");}}>
            <option value="">Choose active settled supplier payment</option>
            {eligible.map(p=><option key={p.id} value={p.id}>{p.plan_reference} · {p.supplier_name} · {cash(p.amount)}</option>)}
          </select>
        </label>
        {payment&&<div className="proc-close-breakdown">
          <div><span>Original outgoing bank reference</span><strong>{payment.bank_transaction_ref}</strong></div>
          <div><span>Original bank debit</span><strong>{cash(payment.amount)}</strong></div>
          <div><span>Original GL journal</span><strong>#{payment.journal}</strong></div>
        </div>}
        <label>New incoming bank credit
          <select value={credit} required onChange={e=>setCredit(e.target.value)} disabled={!payment}>
            <option value="">{payment?"Choose unused matching incoming credit":"Choose the original settlement first"}</option>
            {bankCredits.map(e=><option key={e.id} value={e.id}>{e.transaction_ref} · {e.posted_on} · {cash(e.amount)}</option>)}
          </select>
        </label>
        {payment&&!bankCredits.length&&<p className="workflow-footnote"><TriangleAlert size={15}/> No bank credit matches this settlement. The new credit must cite the original outgoing bank reference, use the same account and equal the entire debit.</p>}
        {matching&&<div className="bank-match-source"><strong>{matching.transaction_ref}</strong><span>{matching.description}</span><small>Incoming bank credit · {matching.posted_on}</small></div>}
        <label>Reason and supporting source information
          <textarea required rows={3} minLength={12} maxLength={500} value={reason}
            onChange={e=>setReason(e.target.value)}
            placeholder="State bank return / chargeback reason and original transfer reference"/>
        </label>
        <button type="submit" className="primary" disabled={busy||!matching||reason.trim().length<12}>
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
          {r.status==="confirmed"&&<div className="workflow-footnote">
            <BadgeCheck size={15}/> Journal #{r.journal} reverses the original source journal. The payment history remains intact; AP is restored.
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
