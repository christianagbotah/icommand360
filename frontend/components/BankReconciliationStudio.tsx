"use client";
import {useCallback,useEffect,useMemo,useState} from "react";
import {BadgeCheck,Banknote,CheckCircle2,ChevronRight,ClipboardCheck,FileCheck2,FileDown,FileUp,LockKeyhole,RefreshCw,ShieldCheck,TriangleAlert,Wallet,X} from "lucide-react";
import BankReturnsStudio from "./BankReturnsStudio";
import BankFeesStudio from "./BankFeesStudio";
import BankFeeRefundsStudio from "./BankFeeRefundsStudio";
import BankExceptionDashboard from "./BankExceptionDashboard";

type Branch={id:number;name:string;status:string};
type Account={id:number;code:string;name:string;type:string;active:boolean;posting_allowed:boolean};
type Statement={id:number;organisation:number;branch:number;bank_account:number;bank_account_code:string;bank_account_name:string;source_label:string;source_filename:string;sha256:string;row_count:number;imported_by:string;imported_at:string;source:string};
type Entry={id:number;organisation:number;branch:number;statement:number;bank_account:number;transaction_ref:string;posted_on:string;direction:"debit"|"credit";amount:string;description:string;matched:boolean;matched_plan:number|null};
type Plan={id:number;organisation:number;branch:number;branch_name:string;supplier:number;supplier_name:string;reference:string;status:string;channel:string;decided_by:string|null;total:string};
type Reconciliation={id:number;organisation:number;branch:number;plan:number;plan_reference:string;supplier_name:string;bank_entry:number;statement_reference:string;bank_transaction_ref:string;bank_account:number;bank_account_name:string;evidence_imported_by:string;statement_sha256:string;amount:string;bank_posted_on:string;status:"pending"|"confirmed"|"rejected";submitted_by:string;decided_by:string|null;decided_at:string|null;decision_note:string;journal:number|null;posting_date:string|null;reconciliation_basis:string;bank_return_confirmed:boolean;bank_return_pending:boolean;returned_total:string;};
type Props={organisationId:number;branchId:number|null;branches:Branch[];username:string;canFinance:boolean;canHQ:boolean;onChanged:()=>void};
const money=(value:string|number)=>"₵"+Number(value||0).toLocaleString("en-GH",{minimumFractionDigits:2,maximumFractionDigits:2});
const today=()=>new Date().toISOString().slice(0,10);
function cookie(){const m=typeof document==="undefined"?null:document.cookie.match(/(?:^|; )csrftoken=([^;]*)/);return m?decodeURIComponent(m[1]):""}
async function api<T>(endpoint:string,opts?:RequestInit):Promise<T>{
  const response=await fetch("/api/v1"+endpoint,{credentials:"same-origin",cache:"no-store",...opts,
    headers:{...(opts?.body?{"X-CSRFToken":cookie()}:{}),
      ...(opts?.body && !(opts.body instanceof FormData)?{"Content-Type":"application/json"}:{}),
      ...(opts?.headers||{})}});
  let body:unknown;try{body=await response.json()}catch{body=null}
  if(!response.ok){
    if(body&&typeof body==="object")throw new Error(Object.entries(body as Record<string,unknown>).map(([k,v])=>k+": "+(Array.isArray(v)?v.join("; "):String(v))).join(" · "));
    throw new Error("Statement validation failed (HTTP "+response.status+")");
  }
  return body as T;
}
export default function BankReconciliationStudio({organisationId,branchId,branches,username,canFinance,canHQ,onChanged}:Props){
  const [accounts,setAccounts]=useState<Account[]>([]);
  const [statements,setStatements]=useState<Statement[]>([]);
  const [entries,setEntries]=useState<Entry[]>([]);
  const [plans,setPlans]=useState<Plan[]>([]);
  const [reviews,setReviews]=useState<Reconciliation[]>([]);
  const [selectedBranch,setSelectedBranch]=useState(branchId?String(branchId):"");
  const [bankAccount,setBankAccount]=useState("");
  const [sourceLabel,setSourceLabel]=useState("");
  const [csvFile,setCsvFile]=useState<File|null>(null);
  const [planId,setPlanId]=useState("");
  const [entryId,setEntryId]=useState("");
  const [loading,setLoading]=useState(false);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [success,setSuccess]=useState("");
  const [review,setReview]=useState<{item:Reconciliation;decision:"confirm"|"reject"}|null>(null);
  const [postingDate,setPostingDate]=useState(today());
  const [reviewReason,setReviewReason]=useState("");
  const params=useMemo(()=>"?organisation="+organisationId+(branchId?"&branch="+branchId:""),[organisationId,branchId]);
  const load=useCallback(async()=>{
    setLoading(true);setError("");
    try{
      const [a,b,e,p,r]=await Promise.all([
        api<Account[]>("/ledger-accounts/?organisation="+organisationId),
        api<Statement[]>("/bank-statement-imports/"+params),
        api<Entry[]>("/bank-statement-entries/"+params),
        api<Plan[]>("/supplier-payment-plans/"+params),
        api<Reconciliation[]>("/supplier-payment-reconciliations/"+params)
      ]);
      setAccounts(a);setStatements(b);setEntries(e);setPlans(p);setReviews(r);
    }catch(e){setError(e instanceof Error?e.message:"Unable to load bank reconciliation records.")}
    finally{setLoading(false)}
  },[organisationId,params]);
  useEffect(()=>{void load()},[load]);
  useEffect(()=>{
    setSelectedBranch(branchId?String(branchId):"");
    setPlanId("");setEntryId("");
  },[organisationId,branchId]);
  const bankAccounts=accounts.filter(a=>a.type==="asset"&&a.active&&a.posting_allowed&&(a.name.toLowerCase().includes("bank")||a.code.startsWith("1010")));
  const activePlans=plans.filter(p=>p.status==="approved"&&p.channel==="bank_transfer");
  const chosen=activePlans.find(p=>String(p.id)===planId);
  const matchingEntries=entries.filter(e=>e.direction==="debit"&&!e.matched&&chosen&&e.branch===chosen.branch&&e.amount===chosen.total&&e.description.toUpperCase().includes(chosen.reference.toUpperCase()));
  const candidate=matchingEntries.find(e=>String(e.id)===entryId);
  const reviewCount=reviews.filter(r=>r.status==="pending").length;
  const settled=reviews.filter(r=>r.status==="confirmed").reduce((sum,r)=>sum+Number(r.amount),0);
  async function send<T>(endpoint:string,body:object|string|FormData,message:string){
    setBusy(true);setError("");setSuccess("");
    try{
      const response=await api<T>(endpoint,{method:"POST",body:body instanceof FormData?body:typeof body==="string"?body:JSON.stringify(body)});
      await load();onChanged();setSuccess(message);return response;
    }catch(e){setError(e instanceof Error?e.message:"Could not process bank evidence.")}finally{setBusy(false)}
  }
  async function upload(e:React.FormEvent){
    e.preventDefault();
    if(!csvFile){setError("Select the original CSV export from the financial institution.");return;}
    if(csvFile.size>262144){setError("The bank statement CSV must be no larger than 256 KB.");return;}
    const body=new FormData();
    body.set("organisation",String(organisationId));
    body.set("branch",selectedBranch);
    body.set("bank_account",bankAccount);
    body.set("source_label",sourceLabel);
    body.set("statement_file",csvFile,csvFile.name);
    const result=await send<Statement>("/bank-statement-imports/",body,"Statement evidence saved for independent manual review. It is not verified by a bank API and no invoice was paid.");
    if(result){setCsvFile(null);setSourceLabel("");}
  }
  async function propose(e:React.FormEvent){
    e.preventDefault();
    if(!chosen||!candidate){setError("Select a matching approved plan and actual outgoing bank debit.");return;}
    const result=await send<Reconciliation>("/supplier-payment-reconciliations/",{plan:chosen.id,bank_entry:candidate.id},
      "Bank debit matched for independent HQ review only. No AP settlement has been posted.");
    if(result){setPlanId("");setEntryId("");}
  }
  async function decide(){
    if(!review)return;
    const result=await send<Reconciliation>(`/supplier-payment-reconciliations/${review.item.id}/decision/`,{
      decision:review.decision,
      reason:reviewReason,
      ...(review.decision==="confirm"?{posting_date:postingDate}:{})
    },review.decision==="confirm"?
      "Independently attested statement debit posted: AP debited, bank credited, with the original source invoice preserved.":
      "Bank evidence rejected. The supplier invoice remains unpaid.");
    if(result){setReview(null);setReviewReason("");}
  }
  if(!canFinance)return <div className="workflow-empty"><LockKeyhole size={19}/> Bank reconciliation requires an authorized finance role.</div>;
  return <div className="bank-reconcile-studio">
    <section className="proc-credit-header"><div>
      <h3>Statement evidence and supplier-payment reconciliation</h3>
      <p>Import a genuine bank-exported CSV, link an outgoing debit to an approved supplier remittance, then request separate HQ review. <strong>Uploaded files are not verified by any live bank API.</strong> Confirmation records an independently attested payment and its balanced payable/bank journal.</p>
    </div><button type="button" className="secondary proc-credit-refresh" disabled={busy||loading} onClick={()=>void load()}>
      <RefreshCw size={16}/>{loading?"Refreshing…":"Refresh"}</button></section>
    <div className="proc-credit-summary">
      <div className="proc-credit-metric"><span>Shown statement imports</span><strong>{statements.length}</strong></div>
      <div className="proc-credit-metric"><span>Shown pending HQ bank reviews</span><strong>{reviewCount}</strong></div>
      <div className="proc-credit-metric"><span>Original reconciled bank debits · before returns</span><strong>{money(settled)}</strong></div>
    </div>
    {error&&<div className="form-error workflow-note"><TriangleAlert size={16}/>{error}</div>}
    {success&&<div className="studio-success workflow-note"><CheckCircle2 size={16}/>{success}</div>}
    <BankExceptionDashboard organisationId={organisationId} branchId={branchId} bankAccounts={accounts}/>
    <div className="workflow-columns">
      <section className="panel workflow-panel">
        <div className="workflow-panel-top"><h3><FileUp size={18}/> Import bank-export evidence</h3><span>PRIVATE ORIGINAL CSV</span></div>
        <form className="workflow-form" onSubmit={upload}>
          <p>Upload a UTF-8 CSV exported from the bank portal, not a typed reference. The original CSV is encrypted with AES-256-GCM before storage; its SHA-256 digest remains available for audit. The encryption key stays outside PostgreSQL and Git. Every bank transaction reference can be imported only once per account.</p>
          <label>Operating branch<select required value={selectedBranch} onChange={e=>{setSelectedBranch(e.target.value);setPlanId("");setEntryId("");}} disabled={branchId!==null}>
            <option value="">Select branch</option>
            {branches.filter(b=>b.status==="active"&&(!branchId||b.id===branchId)).map(b=><option key={b.id} value={b.id}>{b.name}</option>)}
          </select></label>
          <label>Bank ledger asset account<select required value={bankAccount} onChange={e=>setBankAccount(e.target.value)}>
            <option value="">Choose a configured bank asset account</option>
            {bankAccounts.map(a=><option key={a.id} value={a.id}>{a.code} · {a.name}</option>)}
          </select></label>
          <label>Statement evidence identifier<input required value={sourceLabel} minLength={8} maxLength={130}
            onChange={e=>setSourceLabel(e.target.value)} placeholder="e.g. Bank official statement export / November"/></label>
          <label>Original statement CSV<input required type="file" accept=".csv,text/csv"
            onChange={e=>setCsvFile(e.target.files?.[0]||null)}/></label>
          <div className="bank-csv-spec"><strong>Original source CSV · encrypted evidence · exact column order:</strong><code>transaction_ref,posted_on,direction,amount,description</code>
            <span>Use ISO dates (YYYY-MM-DD), direction debit or credit, a unique reference, and Ghana cedi amounts using two decimals. The outgoing debit memo must contain your exact payment-plan reference.</span>
          </div>
          <button type="submit" className="primary" disabled={busy||!selectedBranch||!bankAccount||!csvFile}>
            <FileUp size={16}/> Import evidence · No payment posted</button>
          <div className="workflow-footnote"><ShieldCheck size={16}/> AES-256-GCM protects stored evidence, but does not prove bank authenticity. Use only original bank-exported files and an independent reviewer.</div>
        </form>
      </section>
      <section className="panel workflow-panel">
        <div className="workflow-panel-top"><h3><ClipboardCheck size={18}/> Match bank debit to approved plan</h3><span>NO AUTO-POSTING</span></div>
        <form className="workflow-form" onSubmit={propose}>
          <p>Select a bank-transfer instruction already approved by HQ. Only an unused outgoing statement debit with the exact amount, company/branch and matching remittance reference is eligible.</p>
          <label>Approved payment plan<select required value={planId} onChange={e=>{setPlanId(e.target.value);setEntryId("");}}>
            <option value="">Choose unexecuted approved bank-transfer plan</option>
            {activePlans.map(p=><option key={p.id} value={p.id}>{p.reference} · {p.supplier_name} · {money(p.total)}</option>)}
          </select></label>
          {chosen&&<div className="proc-close-breakdown">
            <div><span>Supplier</span><strong>{chosen.supplier_name}</strong></div>
            <div><span>Expected debit</span><strong>{money(chosen.total)}</strong></div>
            <div><span>Plan reference</span><strong>{chosen.reference}</strong></div>
          </div>}
          <label>Matching bank statement debit<select required value={entryId} onChange={e=>setEntryId(e.target.value)} disabled={!chosen}>
            <option value="">{!chosen?"Choose an approved plan first":"Select imported outgoing debit"}</option>
            {matchingEntries.map(e=><option key={e.id} value={e.id}>{e.transaction_ref} · {e.posted_on} · {money(e.amount)}</option>)}
          </select></label>
          {chosen&&!matchingEntries.length&&<div className="workflow-footnote"><TriangleAlert size={15}/> No unused matching outgoing bank debit. Check the original statement export, amount and payment reference.</div>}
          {candidate&&<div className="bank-match-source">
            <strong>{candidate.transaction_ref}</strong><span>{candidate.description}</span><small>Bank statement debit · {candidate.posted_on}</small>
          </div>}
          <button className="primary" type="submit" disabled={busy||!candidate}>
            <ChevronRight size={16}/> Submit bank match for HQ review</button>
          <div className="workflow-footnote"><LockKeyhole size={16}/> Submitting a match cannot alter AP, create a bank transfer or post a GL entry.</div>
        </form>
      </section>
    </div>
    <section className="panel workflow-panel bank-review-panel">
      <div className="workflow-panel-top"><h3><FileCheck2 size={18}/> Source evidence and independent settlement register</h3>
        <span>{reviewCount} AWAITING REVIEW</span></div>
      <div className="bank-evidence-grid">
        {reviews.map(r=><article className="proc-card" key={r.id}>
          <div className="proc-card-head"><strong>{r.plan_reference}</strong>
            <span className={`workflow-status ${r.status==="confirmed"?"approved":r.status==="pending"?"pending":"rejected"}`}>
              {r.status==="confirmed"?"Statement-reconciled":r.status.replaceAll("_"," ")}</span></div>
          <div className="proc-card-detail">{r.supplier_name} · {r.bank_account_name}</div>
          <div className="proc-price"><strong>{money(r.amount)}</strong><span>{r.bank_posted_on}</span></div>
          <div className="proc-audit"><Banknote size={14}/>{r.bank_transaction_ref} · {r.statement_reference}</div>
          <div className="proc-audit"><FileCheck2 size={14}/> Evidence SHA-256 {r.statement_sha256.slice(0,16)}…</div>
          <div className="proc-audit">Evidence imported by {r.evidence_imported_by}; match submitted by {r.submitted_by}</div>
          {r.status==="confirmed"&&<div className="workflow-footnote"><BadgeCheck size={15}/> GL journal #{r.journal} · manually attested, not authenticated through a bank API</div>}
          {r.bank_return_confirmed&&<div className="workflow-footnote"><RefreshCw size={15}/> Part or all of this original bank debit was returned through independently reviewed credits ({money(r.returned_total)} returned). Original and correcting GL journals remain auditable below.</div>}
          {r.bank_return_pending&&<div className="workflow-footnote"><LockKeyhole size={15}/> Incoming bank credit return awaits separate HQ review; the original payment still reduces AP.</div>}
          {r.decided_by&&<div className="proc-audit">Reviewed by {r.decided_by}{r.decision_note?" · "+r.decision_note:""}</div>}
          <div className="proc-actions">
            {r.status==="pending"&&canHQ&&![r.submitted_by,r.evidence_imported_by,plans.find(p=>p.id===r.plan)?.decided_by].includes(username)&&<>
              <button type="button" disabled={busy} onClick={()=>{setReview({item:r,decision:"confirm"});setReviewReason("");setPostingDate(today())}}>
                <BadgeCheck size={15}/> Review & post</button>
              <button type="button" disabled={busy} onClick={()=>{setReview({item:r,decision:"reject"});setReviewReason("");}}>Reject match</button>
            </>}
          </div>
        </article>)}
        {!loading&&!reviews.length&&<div className="section-empty"><FileDown size={23}/><strong>No reconciliation requests</strong><span>Import evidence and match a bank debit to an approved supplier instruction.</span></div>}
      </div>
    </section>
    <BankReturnsStudio organisationId={organisationId} branchId={branchId}
      canHQ={canHQ} username={username} onChanged={()=>void load()}/>
    <BankFeesStudio organisationId={organisationId} branchId={branchId}
      canHQ={canHQ} username={username} onChanged={()=>void load()}/>
    <BankFeeRefundsStudio organisationId={organisationId} branchId={branchId}
      canHQ={canHQ} username={username} onChanged={()=>void load()}/>
    <section className="panel workflow-panel bank-source-panel">
      <div className="workflow-panel-top"><h3><FileCheck2 size={17}/> Evidence provenance</h3><span>{statements.length} IMPORTS</span></div>
      {statements.slice(0,15).map(s=><div className="bank-evidence-source" key={s.id}>
        <div><strong>{s.source_label}</strong><small>{s.source_filename} · {s.row_count} transactions · Imported by {s.imported_by}</small></div>
        <code title={s.sha256}>SHA-256 {s.sha256.slice(0,18)}…</code>
      </div>)}
      {!statements.length&&<p>No original bank-exported evidence has been submitted for this branch.</p>}
    </section>
    {review&&<div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget&&!busy)setReview(null)}}>
      <section className="modal workflow-decision-modal" role="dialog" aria-modal="true" aria-label="Independently review bank statement match">
        <header className="modal-head"><div><small>INDEPENDENT HQ EVIDENCE REVIEW</small><h2>{review.decision==="confirm"?"Confirm bank statement reconciliation":"Reject bank evidence match"}</h2></div>
          <button type="button" className="icon-button" aria-label="Close" onClick={()=>setReview(null)} disabled={busy}><X size={18}/></button></header>
        <div className="workflow-form">
          <p><strong>{review.item.plan_reference}</strong> · {review.item.bank_transaction_ref} · {money(review.item.amount)}</p>
          <div className="workflow-footnote"><ShieldCheck size={16}/> Manually confirm that this genuine bank statement export independently demonstrates the outgoing payment. This is not an authenticated bank API confirmation.</div>
          {review.decision==="confirm"&&<label>GL posting date<input type="date" required max={today()}
            value={postingDate} onChange={e=>setPostingDate(e.target.value)}/></label>}
          <label>Review notes<textarea rows={3} maxLength={500} value={reviewReason}
            onChange={e=>setReviewReason(e.target.value)} placeholder="Explain evidence verification, or reason for rejection"/></label>
          <div className="workflow-decision-actions">
            <button type="button" className="secondary" disabled={busy} onClick={()=>setReview(null)}>Cancel</button>
            <button type="button" className="primary" disabled={busy||(review.decision==="reject"&&reviewReason.trim().length<8)}
              onClick={()=>void decide()}><FileCheck2 size={16}/> {review.decision==="confirm"?"Confirm & post AP/bank journal":"Reject evidence"}</button>
          </div>
        </div>
      </section>
    </div>}
  </div>;
}
