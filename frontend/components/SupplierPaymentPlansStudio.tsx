"use client";
import {useCallback,useEffect,useMemo,useState} from "react";
import {ArrowRight,BadgeCheck,CheckCircle2,CircleAlert,ClipboardCheck,Clock3,FileCheck2,LockKeyhole,RefreshCw,ShieldCheck,Wallet,X} from "lucide-react";

type AgingInvoice={
  invoice:number; supplier:number;supplier_name:string;branch:number;branch_name:string;
  invoice_number:string;due_date:string;unpaid_balance:string;posted_credits:string
};
type Aging={invoices:AgingInvoice[];totals:{outstanding:string};as_of:string};
type Allocation={id:number;invoice:number;invoice_number:string;amount:string};
type PaymentPlan={
  id:number;organisation:number;branch:number;branch_name:string;supplier:number;supplier_name:string;
  reference:string;purpose:string;channel:string;planned_date:string;total:string;
  status:"pending"|"approved"|"rejected"|"cancelled"|"requires_review"|"settled"|"partially_returned"|"reversed";
  submitted_by:string;decided_by:string|null;decided_at:string|null;decision_note:string;
  allocations:Allocation[];executed:boolean;bank_reconciled:boolean;ledger_posted:boolean;bank_reversed:boolean;bank_partially_returned:boolean;bank_api_verified:boolean;settlement_basis:string|null
};
type Props={organisationId:number;branchId:number|null;username:string;canFinance:boolean;canHQ:boolean;onChanged:()=>void};
const money=(v:number|string)=>"₵"+Number(v||0).toLocaleString("en-GH",{minimumFractionDigits:2,maximumFractionDigits:2});
const currentDay=()=>new Date().toISOString().slice(0,10);
function cookie(){const m=typeof document==="undefined"?null:document.cookie.match(/(?:^|; )csrftoken=([^;]*)/);return m?decodeURIComponent(m[1]):""}
async function api<T>(path:string,opts?:RequestInit):Promise<T>{
  const response=await fetch("/api/v1"+path,{credentials:"same-origin",cache:"no-store",...opts,
    headers:{...(opts?.body?{"Content-Type":"application/json","X-CSRFToken":cookie()}:{}),...(opts?.headers||{})}});
  let body:unknown=null;try{body=await response.json()}catch{}
  if(!response.ok){
    if(body&&typeof body==="object"){
      throw new Error(Object.entries(body as Record<string,unknown>).map(([k,v])=>k+": "+(Array.isArray(v)?v.join("; "):String(v))).join(" · "));
    }
    throw new Error("Payment instruction failed (HTTP "+response.status+").");
  }
  return body as T;
}
export default function SupplierPaymentPlansStudio({organisationId,branchId,username,canFinance,canHQ,onChanged}:Props){
  const [invoices,setInvoices]=useState<AgingInvoice[]>([]);
  const [plans,setPlans]=useState<PaymentPlan[]>([]);
  const [selectedGroup,setSelectedGroup]=useState("");
  const [amounts,setAmounts]=useState<Record<number,string>>({});
  const [reference,setReference]=useState("");
  const [purpose,setPurpose]=useState("");
  const [plannedDate,setPlannedDate]=useState(currentDay());
  const [channel,setChannel]=useState("bank_transfer");
  const [busy,setBusy]=useState(false);
  const [loading,setLoading]=useState(false);
  const [error,setError]=useState("");
  const [success,setSuccess]=useState("");
  const [review,setReview]=useState<{plan:PaymentPlan;decision:"approve"|"reject"|"cancel"}|null>(null);
  const [decisionNote,setDecisionNote]=useState("");
  const [notExecuted,setNotExecuted]=useState(false);
  const params=useMemo(()=>"?organisation="+organisationId+(branchId?"&branch="+branchId:""),[organisationId,branchId]);
  const reload=useCallback(async()=>{
    setLoading(true);setError("");
    try{
      const [aging,records]=await Promise.all([
        api<Aging>("/supplier-payables-aging/"+params),
        api<PaymentPlan[]>("/supplier-payment-plans/"+params)
      ]);
      setInvoices(aging.invoices);setPlans(records);
    }catch(e){setError(e instanceof Error?e.message:"Unable to retrieve supplier payment instructions.")}
    finally{setLoading(false)}
  },[params]);
  useEffect(()=>{void reload()},[reload]);
  const approvedTotals=useMemo(()=>{
    const totals:Record<number,number>={};
    for(const p of plans.filter(p=>p.status==="approved"))
      for(const a of p.allocations)totals[a.invoice]=(totals[a.invoice]||0)+Number(a.amount);
    return totals;
  },[plans]);
  const groupOptions=useMemo(()=>{
    const found=new Map<string,string>();
    for(const i of invoices){
      const key=i.branch+":"+i.supplier;
      if(Number(i.unpaid_balance)>0)found.set(key,i.supplier_name+" · "+i.branch_name);
    }
    return Array.from(found.entries());
  },[invoices]);
  const chosenInvoices=invoices.filter(i=>(i.branch+":"+i.supplier)===selectedGroup);
  const intended=chosenInvoices.reduce((sum,i)=>sum+Number(amounts[i.invoice]||0),0);
  const totalApproved=plans.filter(p=>p.status==="approved").reduce((sum,p)=>sum+Number(p.total),0);
  const pending=plans.filter(p=>p.status==="pending").length;
  async function send<T>(path:string,payload:object,confirmation:string){
    setBusy(true);setError("");setSuccess("");
    try{
      const result=await api<T>(path,{method:"POST",body:JSON.stringify(payload)});
      setSuccess(confirmation);await reload();onChanged();return result;
    }catch(e){setError(e instanceof Error?e.message:"Instruction could not be processed.")}
    finally{setBusy(false)}
  }
  async function create(e:React.FormEvent){
    e.preventDefault();
    const current=chosenInvoices[0];
    if(!current){setError("Choose an active supplier and operating branch.");return;}
    const allocations=chosenInvoices.filter(i=>Number(amounts[i.invoice]||0)>0).map(i=>({
      invoice:i.invoice,amount:amounts[i.invoice]
    }));
    if(!allocations.length){setError("Enter at least one positive allocation.");return;}
    const result=await send<PaymentPlan>("/supplier-payment-plans/",{
      organisation:organisationId,branch:current.branch,supplier:current.supplier,
      reference,purpose,channel,planned_date:plannedDate,allocations
    },"Supplier payment instruction submitted. It is not approved, paid, or posted to the bank or ledger.");
    if(result){setReference("");setPurpose("");setAmounts({});}
  }
  async function decide(){
    if(!review)return;
    const selected=review;
    const result=await send<PaymentPlan>(`/supplier-payment-plans/${selected.plan.id}/decision/`,{
      decision:selected.decision,reason:decisionNote,
      ...(selected.decision==="cancel"&&selected.plan.status==="approved"?{not_executed:notExecuted}:{})
    },selected.decision==="approve"?
      "Supplier payment allocation approved for external execution. No funds have been sent and the invoice remains unpaid.":
      selected.decision==="cancel"?"Unexecuted instruction cancelled; its planned allocation is released. No bank transaction was reversed.":
        "Payment instruction rejected; the supplier's ledger liability remains unchanged.");
    if(result){setReview(null);setDecisionNote("");setNotExecuted(false);}
  }
  if(!canFinance)return <div className="workflow-empty"><LockKeyhole size={20}/> Supplier finance access is required.</div>;
  return <div className="payment-plan-studio">
    <section className="proc-credit-header">
      <div><h3>Supplier payment instructions and invoice allocations</h3>
        <p>Create a source-invoice-backed instruction for future external payment. Head office approves allocations independently. <strong>Approval alone does not transfer funds, reconcile a bank statement, reduce AP or post cash.</strong> Independently attested bank statement matches are handled under Bank reconciliation.</p></div>
      <button type="button" className="secondary proc-credit-refresh" onClick={()=>void reload()} disabled={busy||loading}>
        <RefreshCw size={15}/>{loading?"Refreshing…":"Refresh"}</button>
    </section>
    <div className="proc-credit-summary">
      <div className="proc-credit-metric"><span>Invoices with outstanding AP</span><strong>{invoices.filter(i=>Number(i.unpaid_balance)>0).length}</strong></div>
      <div className="proc-credit-metric"><span>Payment plans awaiting HQ approval</span><strong>{pending}</strong></div>
      <div className="proc-credit-metric"><span>Approved instructions · NOT PAID</span><strong>{money(totalApproved)}</strong></div>
    </div>
    {error&&<div className="form-error workflow-note"><CircleAlert size={16}/>{error}</div>}
    {success&&<div className="studio-success workflow-note"><CheckCircle2 size={16}/>{success}</div>}
    <div className="workflow-columns">
      <section className="panel workflow-panel">
        <div className="workflow-panel-top"><h3><Wallet size={19}/> Prepare supplier instruction</h3><span>FINANCE WORKFLOW</span></div>
        <form className="workflow-form" onSubmit={create}>
          <p>Select a supplier and one branch. Enter an amount against each approved invoice. Amounts cannot exceed the remaining liability after credits and previously approved instructions.</p>
          <label>Supplier and operating branch
            <select required value={selectedGroup} onChange={e=>{setSelectedGroup(e.target.value);setAmounts({});}}>
              <option value="">Choose supplier and branch</option>
              {groupOptions.map(([key,label])=><option key={key} value={key}>{label}</option>)}
            </select>
          </label>
          {chosenInvoices.length>0&&<div className="payment-plan-invoices">
            {chosenInvoices.map(i=>{
              const available=Number(i.unpaid_balance)-(approvedTotals[i.invoice]||0);
              return <article key={i.invoice} className="payment-plan-invoice">
                <div><strong>{i.invoice_number}</strong><small>Due {i.due_date} · Invoice AP {money(i.unpaid_balance)} · Already instructed {money(approvedTotals[i.invoice]||0)}</small></div>
                <label>Allocate (₵)
                  <input type="number" inputMode="decimal" min="0" step="0.01" max={Math.max(0,available).toFixed(2)}
                    value={amounts[i.invoice]||""} onChange={e=>setAmounts(v=>({...v,[i.invoice]:e.target.value}))}
                    placeholder={"Available "+money(Math.max(0,available))}/>
                </label>
              </article>;
            })}
          </div>}
          <div className="proc-order-total"><span>Total proposed instruction</span><strong>{money(intended)}</strong></div>
          <label>Instruction reference<input required minLength={3} maxLength={90} value={reference}
            onChange={e=>setReference(e.target.value)} placeholder="e.g. REMIT-2026-0001"/></label>
          <label>Payment method<select value={channel} onChange={e=>setChannel(e.target.value)}>
            <option value="bank_transfer">External bank transfer</option>
            <option value="mobile_money">External mobile money</option>
            <option value="other">Other external payment channel</option></select></label>
          <label>Planned execution date<input required type="date" min={currentDay()} value={plannedDate}
            onChange={e=>setPlannedDate(e.target.value)}/></label>
          <label>Payment purpose and supporting justification<textarea required rows={3} minLength={12} maxLength={500}
            value={purpose} onChange={e=>setPurpose(e.target.value)}
            placeholder="Explain what should be paid externally, and why"/></label>
          <button className="primary" type="submit" disabled={busy||intended<=0||!chosenInvoices.length}>
            <ArrowRight size={16}/> Submit for independent HQ review</button>
          <div className="workflow-footnote"><ShieldCheck size={16}/> This form generates only an approval instruction. Actual remittance, receipt matching, and bank reconciliation remain separate.</div>
        </form>
      </section>
      <section className="panel workflow-panel">
        <div className="workflow-panel-top"><h3><FileCheck2 size={19}/> Instruction register</h3><span>{pending} PENDING</span></div>
        <div className="proc-list">
          {plans.map(plan=><article className="proc-card" key={plan.id}>
            <div className="proc-card-head"><strong>{plan.reference}</strong>
              <span className={`workflow-status ${["approved","settled","partially_returned","reversed"].includes(plan.status)?"approved":plan.status==="pending"?"pending":"rejected"}`}>
                {plan.status.replaceAll("_"," ")}</span></div>
            <small>{plan.supplier_name} · {plan.branch_name} · {plan.channel.replaceAll("_"," ")} · Intended {plan.planned_date}</small>
            <p>{plan.purpose}</p>
            <div className="proc-price"><strong>{money(plan.total)}</strong><span>{plan.allocations.length} invoice{plan.allocations.length===1?"":"s"}</span></div>
            {plan.allocations.map(a=><div className="proc-audit" key={a.id}>
              <ClipboardCheck size={13}/> {a.invoice_number} · {money(a.amount)}</div>)}
            {plan.status==="approved"&&<div className="workflow-footnote"><Clock3 size={15}/> Approved instruction only — NOT transferred, bank-reconciled or ledger posted.</div>}
            {plan.status==="settled"&&<div className="workflow-footnote"><BadgeCheck size={15}/> Manually statement-reconciled and posted to the bank/AP ledger; no live bank API verification. See Bank reconciliation for source evidence.</div>}
            {plan.status==="partially_returned"&&<div className="workflow-footnote"><RefreshCw size={15}/> A portion of the original bank debit has been returned and posted against the original invoice allocations. The remainder remains paid; see Bank reconciliation for each source credit.</div>}
            {plan.status==="reversed"&&<div className="workflow-footnote"><RefreshCw size={15}/> The original bank settlement was subsequently returned in full. The original and correcting journal entries remain intact; payable liability has been restored.</div>}
            {plan.status==="requires_review"&&<div className="workflow-footnote"><CircleAlert size={15}/> A supplier credit changed the payable. Cancel this instruction and prepare a corrected one.</div>}
            {plan.decided_by&&<div className="proc-audit">Decision by {plan.decided_by}{plan.decision_note?" · "+plan.decision_note:""}</div>}
            <div className="proc-actions">
              {plan.status==="pending"&&canHQ&&plan.submitted_by!==username&&<>
                <button type="button" disabled={busy} onClick={()=>{setReview({plan,decision:"approve"});setDecisionNote("");setNotExecuted(false);}}>
                  <BadgeCheck size={14}/> Approve instruction</button>
                <button type="button" disabled={busy} onClick={()=>{setReview({plan,decision:"reject"});setDecisionNote("");}}>Reject</button></>}
              {(plan.status==="pending"&&(canHQ||plan.submitted_by===username)||["approved","requires_review"].includes(plan.status)&&canHQ)&&
                <button type="button" disabled={busy} onClick={()=>{setReview({plan,decision:"cancel"});setDecisionNote("");setNotExecuted(false);}}>Cancel instruction</button>}
            </div>
          </article>)}
          {!loading&&!plans.length&&<div className="section-empty"><Wallet size={27}/><strong>No supplier instructions yet</strong><span>Create a source-backed payment plan for independent head-office approval.</span></div>}
        </div>
      </section>
    </div>
    {review&&<div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget&&!busy)setReview(null)}}>
      <section className="modal workflow-decision-modal" role="dialog" aria-modal="true" aria-label="Review supplier payment instruction">
        <header className="modal-head"><div><small>FINANCE CONTROL</small><h2>Review payment instruction</h2></div>
          <button className="icon-button" aria-label="Close" onClick={()=>setReview(null)} disabled={busy}><X size={20}/></button></header>
        <div className="workflow-form">
          <p><strong>{review.plan.reference}</strong> · {review.plan.supplier_name} · {money(review.plan.total)}</p>
          <p>Action: <strong>{review.decision}</strong>. The supplier's AP remains unpaid until independent bank settlement and reconciliation.</p>
          {review.decision==="cancel"&&review.plan.status==="approved"&&
            <label className="finance-check">
              <input type="checkbox" checked={notExecuted} onChange={e=>setNotExecuted(e.target.checked)}/>
              I attest that no external transfer has been executed for this instruction.
            </label>}
          <label>Decision explanation<textarea rows={3} maxLength={500} value={decisionNote}
            onChange={e=>setDecisionNote(e.target.value)}
            placeholder={review.decision==="approve"?"Optional review note":"Reason required (at least 8 characters)"}/></label>
          <div className="workflow-decision-actions">
            <button type="button" className="secondary" disabled={busy} onClick={()=>setReview(null)}>Back</button>
            <button type="button" className="primary" disabled={busy||(review.decision==="cancel"&&review.plan.status==="approved"&&!notExecuted)}
              onClick={()=>void decide()}><FileCheck2 size={16}/> Confirm {review.decision}</button>
          </div>
        </div>
      </section>
    </div>}
  </div>;
}
