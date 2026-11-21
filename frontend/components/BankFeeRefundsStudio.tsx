"use client";
import {useCallback,useEffect,useMemo,useState} from "react";
import {BadgeCheck,Banknote,CheckCircle2,FileCheck2,LockKeyhole,RefreshCw,ShieldCheck,TriangleAlert,Undo2,X} from "lucide-react";

type Fee={id:number;branch:number;bank_fee_reference:string;bank_account:number;bank_posted_on:string;amount:string;expense_account_name:string;supplier_name:string;status:string;decided_by:string|null};
type Entry={id:number;branch:number;bank_account:number;transaction_ref:string;posted_on:string;amount:string;direction:string;description:string;matched:boolean};
type Refund={id:number;fee:number;fee_reference:string;fee_amount:string;original_fee_journal:number;original_fee_approver:string|null;original_fee_imported_by:string;supplier_name:string;refund_reference:string;bank_posted_on:string;bank_account_name:string;amount:string;expense_account_name:string;evidence_sha256:string;evidence_imported_by:string;status:"pending"|"confirmed"|"rejected";reason:string;submitted_by:string;decided_by:string|null;decision_note:string;journal:number|null};
type Props={organisationId:number;branchId:number|null;canHQ:boolean;username:string;onChanged:()=>void};
const money=(v:string|number)=>"₵"+Number(v||0).toLocaleString("en-GH",{minimumFractionDigits:2,maximumFractionDigits:2});
const today=()=>new Date().toISOString().slice(0,10);
const csrf=()=>{const m=typeof document==="undefined"?null:document.cookie.match(/(?:^|; )csrftoken=([^;]*)/);return m?decodeURIComponent(m[1]):""};
async function api<T>(url:string,options?:RequestInit):Promise<T>{
  const response=await fetch("/api/v1"+url,{credentials:"same-origin",cache:"no-store",...options,
    headers:{...(options?.body?{"Content-Type":"application/json","X-CSRFToken":csrf()}:{}),...options?.headers}});
  let body:unknown=null;try{body=await response.json()}catch{}
  if(!response.ok){
    if(body&&typeof body==="object")throw new Error(Object.entries(body as Record<string,unknown>).map(([k,v])=>k+": "+(Array.isArray(v)?v.join("; "):String(v))).join(" · "));
    throw new Error("Bank fee refund review failed (HTTP "+response.status+").");
  }
  return body as T;
}
const refundMemo=(text:string,ref:string)=>/(refund|refunded|reversal|reimbursement|rebate|correction)/i.test(text)
  &&text.toUpperCase().includes(ref.toUpperCase());

export default function BankFeeRefundsStudio({organisationId,branchId,canHQ,username,onChanged}:Props){
  const [fees,setFees]=useState<Fee[]>([]);
  const [entries,setEntries]=useState<Entry[]>([]);
  const [refunds,setRefunds]=useState<Refund[]>([]);
  const [feeId,setFeeId]=useState("");
  const [entryId,setEntryId]=useState("");
  const [reason,setReason]=useState("");
  const [review,setReview]=useState<{item:Refund;decision:"confirm"|"reject"}|null>(null);
  const [reviewNote,setReviewNote]=useState("");
  const [postingDate,setPostingDate]=useState(today());
  const [busy,setBusy]=useState(false);
  const [loading,setLoading]=useState(false);
  const [error,setError]=useState("");
  const [message,setMessage]=useState("");
  const params=useMemo(()=>"?organisation="+organisationId+(branchId?"&branch="+branchId:""),[organisationId,branchId]);
  const query=params;
  const load=useCallback(async()=>{
    setLoading(true);
    try{
      const [f,e,r]=await Promise.all([
        api<Fee[]>("/supplier-bank-fees/"+query),
        api<Entry[]>("/bank-statement-entries/"+query),
        api<Refund[]>("/supplier-bank-fee-refunds/"+query)
      ]);
      setFees(f);setEntries(e);setRefunds(r);
    }catch(e){setError(e instanceof Error?e.message:"Bank charge refund register could not be refreshed.")}
    finally{setLoading(false);}
  },[query]);
  useEffect(()=>{void load()},[load]);
  const remaining=(fee:Fee)=>Math.max(0,Number(fee.amount)-refunds.filter(r=>r.fee===fee.id&&r.status==="confirmed").reduce((n,r)=>n+Number(r.amount),0));
  const eligible=fees.filter(f=>f.status==="confirmed"&&remaining(f)>0&&!refunds.some(r=>r.fee===f.id&&r.status==="pending"));
  const fee=eligible.find(f=>String(f.id)===feeId);
  const candidates=entries.filter(e=>fee&&e.direction==="credit"&&!e.matched&&e.branch===fee.branch
    &&e.bank_account===fee.bank_account&&Number(e.amount)>0&&Number(e.amount)<=remaining(fee)
    &&e.posted_on>=fee.bank_posted_on&&refundMemo(e.description,fee.bank_fee_reference));
  const picked=candidates.find(e=>String(e.id)===entryId);
  const totalRefunds=refunds.filter(r=>r.status==="confirmed").reduce((n,r)=>n+Number(r.amount),0);
  const pending=refunds.filter(r=>r.status==="pending").length;
  async function post<T>(path:string,body:object,success:string){
    setBusy(true);setError("");setMessage("");
    try{
      const result=await api<T>(path,{method:"POST",body:JSON.stringify(body)});
      await load();onChanged();setMessage(success);return result;
    }catch(e){setError(e instanceof Error?e.message:"Bank fee refund transaction failed.")}
    finally{setBusy(false);}
  }
  async function propose(e:React.FormEvent){
    e.preventDefault();
    if(!fee||!picked){setError("Choose a confirmed bank charge and an unclaimed incoming fee refund credit.");return;}
    const result=await post<Refund>("/supplier-bank-fee-refunds/",{
      fee:fee.id,bank_entry:picked.id,reason
    },"Incoming bank credit submitted for independent review. No journal or supplier payable has changed.");
    if(result){setFeeId("");setEntryId("");setReason("");}
  }
  async function decide(){
    if(!review)return;
    const result=await post<Refund>(`/supplier-bank-fee-refunds/${review.item.id}/decision/`,{
      decision:review.decision,reason:reviewNote,...(review.decision==="confirm"?{posting_date:postingDate}:{})
    },review.decision==="confirm"?
      "Bank refund posted against original bank-charge expense. Supplier accounts payable remains unchanged.":
      "Fee refund evidence rejected. No posting created.");
    if(result){setReview(null);setReviewNote("");}
  }
  return <section className="panel workflow-panel bank-review-panel bank-fee-panel">
    <div className="workflow-panel-top"><h3><Undo2 size={18}/> Bank charge refunds</h3><span>{pending} PENDING · {refunds.filter(r=>r.status==="confirmed").length} POSTED</span></div>
    <p className="bank-return-intro">For a refunded or reduced <strong>previously approved bank charge</strong>, import a distinct bank statement <strong>credit</strong>. It must cite the original fee debit reference. Independent HQ review posts <strong>bank asset debit / original bank-charge expense credit</strong>. This does not reverse a supplier payment or change supplier AP. Uploaded CSV is not authenticated by a bank API.</p>
    <div className="proc-credit-summary">
      <div className="proc-credit-metric"><span>Refunds awaiting review</span><strong>{pending}</strong></div>
      <div className="proc-credit-metric"><span>Confirmed charge refunds</span><strong>{money(totalRefunds)}</strong></div>
    </div>
    {error&&<div className="form-error workflow-note"><TriangleAlert size={16}/>{error}</div>}
    {message&&<div className="studio-success workflow-note"><CheckCircle2 size={16}/>{message}</div>}
    <div className="workflow-columns">
      <form className="workflow-form" onSubmit={propose}>
        <label>Original confirmed bank charge
          <select required value={feeId} onChange={e=>{setFeeId(e.target.value);setEntryId("")}}>
            <option value="">Choose a posted bank fee with refundable balance</option>
            {eligible.map(f=><option key={f.id} value={f.id}>{f.bank_fee_reference} · {f.supplier_name} · {money(remaining(f))} left</option>)}
          </select>
        </label>
        {fee&&<div className="proc-close-breakdown">
          <div><span>Original charge</span><strong>{money(fee.amount)}</strong></div>
          <div><span>Remaining refundable</span><strong>{money(remaining(fee))}</strong></div>
          <div><span>Expense ledger</span><strong>{fee.expense_account_name}</strong></div>
        </div>}
        <label>Separate, unclaimed bank credit
          <select required value={entryId} onChange={e=>setEntryId(e.target.value)} disabled={!fee}>
            <option value="">Choose incoming bank fee refund credit</option>
            {candidates.map(e=><option key={e.id} value={e.id}>{e.transaction_ref} · {e.posted_on} · {money(e.amount)}</option>)}
          </select>
        </label>
        {fee&&!candidates.length&&<div className="workflow-footnote"><TriangleAlert size={15}/> No eligible unclaimed incoming credit cites fee {fee.bank_fee_reference} and explicitly says refund, reversal, reimbursement, rebate or correction.</div>}
        {picked&&<div className="bank-match-source">
          <strong>{picked.transaction_ref}</strong><span>{picked.description}</span><small>Incoming bank credit · {picked.posted_on} · {money(picked.amount)}</small>
        </div>}
        <label>Reason and evidence explanation
          <textarea rows={3} required minLength={12} maxLength={500} value={reason}
            onChange={e=>setReason(e.target.value)} placeholder="Explain the original bank charge and why the bank reimbursed it"/>
        </label>
        <button type="submit" className="primary" disabled={busy||!fee||!picked||reason.trim().length<12}>
          <Undo2 size={16}/> Request independent fee refund review
        </button>
        <div className="workflow-footnote"><LockKeyhole size={15}/> A separate HQ reviewer must approve the incoming bank credit. No invoice or supplier-payment allocation changes.</div>
      </form>
      <div className="proc-list bank-return-list">
        {refunds.map(r=><article className="proc-card" key={r.id}>
          <div className="proc-card-head"><strong>{r.refund_reference}</strong>
            <span className={`workflow-status ${r.status==="confirmed"?"approved":r.status==="pending"?"pending":"rejected"}`}>{r.status==="confirmed"?"Refund posted":r.status}</span>
          </div>
          <small>Original bank fee {r.fee_reference} · {r.supplier_name}</small>
          <div className="proc-price"><strong>{money(r.amount)}</strong><span>{r.bank_posted_on}</span></div>
          <div className="proc-audit"><Banknote size={14}/>{r.bank_account_name} · Original fee {money(r.fee_amount)}</div>
          <div className="proc-audit">Expense restored: {r.expense_account_name} · Evidence SHA-256 {r.evidence_sha256.slice(0,16)}…</div>
          <div className="proc-audit">Imported by {r.evidence_imported_by} · Submitted by {r.submitted_by}</div>
          <div className="proc-card-detail">{r.reason}</div>
          {r.status==="confirmed"&&<div className="workflow-footnote"><BadgeCheck size={15}/> GL journal #{r.journal} corrects expense only; original fee journal #{r.original_fee_journal} remains unchanged.</div>}
          {r.decided_by&&<div className="proc-audit">Reviewed by {r.decided_by}{r.decision_note?" · "+r.decision_note:""}</div>}
          {r.status==="pending"&&canHQ&&![r.submitted_by,r.evidence_imported_by,r.original_fee_approver,r.original_fee_imported_by].includes(username)&&
            <div className="proc-actions">
              <button type="button" disabled={busy} onClick={()=>{setReview({item:r,decision:"confirm"});setReviewNote("");setPostingDate(today())}}>
                <BadgeCheck size={15}/> Review & post refund</button>
              <button type="button" disabled={busy} onClick={()=>{setReview({item:r,decision:"reject"});setReviewNote("")}}>Reject evidence</button>
            </div>}
        </article>)}
        {!loading&&!refunds.length&&<div className="section-empty"><Undo2 size={22}/><strong>No bank charge refunds recorded</strong><span>Evidence-linked bank refund decisions appear here.</span></div>}
      </div>
    </div>
    {review&&<div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget&&!busy)setReview(null)}}>
      <section className="modal workflow-decision-modal" role="dialog" aria-modal="true" aria-label="Independent bank charge refund review">
        <header className="modal-head"><div><small>INDEPENDENT HQ BANK REFUND REVIEW</small>
          <h2>{review.decision==="confirm"?"Confirm bank charge refund":"Reject incoming refund evidence"}</h2></div>
          <button type="button" className="icon-button" aria-label="Close" disabled={busy} onClick={()=>setReview(null)}><X size={18}/></button>
        </header>
        <div className="workflow-form">
          <p><strong>{review.item.refund_reference}</strong> · {money(review.item.amount)} · original fee {review.item.fee_reference}</p>
          <div className="workflow-footnote"><ShieldCheck size={15}/> Independently verify the original statement evidence and credit with the bank. Confirmation restores the bank balance and credits the original expense, not supplier AP.</div>
          {review.decision==="confirm"&&<label>Accounting posting date<input type="date" required max={today()}
            value={postingDate} onChange={e=>setPostingDate(e.target.value)}/></label>}
          <label>Independent evidence review notes
            <textarea rows={3} value={reviewNote} maxLength={500}
              onChange={e=>setReviewNote(e.target.value)} placeholder="Document the refund verification and decision"/>
          </label>
          <div className="workflow-decision-actions">
            <button className="secondary" type="button" disabled={busy} onClick={()=>setReview(null)}>Cancel</button>
            <button type="button" className="primary" disabled={busy||(review.decision==="reject"&&reviewNote.trim().length<8)}
              onClick={()=>void decide()}><FileCheck2 size={16}/>
              {review.decision==="confirm"?"Confirm & post fee refund":"Reject refund evidence"}
            </button>
          </div>
        </div>
      </section>
    </div>}
  </section>;
}
