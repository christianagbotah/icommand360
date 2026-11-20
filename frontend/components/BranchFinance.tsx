"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import { ArrowRight, Building2, Check, CheckCircle2, CircleAlert, Clock3, CreditCard, FileCheck2, LockKeyhole, Plus, RefreshCw, ShieldCheck, Wallet, X } from "lucide-react";

type Branch={id:number;name:string;is_head_office:boolean;status:string};
type Budget={id:number;organisation:number;branch:number;branch_name:string;category:string;period_month:string;ceiling:string;committed:string;pending:string;available:string;active:boolean;po_committed:string;po_pending:string;expense_committed:string;po_accrued:string;po_unbilled:string;po_released:string;po_original_authorised:string};
type PurchaseCommitment={id:number;branch:number;budget:number|null;number:string;purpose:string;status:string;supplier_name:string;budget_committed:string;budget_released:string;budget_reserved:string;total:string};
type Expense={id:number;organisation:number;branch:number;branch_name:string;budget:number;category:string;period_month:string;amount:string;vendor:string;purpose:string;document_reference:string;status:string;requested_by:string;requested_at:string;decided_by:string|null;decided_at:string|null;decision_note:string;settled_by:string|null;settled_at:string|null;external_payment_reference:string};
type Props={organisationId:number;branchId:number|null;branches:Branch[];canManageBudgets:boolean;canApprove:boolean;canRequest:boolean;username:string};
const categories:[string,string][]=[
  ["field_operations","Field operations"],["transport","Transport & fuel"],["uniforms","Uniforms & PPE"],
  ["equipment","Equipment"],["training","Training"],["office","Office"],["maintenance","Maintenance"],["other","Other"]
];
const categoryName=(value:string)=>categories.find(c=>c[0]===value)?.[1]||value.replaceAll("_"," ");
const money=(value:string|number)=>"₵"+Number(value).toLocaleString("en-GH",{minimumFractionDigits:2,maximumFractionDigits:2});
function cookie(){const match=typeof document==="undefined"?null:document.cookie.match(/(?:^|; )csrftoken=([^;]*)/);return match?decodeURIComponent(match[1]):""}
async function api<T>(url:string, options?:RequestInit):Promise<T>{
  const response=await fetch("/api/v1"+url,{credentials:"same-origin",cache:"no-store",...options,
    headers:{...(options?.body?{"Content-Type":"application/json","X-CSRFToken":cookie()}:{}),...(options?.headers||{})}});
  let result:unknown=null;try{result=await response.json()}catch{}
  if(!response.ok){
    if(result&&typeof result==="object"){
      const obj=result as Record<string,unknown>;
      throw new Error(Object.entries(obj).map(([key,value])=>`${key}: ${Array.isArray(value)?value.join("; "):String(value)}`).join(" · "));
    }
    throw new Error(`Request failed (HTTP ${response.status})`);
  }
  return result as T;
}
const monthNow=()=>new Date().toISOString().slice(0,7);
export default function BranchFinance({organisationId,branchId,branches,canManageBudgets,canApprove,canRequest,username}:Props){
  const [budgets,setBudgets]=useState<Budget[]>([]);
  const [expenses,setExpenses]=useState<Expense[]>([]);
  const [orders,setOrders]=useState<PurchaseCommitment[]>([]);
  const [tab,setTab]=useState<"overview"|"requests">("overview");
  const [period,setPeriod]=useState(monthNow());
  const [budgetBranch,setBudgetBranch]=useState("");
  const [budgetCategory,setBudgetCategory]=useState("transport");
  const [budgetCeiling,setBudgetCeiling]=useState("");
  const [budgetMonth,setBudgetMonth]=useState(monthNow());
  const [selectedBudget,setSelectedBudget]=useState("");
  const [amount,setAmount]=useState("");const [vendor,setVendor]=useState("");const [purpose,setPurpose]=useState("");const [documentRef,setDocumentRef]=useState("");
  const [adjust,setAdjust]=useState<Budget|null>(null);const [adjustCeiling,setAdjustCeiling]=useState("");const [adjustActive,setAdjustActive]=useState(true);
  const [review,setReview]=useState<{expense:Expense;decision:"approve"|"reject"|"cancel"|"settle"}|null>(null);
  const [decisionNote,setDecisionNote]=useState("");const [paymentReference,setPaymentReference]=useState("");
  const [busy,setBusy]=useState(false);const [loading,setLoading]=useState(false);
  const [error,setError]=useState("");const [success,setSuccess]=useState("");

  const reload=useCallback(async()=>{
    setLoading(true);setError("");
    try{
      const params=`?organisation=${organisationId}${branchId?"&branch="+branchId:""}`;
      const [budgetRows,expenseRows,purchaseRows]=await Promise.all([
        api<Budget[]>("/branch-budgets/"+params),
        api<Expense[]>("/branch-expenses/"+params),
        api<PurchaseCommitment[]>("/purchase-orders/"+params),
      ]);
      setBudgets(budgetRows);setExpenses(expenseRows);setOrders(purchaseRows);
    }catch(e){setError(e instanceof Error?e.message:"Financial records could not be retrieved.");}
    finally{setLoading(false)}
  },[organisationId,branchId]);
  useEffect(()=>{void reload()},[reload]);
  useEffect(()=>{
    const eligible=branches.filter(b=>b.status==="active");
    setBudgetBranch(String((branchId&&eligible.some(b=>b.id===branchId)?branchId:eligible[0]?.id)||""));
  },[branchId,branches]);
  const displayed=useMemo(()=>budgets.filter(b=>!period||b.period_month.startsWith(period)),[budgets,period]);
  const visibleExpenses=useMemo(()=>expenses.filter(e=>!period||e.period_month.startsWith(period)),[expenses,period]);
  const amounts=useMemo(()=>displayed.reduce((v,b)=>({
    ceiling:v.ceiling+Number(b.ceiling),committed:v.committed+Number(b.committed),
    pending:v.pending+Number(b.pending),available:v.available+Number(b.available),
    poCommitted:v.poCommitted+Number(b.po_committed),
  }),{ceiling:0,committed:0,pending:0,available:0,poCommitted:0}),[displayed]);
  const openBudgets=budgets.filter(b=>b.active&&(!branchId||b.branch===branchId));
  async function addBudget(e:React.FormEvent){
    e.preventDefault();setBusy(true);setError("");setSuccess("");
    try{
      await api("/branch-budgets/",{method:"POST",body:JSON.stringify({
        organisation:organisationId,branch:Number(budgetBranch),category:budgetCategory,
        period_month:budgetMonth+"-01",ceiling:budgetCeiling,
      })});
      setBudgetCeiling("");setSuccess("Monthly branch budget created and available for requests.");await reload();
    }catch(e){setError(e instanceof Error?e.message:"Budget could not be created.");}
    finally{setBusy(false)}
  }
  async function addExpense(e:React.FormEvent){
    e.preventDefault();setBusy(true);setError("");setSuccess("");
    try{
      await api("/branch-expenses/",{method:"POST",body:JSON.stringify({
        budget:Number(selectedBudget),amount,vendor,purpose,document_reference:documentRef,
      })});
      setAmount("");setVendor("");setPurpose("");setDocumentRef("");setSelectedBudget("");
      setSuccess("Expense request submitted. Head office will review the allocation.");await reload();
    }catch(e){setError(e instanceof Error?e.message:"Expense could not be submitted.");}
    finally{setBusy(false)}
  }
  async function updateBudget(){
    if(!adjust)return;setBusy(true);setError("");setSuccess("");
    try{
      await api(`/branch-budgets/${adjust.id}/`,{method:"PATCH",
        body:JSON.stringify({ceiling:adjustCeiling,active:adjustActive})});
      setAdjust(null);setSuccess("Budget limits and approval status updated.");await reload();
    }catch(e){setError(e instanceof Error?e.message:"Budget could not be changed.");}
    finally{setBusy(false)}
  }
  async function confirmDecision(){
    if(!review)return;setBusy(true);setError("");setSuccess("");
    try{
      await api(`/branch-expenses/${review.expense.id}/decision/`,{
        method:"POST",body:JSON.stringify({
          decision:review.decision,decision_note:decisionNote,
          ...(review.decision==="settle"?{external_payment_reference:paymentReference}:{}),
        }),
      });
      const next=review.decision;setReview(null);setDecisionNote("");setPaymentReference("");
      setSuccess(next==="settle"?"External settlement reference recorded. No payment was initiated.":`Expense ${next==="approve"?"approved":next==="reject"?"rejected":"cancelled"}.`);
      await reload();
    }catch(e){setError(e instanceof Error?e.message:"Financial decision failed.");}
    finally{setBusy(false)}
  }
  const modalClose=()=>{if(!busy){setAdjust(null);setReview(null);setError("")}};
  return <div className="workflow-root finance-root">
    <div className="studio-intro"><div className="studio-intro-icon"><Wallet size={24}/></div>
      <div><h2>Independent branch budgets. Consolidated financial governance.</h2>
        <p>Approved purchase orders and expense allocations share the same monthly branch-category limits. Pending requests remain visible without committing the budget.</p></div>
      <span className="studio-company">HQ CONTROL</span>
    </div>
    <div className="finance-summary">
      {[["Budget ceiling",amounts.ceiling],["Total committed (PO + expense)",amounts.committed],["Pending (PO + expense)",amounts.pending],["Uncommitted balance",amounts.available]].map(([label,value])=>
        <div className="finance-stat" key={String(label)}><span>{label}</span><strong>{money(Number(value))}</strong><small>{period||"All periods"} · {branchId?branches.find(b=>b.id===branchId)?.name:"Consolidated"}</small></div>)}
    </div>
    <div className="studio-tabs finance-tabs">
      <button className={tab==="overview"?"selected":""} onClick={()=>setTab("overview")}><Wallet size={16}/> Monthly budgets</button>
      <button className={tab==="requests"?"selected":""} onClick={()=>setTab("requests")}><FileCheck2 size={16}/> Expense approvals</button>
      <div className="finance-filters"><input type="month" aria-label="Filter by month" value={period} onChange={e=>setPeriod(e.target.value)}/>
        <button type="button" onClick={()=>setPeriod("")}>All months</button>
        <button type="button" onClick={()=>reload()} title="Refresh" aria-label="Refresh"><RefreshCw size={17}/></button></div>
    </div>
    {error&&<div className="form-error workflow-note"><CircleAlert size={17}/>{error}</div>}
    {success&&<div className="studio-success workflow-note"><CheckCircle2 size={17}/>{success}</div>}
    {tab==="overview"?<div className="workflow-columns">
      <section className="panel workflow-panel">
        <div className="workflow-panel-top"><h3><Building2 size={19}/> Branch budget allocations</h3><span>{displayed.length} BUDGETS</span></div>
        <div className="finance-budget-list">
          {displayed.map(b=><article key={b.id} className="finance-budget-row">
            <div className="finance-budget-head"><div><strong>{categoryName(b.category)}</strong><small>{b.branch_name} · {b.period_month.slice(0,7)}</small></div>
              <span className={`workflow-status ${b.active?"approved":"rejected"}`}>{b.active?"Active":"Frozen"}</span>
            </div>
            <div className="finance-budget-bar" role="progressbar" aria-valuemin={0} aria-valuemax={100}
              aria-valuenow={Math.min(100,Math.round(Number(b.committed)/Math.max(.01,Number(b.ceiling))*100))}>
              <div style={{width:`${Math.min(100,Number(b.committed)/Math.max(.01,Number(b.ceiling))*100)}%`}}/></div>
            <div className="finance-budget-money"><span>Committed <strong>{money(b.committed)}</strong></span><span>Limit <strong>{money(b.ceiling)}</strong></span></div>
            <div className="finance-budget-breakdown">
              <span>Purchase orders retained <strong>{money(b.po_committed)}</strong></span>
              <span>Original PO authorizations <strong>{money(b.po_original_authorised)}</strong></span>
              <span>Released by approved closures <strong>{money(b.po_released)}</strong></span>
              <span>Approved expense allocations <strong>{money(b.expense_committed)}</strong></span>
              <span>POs awaiting approval <strong>{money(b.po_pending)}</strong></span>
              <span>PO invoices accrued in GL, net of credits <strong>{money(b.po_accrued)}</strong></span>
              <span>Committed PO value not yet invoiced <strong>{money(b.po_unbilled)}</strong></span>
            </div>
            {orders.filter(o=>o.budget===b.id&&["approved","pending","closed"].includes(o.status)).slice(0,5).map(o=>
              <div key={o.id} className="finance-budget-linked-po">
                <span>{o.number} · {o.supplier_name}</span>
                <strong>{o.status==="closed"?"Closed · retained":o.status==="approved"?"Committed":"Pending"} {money(o.status==="closed"?o.budget_reserved:o.budget_committed)}
                  {o.status==="closed"&&<> · released {money(o.budget_released)}</>}</strong>
              </div>)}
            <div className="finance-budget-bottom"><span>Available {money(b.available)} · Pending {money(b.pending)}</span>
              {canManageBudgets&&<button type="button" onClick={()=>{setAdjust(b);setAdjustCeiling(b.ceiling);setAdjustActive(b.active);setError("")}}>Adjust <ArrowRight size={14}/></button>}
            </div>
          </article>)}
          {!loading&&!displayed.length&&<div className="section-empty"><Wallet size={27}/><strong>No allocations for this period</strong><span>Head office can create monthly budget limits for each branch and expenditure category.</span></div>}
        </div>
      </section>
      <section className="panel workflow-panel">
        <div className="workflow-panel-top"><h3><Plus size={19}/> New operating budget</h3><span>HQ FINANCE</span></div>
        {canManageBudgets?<form onSubmit={addBudget} className="workflow-form">
          <p>Allocate an explicit monthly ceiling to one branch and spending category. The same category can have a different budget at every branch.</p>
          <label>Operating branch<select required value={budgetBranch} onChange={e=>setBudgetBranch(e.target.value)}><option value="">Choose branch</option>
            {branches.filter(b=>b.status==="active").map(b=><option key={b.id} value={b.id}>{b.name}{b.is_head_office?" · HQ":""}</option>)}</select></label>
          <label>Category<select required value={budgetCategory} onChange={e=>setBudgetCategory(e.target.value)}>
            {categories.map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label>
          <label>Budget month<input required type="month" value={budgetMonth} onChange={e=>setBudgetMonth(e.target.value)}/></label>
          <label>Approved limit (₵)<input type="number" required min="0.01" step="0.01" value={budgetCeiling}
            onChange={e=>setBudgetCeiling(e.target.value)} placeholder="e.g. 15,000.00"/></label>
          <button className="primary" type="submit" disabled={busy}><Plus size={17}/> Create budget</button>
          <div className="workflow-footnote"><ShieldCheck size={16}/> Approved purchase orders and expense requests both reserve this ceiling. Neither budget creation nor an approval transfers money.</div>
        </form>:<div className="workflow-empty"><LockKeyhole size={20}/> Head office sets the budget ceilings. Your branch can submit requests within active allocations.</div>}
      </section>
    </div>:<div className="workflow-columns">
      <section className="panel workflow-panel">
        <div className="workflow-panel-top"><h3><CreditCard size={19}/> Submit expense request</h3><span>BRANCH WORKFLOW</span></div>
        {canRequest?<form className="workflow-form" onSubmit={addExpense}>
          <p>Select an active monthly category, supplier and intended expenditure. No expense is automatically approved or paid.</p>
          <label>Approved branch budget<select required value={selectedBudget} onChange={e=>setSelectedBudget(e.target.value)}>
            <option value="">Choose budget category and month</option>
            {openBudgets.map(b=><option key={b.id} value={b.id}>{b.branch_name} · {categoryName(b.category)} · {b.period_month.slice(0,7)} · Available {money(b.available)}</option>)}</select></label>
          <label>Supplier or payee<input required maxLength={180} minLength={2} value={vendor}
            onChange={e=>setVendor(e.target.value)} placeholder="Name of intended payee"/></label>
          <label>Requested amount (₵)<input type="number" min="0.01" step="0.01" required value={amount}
            onChange={e=>setAmount(e.target.value)} placeholder="0.00"/></label>
          <label>Purpose / business justification<textarea required rows={3} minLength={8} maxLength={1200}
            value={purpose} onChange={e=>setPurpose(e.target.value)} placeholder="State what is needed and why"/></label>
          <label>Invoice / purchase reference (optional)<input maxLength={120} value={documentRef}
            onChange={e=>setDocumentRef(e.target.value)} placeholder="Supporting document reference"/></label>
          <button disabled={busy} className="primary" type="submit">Submit for HQ approval <ArrowRight size={17}/></button>
          <div className="workflow-footnote"><Clock3 size={16}/> Request submission does not commit the budget. Head office validates remaining capacity before approval.</div>
        </form>:<div className="workflow-empty">Your role does not permit new expense requests.</div>}
      </section>
      <section className="panel workflow-panel">
        <div className="workflow-panel-top"><h3><FileCheck2 size={19}/> Expense decision register</h3><span>{visibleExpenses.filter(e=>e.status==="pending").length} PENDING</span></div>
        <div className="finance-expense-list">
          {visibleExpenses.map(e=><article className="workflow-transfer" key={e.id}>
            <div className="workflow-transfer-head"><strong>{e.vendor}</strong><span className={`workflow-status ${e.status==="settled"?"approved":e.status}`}>{e.status}</span></div>
            <div className="workflow-transfer-id">{e.branch_name} · {categoryName(e.category)} · {e.period_month.slice(0,7)} · By {e.requested_by}</div>
            <strong className="finance-expense-amount">{money(e.amount)}</strong><p>{e.purpose}</p>
            {e.document_reference&&<div className="workflow-transfer-id">Document: {e.document_reference}</div>}
            <div className="workflow-transfer-bottom">
              <small>{new Date(e.requested_at).toLocaleDateString("en-GH")}</small>
              <div className="finance-row-actions">
                {e.status==="pending"&&canApprove&&<>
                  <button onClick={()=>{setReview({expense:e,decision:"approve"});setError("")}}>Approve</button>
                  <button onClick={()=>{setReview({expense:e,decision:"reject"});setError("")}}>Reject</button>
                </>}
                {e.status==="pending"&&e.requested_by===username&&!canApprove&&
                  <button onClick={()=>{setReview({expense:e,decision:"cancel"});setError("")}}>Cancel</button>}
                {e.status==="approved"&&canApprove&&e.decided_by!==username&&
                  <button onClick={()=>{setReview({expense:e,decision:"settle"});setError("")}}>Record settlement</button>}
              </div>
            </div>
            {e.decided_at&&<div className="workflow-decision">Decision: {e.decided_by||"HQ"} · {new Date(e.decided_at).toLocaleDateString("en-GH")}
              {e.decision_note?" — "+e.decision_note:""}</div>}
            {e.status==="settled"&&<div className="workflow-decision">Externally settled by {e.settled_by}, reference {e.external_payment_reference}</div>}
          </article>)}
          {!loading&&!visibleExpenses.length&&<div className="section-empty"><FileCheck2 size={27}/><strong>No expense requests for this period</strong><span>Branch spending requests and head-office decisions will appear here.</span></div>}
        </div>
      </section>
    </div>}
    {(adjust||review)&&<div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget)modalClose()}}>
      <section className="modal workflow-decision-modal" role="dialog" aria-modal="true" aria-label={adjust?"Adjust operating budget":"Review expense request"}>
        <header className="modal-head"><div><small>FINANCIAL CONTROL</small><h2>{adjust?"Adjust operating budget":review?.decision==="settle"?"Record external settlement":"Review spending request"}</h2></div>
          <button className="icon-button" onClick={modalClose} aria-label="Close"><X size={20}/></button></header>
        <div className="workflow-form">
          {adjust?<><p>{adjust.branch_name} · {categoryName(adjust.category)} · {adjust.period_month.slice(0,7)}. Already committed: {money(adjust.committed)}.</p>
            <label>Monthly budget limit (₵)<input type="number" min="0.01" step="0.01" value={adjustCeiling} onChange={e=>setAdjustCeiling(e.target.value)}/></label>
            <label className="finance-check"><input type="checkbox" checked={adjustActive} onChange={e=>setAdjustActive(e.target.checked)}/> Allow new approvals against this budget</label>
            <div className="workflow-decision-actions"><button className="secondary" onClick={modalClose}>Cancel</button>
              <button className="primary" disabled={busy} onClick={updateBudget}>Save budget <Check size={17}/></button></div>
          </>:review?<><p><strong>{review.expense.vendor}</strong> · {money(review.expense.amount)} · {review.expense.branch_name}</p>
            <p>{review.expense.purpose}</p>
            {review.decision==="settle"?<><div className="workflow-footnote"><CircleAlert size={17}/> This only records a payment already completed outside iCommand360. It will not initiate payment.</div>
              <label>Verified bank / mobile money reference<input required maxLength={120} value={paymentReference}
                onChange={e=>setPaymentReference(e.target.value)} placeholder="External transaction receipt ID"/></label></>:null}
            <label>Decision explanation<textarea maxLength={1200} rows={3} value={decisionNote}
              onChange={e=>setDecisionNote(e.target.value)} placeholder={review.decision==="reject"?"Rejection reason (required)":"Optional supporting note"}/></label>
            <div className="workflow-decision-actions"><button className="secondary" onClick={modalClose}>Back</button>
              <button className="primary" disabled={busy} onClick={confirmDecision}>
                <Check size={17}/>{review.decision==="settle"?"Confirm external settlement":review.decision==="approve"?"Approve allocation":review.decision==="reject"?"Reject request":"Cancel request"}</button></div>
          </>:null}
          {error&&<div className="form-error"><CircleAlert size={16}/>{error}</div>}
        </div>
      </section>
    </div>}
  </div>;
}
