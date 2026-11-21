"use client";
import {useCallback,useEffect,useMemo,useState} from "react";
import {BadgeCheck,Banknote,CheckCircle2,FileCheck2,LockKeyhole,Receipt,RefreshCw,ShieldCheck,TriangleAlert,X} from "lucide-react";

type Reconciliation={id:number;branch:number;plan_reference:string;supplier_name:string;bank_transaction_ref:string;bank_account:number;bank_posted_on:string;amount:string;status:string;decided_by:string|null;journal:number|null};
type Entry={id:number;branch:number;bank_account:number;transaction_ref:string;posted_on:string;amount:string;direction:string;description:string;matched:boolean};
type LedgerAccount={id:number;code:string;name:string;type:string;active:boolean;posting_allowed:boolean};
type BankFee={id:number;organisation:number;branch:number;reconciliation:number;plan:number;plan_reference:string;supplier_name:string;original_journal:number;original_bank_debit:string;bank_fee_entry:number;bank_fee_reference:string;bank_account:number;bank_account_name:string;evidence_sha256:string;evidence_imported_by:string;bank_posted_on:string;amount:string;expense_account:number;expense_account_name:string;reason:string;status:"pending"|"confirmed"|"rejected";submitted_by:string;decided_by:string|null;decided_at:string|null;decision_note:string;posting_date:string|null;journal:number|null;evidence_basis:string;supplier_ap_affected:boolean};
type Props={organisationId:number;branchId:number|null;canHQ:boolean;username:string;onChanged:()=>void};
const cash=(v:string|number)=>"₵"+Number(v||0).toLocaleString("en-GH",{minimumFractionDigits:2,maximumFractionDigits:2});
const today=()=>new Date().toISOString().slice(0,10);
const csrf=()=>{const m=typeof document==="undefined"?null:document.cookie.match(/(?:^|; )csrftoken=([^;]*)/);return m?decodeURIComponent(m[1]):""};
async function api<T>(url:string,options?:RequestInit):Promise<T>{
  const response=await fetch("/api/v1"+url,{credentials:"same-origin",cache:"no-store",...options,
    headers:{...(options?.body?{"Content-Type":"application/json","X-CSRFToken":csrf()}:{}),...options?.headers}});
  let body:unknown=null;try{body=await response.json()}catch{}
  if(!response.ok){
    if(body&&typeof body==="object")throw new Error(Object.entries(body as Record<string,unknown>).map(([k,v])=>k+": "+(Array.isArray(v)?v.join("; "):String(v))).join(" · "));
    throw new Error("Bank charge review failed (HTTP "+response.status+").");
  }
  return body as T;
}
const containsFee=(s:string)=>/\b(fee|fees|charge|charges|commission|levy)\b/i.test(s);

export default function BankFeesStudio({organisationId,branchId,canHQ,username,onChanged}:Props){
  const [settlements,setSettlements]=useState<Reconciliation[]>([]);
  const [entries,setEntries]=useState<Entry[]>([]);
  const [accounts,setAccounts]=useState<LedgerAccount[]>([]);
  const [fees,setFees]=useState<BankFee[]>([]);
  const [selected,setSelected]=useState("");
  const [bankEntry,setBankEntry]=useState("");
  const [expense,setExpense]=useState("");
  const [reason,setReason]=useState("");
  const [loading,setLoading]=useState(false);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [message,setMessage]=useState("");
  const [review,setReview]=useState<{item:BankFee;decision:"confirm"|"reject"}|null>(null);
  const [reviewNote,setReviewNote]=useState("");
  const [postingDate,setPostingDate]=useState(today());
  const params=useMemo(()=>"?organisation="+organisationId+(branchId?"&branch="+branchId:""),[organisationId,branchId]);
  const load=useCallback(async()=>{
    setLoading(true);
    try{
      const [r,e,a,f]=await Promise.all([
        api<Reconciliation[]>("/supplier-payment-reconciliations/"+params),
        api<Entry[]>("/bank-statement-entries/"+params),
        api<LedgerAccount[]>("/ledger-accounts/?organisation="+organisationId),
        api<BankFee[]>("/supplier-bank-fees/"+params)
      ]);
      setSettlements(r);setEntries(e);setAccounts(a);setFees(f);
    }catch(e){setError(e instanceof Error?e.message:"Bank fee evidence register cannot be refreshed.")}
    finally{setLoading(false)}
  },[params,organisationId]);
  useEffect(()=>{void load()},[load]);
  const payment=settlements.find(r=>String(r.id)===selected&&r.status==="confirmed");
  const available=entries.filter(e=>payment&&e.direction==="debit"&&!e.matched
    &&e.branch===payment.branch&&e.bank_account===payment.bank_account
    &&Number(e.amount)>0&&Number(e.amount)<=Number(payment.amount)
    &&e.posted_on>=payment.bank_posted_on
    &&e.description.toUpperCase().includes(payment.bank_transaction_ref.toUpperCase())
    &&containsFee(e.description));
  const chosen=available.find(e=>String(e.id)===bankEntry);
  const expenseAccounts=accounts.filter(a=>a.active&&a.posting_allowed&&a.type==="expense");
  const pending=fees.filter(f=>f.status==="pending").length;
  const postedTotal=fees.filter(f=>f.status==="confirmed").reduce((x,f)=>x+Number(f.amount),0);
  async function post<T>(url:string,body:object,success:string){
    setBusy(true);setError("");setMessage("");
    try{
      const result=await api<T>(url,{method:"POST",body:JSON.stringify(body)});
      await load();onChanged();setMessage(success);return result;
    }catch(e){setError(e instanceof Error?e.message:"The bank charge operation could not be completed.")}
    finally{setBusy(false)}
  }
  async function propose(event:React.FormEvent){
    event.preventDefault();
    if(!payment||!chosen||!expense){setError("Choose a source payment, unclaimed separate bank fee debit and expense ledger.");return}
    const outcome=await post<BankFee>("/supplier-bank-fees/",{
      reconciliation:payment.id,bank_entry:chosen.id,
      expense_account:Number(expense),reason
    },"Bank charge evidence submitted for independent review. No journal or payable balance has changed.");
    if(outcome){setSelected("");setBankEntry("");setExpense("");setReason("")}
  }
  async function decide(){
    if(!review)return;
    const result=await post<BankFee>(`/supplier-bank-fees/${review.item.id}/decision/`,{
      decision:review.decision,reason:reviewNote,
      ...(review.decision==="confirm"?{posting_date:postingDate}:{})
    },review.decision==="confirm"?
      "Bank charge posted separately as expense debit and bank credit, without changing supplier accounts payable.":
      "Bank fee evidence rejected; no ledger posting created.");
    if(result){setReview(null);setReviewNote("")}
  }
  return <section className="panel workflow-panel bank-review-panel bank-fee-panel">
    <div className="workflow-panel-top">
      <h3><Receipt size={18}/> Supplier payment bank charges</h3>
      <span>{pending} PENDING · {fees.filter(f=>f.status==="confirmed").length} POSTED</span>
    </div>
    <p className="bank-return-intro">Import the original separate <strong>bank fee debit</strong> using the statement evidence form above. This charge is not another supplier payment: independent HQ approval posts <strong>bank-fee expense debit / bank asset credit</strong>, without changing supplier payables. Encrypted manual CSV evidence is <strong>not authenticated by a bank API</strong>.</p>
    <div className="proc-credit-summary">
      <div className="proc-credit-metric"><span>Pending independent reviews</span><strong>{pending}</strong></div>
      <div className="proc-credit-metric"><span>Confirmed source-linked bank charges</span><strong>{cash(postedTotal)}</strong></div>
    </div>
    {error&&<div className="form-error workflow-note"><TriangleAlert size={16}/>{error}</div>}
    {message&&<div className="studio-success workflow-note"><CheckCircle2 size={16}/>{message}</div>}
    <div className="workflow-columns">
      <form className="workflow-form" onSubmit={propose}>
        <label>Original confirmed supplier payment
          <select required value={selected} onChange={e=>{setSelected(e.target.value);setBankEntry("")}}>
            <option value="">Choose a posted supplier bank payout</option>
            {settlements.filter(r=>r.status==="confirmed").map(r=>
              <option value={r.id} key={r.id}>{r.plan_reference} · {r.supplier_name} · {cash(r.amount)}</option>)}
          </select>
        </label>
        {payment&&<div className="proc-close-breakdown">
          <div><span>Original bank transfer</span><strong>{payment.bank_transaction_ref}</strong></div>
          <div><span>Original amount</span><strong>{cash(payment.amount)}</strong></div>
          <div><span>Original journal</span><strong>#{payment.journal}</strong></div>
        </div>}
        <label>Unclaimed, separate bank statement charge debit
          <select required value={bankEntry} onChange={e=>setBankEntry(e.target.value)} disabled={!payment}>
            <option value="">Choose an actual bank fee debit</option>
            {available.map(e=><option key={e.id} value={e.id}>{e.transaction_ref} · {e.posted_on} · {cash(e.amount)}</option>)}
          </select>
        </label>
        {payment&&!available.length&&<div className="workflow-footnote"><TriangleAlert size={15}/> No available fee debit cites the original bank reference. The new debit's description must identify the transfer and say fee, charge, commission or levy.</div>}
        {chosen&&<div className="bank-match-source">
          <strong>{chosen.transaction_ref}</strong><span>{chosen.description}</span>
          <small>Separate bank outflow · {chosen.posted_on} · {cash(chosen.amount)}</small>
        </div>}
        <label>Expense account for bank charges
          <select required value={expense} onChange={e=>setExpense(e.target.value)}>
            <option value="">Choose bank charge expense account</option>
            {expenseAccounts.map(a=><option key={a.id} value={a.id}>{a.code} · {a.name}</option>)}
          </select>
        </label>
        <label>Reason and bank evidence explanation
          <textarea rows={3} required minLength={12} maxLength={500} value={reason}
            onChange={e=>setReason(e.target.value)}
            placeholder="Why this bank charge relates to the selected outgoing supplier transfer"/>
        </label>
        <button type="submit" className="primary" disabled={busy||!payment||!chosen||!expense||reason.trim().length<12}>
          <Receipt size={15}/> Request independent bank-charge review
        </button>
        <div className="workflow-footnote"><LockKeyhole size={16}/> Requests cannot post money or change supplier AP. A separate reviewer must approve the actual bank debit and expense account.</div>
      </form>
      <div className="proc-list bank-return-list">
        {fees.map(f=><article className="proc-card" key={f.id}>
          <div className="proc-card-head">
            <strong>{f.bank_fee_reference}</strong>
            <span className={`workflow-status ${f.status==="confirmed"?"approved":f.status==="pending"?"pending":"rejected"}`}>{f.status==="confirmed"?"Expense posted":f.status}</span>
          </div>
          <small>{f.plan_reference} · {f.supplier_name}</small>
          <div className="proc-price"><strong>{cash(f.amount)}</strong><span>{f.bank_posted_on}</span></div>
          <div className="proc-audit"><Banknote size={14}/>{f.bank_account_name} · Original {f.original_bank_debit}</div>
          <div className="proc-audit">Expense account: {f.expense_account_name} · SHA-256 {f.evidence_sha256.slice(0,16)}…</div>
          <div className="proc-audit">Imported by {f.evidence_imported_by} · Submitted by {f.submitted_by}</div>
          <div className="proc-card-detail">{f.reason}</div>
          {f.status==="confirmed"&&<div className="workflow-footnote"><BadgeCheck size={15}/> Independent GL journal #{f.journal}. Bank charge is an expense and does not reduce supplier AP.</div>}
          {f.decided_by&&<div className="proc-audit">Reviewed by {f.decided_by}{f.decision_note?" · "+f.decision_note:""}</div>}
          {f.status==="pending"&&canHQ&&
            ![f.submitted_by,f.evidence_imported_by,settlements.find(r=>r.id===f.reconciliation)?.decided_by].includes(username)&&
            <div className="proc-actions">
              <button type="button" disabled={busy} onClick={()=>{setReview({item:f,decision:"confirm"});setReviewNote("");setPostingDate(today())}}>
                <BadgeCheck size={15}/> Review & post expense
              </button>
              <button type="button" disabled={busy} onClick={()=>{setReview({item:f,decision:"reject"});setReviewNote("")}}>Reject charge</button>
            </div>}
        </article>)}
        {!loading&&!fees.length&&<div className="section-empty">
          <Receipt size={22}/><strong>No bank charges recorded</strong>
          <span>Source-linked bank fee evidence and posted expense journals appear here.</span>
        </div>}
      </div>
    </div>
    {review&&<div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget&&!busy)setReview(null)}}>
      <section className="modal workflow-decision-modal" role="dialog" aria-modal="true" aria-label="Independent bank charge review">
        <header className="modal-head"><div><small>HQ FINANCIAL EVIDENCE REVIEW</small>
          <h2>{review.decision==="confirm"?"Confirm bank charge expense":"Reject bank charge evidence"}</h2></div>
          <button type="button" aria-label="Close" className="icon-button" disabled={busy} onClick={()=>setReview(null)}><X size={18}/></button>
        </header>
        <div className="workflow-form">
          <p><strong>{review.item.bank_fee_reference}</strong> · {cash(review.item.amount)} · {review.item.expense_account_name}</p>
          <div className="workflow-footnote"><ShieldCheck size={16}/> Verify the fee on the originating bank statement independently. Confirmation debits expense and credits bank. Supplier liabilities remain unchanged. Source CSV is not bank-API authenticated.</div>
          {review.decision==="confirm"&&<label>Accounting posting date<input required type="date" max={today()}
            value={postingDate} onChange={e=>setPostingDate(e.target.value)}/></label>}
          <label>Independent evidence review notes
            <textarea rows={3} value={reviewNote} maxLength={500}
              onChange={e=>setReviewNote(e.target.value)} placeholder="Document charge evidence, decision and exception checks"/>
          </label>
          <div className="workflow-decision-actions">
            <button className="secondary" type="button" disabled={busy} onClick={()=>setReview(null)}>Cancel</button>
            <button type="button" className="primary" disabled={busy||(review.decision==="reject"&&reviewNote.trim().length<8)}
              onClick={()=>void decide()}><FileCheck2 size={16}/>
              {review.decision==="confirm"?"Confirm & post bank charge":"Reject evidence"}
            </button>
          </div>
        </div>
      </section>
    </div>}
  </section>;
}
