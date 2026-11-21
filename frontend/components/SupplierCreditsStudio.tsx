"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ArrowRight, BadgeCheck, BookOpen, Check, CheckCircle2, CircleAlert, Clock3,
  FileMinus2, FileText, LockKeyhole, RefreshCw, ShieldCheck, X,
} from "lucide-react";

type InvoiceLine={id:number;order_line:number;description:string;quantity:string;unit:string;unit_price:string;total:string;debit_account:number};
type Invoice={id:number;organisation:number;branch:number;branch_name:string;
  supplier:number;supplier_name:string;order:number;order_number:string;
  supplier_invoice_number:string;invoice_date:string;due_date:string;status:string;
  submitted_by:string;decided_by:string|null;journal:number|null;
  total:string;credited_total:string;net_payable:string;lines:InvoiceLine[]};
type CreditLine={id:number;invoice_line:number;description:string;quantity:string;unit:string;
  unit_price:string;credited_amount:string|null;estimated_amount:string};
type Credit={id:number;organisation:number;branch:number;branch_name:string;supplier:number;supplier_name:string;
  invoice:number;supplier_invoice_number:string;supplier_credit_number:string;issued_on:string;
  reason:string;status:string;submitted_by:string;decided_by:string|null;
  decision_note:string;journal:number|null;total:string|null;estimated_total:string;lines:CreditLine[]};
type AgingLine={invoice:number;supplier:number;supplier_name:string;branch:number;branch_name:string;
  invoice_number:string;invoice_date:string;due_date:string;days_overdue:number;
  gross_amount:string;posted_credits:string;reconciled_payments:string;historical_bank_payments:string;bank_returns:string;unpaid_balance:string;age_bucket:string};
type Aging={organisation:number;as_of:string;basis:string;currency:string;invoices:AgingLine[];
  totals:{current:string;days_1_30:string;days_31_60:string;days_61_90:string;days_91_plus:string;outstanding:string};
  supplier_count:number};
type Props={organisationId:number;branchId:number|null;view:"credits"|"aging";canHQ:boolean;username:string;onChanged:()=>void};
const today=()=>new Date().toISOString().slice(0,10);
const cash=(v:string|number)=>"₵"+Number(v||0).toLocaleString("en-GH",{minimumFractionDigits:2,maximumFractionDigits:2});
function csrf(){const m=typeof document==="undefined"?null:document.cookie.match(/(?:^|; )csrftoken=([^;]*)/);return m?decodeURIComponent(m[1]):""}
async function api<T>(path:string, options?:RequestInit):Promise<T>{
  const response=await fetch("/api/v1"+path,{
    cache:"no-store",credentials:"same-origin",...options,
    headers:{...(options?.body?{"Content-Type":"application/json"}:{}),
      ...(options?.method&&options.method!=="GET"?{"X-CSRFToken":csrf()}:{}),
      ...(options?.headers||{})}
  });
  let payload:unknown=null;
  try{payload=await response.json()}catch{}
  if(!response.ok){
    if(payload&&typeof payload==="object"){
      const data=payload as Record<string,unknown>;
      throw new Error(Object.entries(data).map(([key,value])=>`${key}: ${Array.isArray(value)?value.join(", "):String(value)}`).join(" · "));
    }
    throw new Error(`Request failed (HTTP ${response.status}).`);
  }
  return payload as T;
}
function exportCsv(filename:string,headings:string[],records:(string|number)[][]){
  const encode=(v:string|number)=>{let s=String(v??"");if(/^[=+@-]/.test(s))s="'"+s;return '"'+s.replaceAll('"','""')+'"';};
  const rows=[headings,...records].map(r=>r.map(encode).join(",")).join("\r\n");
  const url=URL.createObjectURL(new Blob(["\uFEFF"+rows],{type:"text/csv;charset=utf-8"}));
  const a=document.createElement("a");a.href=url;a.download=filename;
  document.body.appendChild(a);a.click();a.remove();URL.revokeObjectURL(url);
}

export default function SupplierCreditsStudio({organisationId,branchId,view,canHQ,username,onChanged}:Props){
  const [invoices,setInvoices]=useState<Invoice[]>([]);
  const [notes,setNotes]=useState<Credit[]>([]);
  const [aging,setAging]=useState<Aging|null>(null);
  const [asOf,setAsOf]=useState(today());
  const [loading,setLoading]=useState(false);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");const [success,setSuccess]=useState("");
  const [originalId,setOriginalId]=useState("");
  const [number,setNumber]=useState("");
  const [issued,setIssued]=useState(today());
  const [reason,setReason]=useState("");
  const [quantities,setQuantities]=useState<Record<number,string>>({});
  const [decision,setDecision]=useState<{note:Credit;action:"approve"|"reject"}|null>(null);
  const [decisionNote,setDecisionNote]=useState("");
  const [postingDate,setPostingDate]=useState(today());
  const [ageGroup,setAgeGroup]=useState("all");

  const query=useMemo(()=>`organisation=${organisationId}${branchId?"&branch="+branchId:""}`,[organisationId,branchId]);
  const load=useCallback(async()=>{
    setLoading(true);setError("");
    try{
      const [inv,cn,ap]=await Promise.all([
        api<Invoice[]>(`/supplier-invoices/?${query}`),
        api<Credit[]>(`/supplier-credits/?${query}`),
        api<Aging>(`/supplier-payables-aging/?${query}&as_of=${asOf}`),
      ]);
      setInvoices(inv);setNotes(cn);setAging(ap);
    }catch(e){setError(e instanceof Error?e.message:"Unable to retrieve supplier credit and payable records.");}
    finally{setLoading(false)}
  },[query,asOf]);
  useEffect(()=>{void load()},[load]);
  const approved=invoices.filter(i=>i.status==="approved"&&Number(i.net_payable)>0);
  const original=approved.find(i=>String(i.id)===originalId);
  const approvedCreditQty=useMemo(()=>{
    const sum:Record<number,number>={};
    notes.filter(n=>n.status==="approved").forEach(n=>{
      n.lines.forEach(l=>{sum[l.invoice_line]=(sum[l.invoice_line]||0)+Number(l.quantity);});
    });
    return sum;
  },[notes]);
  const approx=original?.lines.reduce((value,line)=>{
    return value+Math.round(Number(quantities[line.id]||0)*Number(line.unit_price)*100)/100;
  },0)||0;
  const creditPending=notes.filter(n=>n.status==="pending").length;
  const visibleAging=aging?.invoices.filter(i=>ageGroup==="all"||i.age_bucket===ageGroup)||[];
  const agingBuckets=[
    ["current","Not overdue"],["days_1_30","1–30 days"],["days_31_60","31–60 days"],
    ["days_61_90","61–90 days"],["days_91_plus","Over 90 days"]
  ];
  async function submit<T>(url:string,body:object,message:string){
    setBusy(true);setError("");setSuccess("");
    try{
      const result=await api<T>(url,{method:"POST",body:JSON.stringify(body)});
      setSuccess(message);await load();onChanged();return result;
    }catch(e){setError(e instanceof Error?e.message:"Credit request was not completed.");}
    finally{setBusy(false)}
  }
  async function createCredit(e:React.FormEvent){
    e.preventDefault();
    if(!original){setError("Choose an eligible supplier invoice.");return;}
    const lines=original.lines.filter(line=>Number(quantities[line.id]||0)>0).map(line=>({
      invoice_line:line.id,quantity:quantities[line.id]
    }));
    if(!lines.length){setError("Enter at least one positive credit quantity.");return;}
    const created=await submit<Credit>("/supplier-credits/",{
      invoice:original.id,supplier_credit_number:number,
      issued_on:issued,reason,lines
    },"Supplier credit note submitted for independent HQ financial approval.");
    if(created){setOriginalId("");setNumber("");setReason("");setQuantities({})}
  }
  async function confirmDecision(){
    if(!decision)return;
    const result=await submit<Credit>(`/supplier-credits/${decision.note.id}/decision/`,{
      decision:decision.action,reason:decisionNote,
      ...(decision.action==="approve"?{posting_date:postingDate}:{})
    },decision.action==="approve"?
      "Supplier credit matched and independently posted. Accounts payable decreased without a bank payment.":
      "Supplier credit rejected. The original request remains in the audit history.");
    if(result){setDecision(null);setDecisionNote("")}
  }

  return <div className="supplier-credit-studio">
    <div className="proc-credit-header">
      <div><h3>{view==="credits"?"Supplier credits and invoice corrections":"Supplier accounts payable ageing"}</h3>
      <p>{view==="credits"?
        "Correct the billed quantity against an existing approved invoice. Finance posts the matching adjustment in an open period, without deleting historical journals.":
         "Supplier payable liabilities by due date, net of approved credits and independently manually statement-reconciled, posted bank payments."}</p></div>
      <button type="button" className="secondary proc-credit-refresh" onClick={()=>load()} disabled={loading}><RefreshCw size={15}/>{loading?"Refreshing…":"Refresh"}</button>
    </div>
    {error&&<div className="form-error workflow-note"><CircleAlert size={16}/>{error}</div>}
    {success&&<div className="studio-success workflow-note"><CheckCircle2 size={16}/>{success}</div>}
    {view==="credits"&&<>
      <div className="proc-credit-summary">
        <div className="proc-credit-metric"><span>Credit notes awaiting HQ approval</span><strong>{creditPending.toLocaleString()}</strong></div>
        <div className="proc-credit-metric"><span>Posted credit adjustments</span><strong>{cash(notes.filter(x=>x.status==="approved").reduce((v,x)=>v+Number(x.total||0),0))}</strong></div>
        <div className="proc-credit-metric"><span>Eligible accrued invoices</span><strong>{approved.length.toLocaleString()}</strong></div>
      </div>
      <div className="workflow-columns">
        <section className="panel workflow-panel">
          <div className="workflow-panel-top"><h3><FileMinus2 size={19}/> Submit a supplier-issued credit</h3><span>FINANCE</span></div>
          <form className="workflow-form" onSubmit={createCredit}>
            <p>Use the actual supplier credit reference. This action corrects billed quantities at the original purchase order prices; it does not return stock or refund cash.</p>
            <label>Original approved supplier invoice
              <select required value={originalId} onChange={e=>{setOriginalId(e.target.value);setQuantities({})}}>
                <option value="">Choose invoice with payable balance</option>
                {approved.map(i=><option key={i.id} value={i.id}>{i.supplier_invoice_number} · {i.supplier_name} · {i.branch_name} · {cash(i.net_payable)}</option>)}
              </select>
            </label>
            <div className="proc-form-grid">
              <label>Supplier credit number<input required minLength={3} maxLength={90} value={number} onChange={e=>setNumber(e.target.value)} placeholder="Supplier-issued CN reference"/></label>
              <label>Credit issue date<input type="date" required min={original?.invoice_date} max={today()} value={issued} onChange={e=>setIssued(e.target.value)}/></label>
            </div>
            <label>Reason / supporting document reference
              <textarea required rows={3} minLength={8} maxLength={500} value={reason} onChange={e=>setReason(e.target.value)}
                placeholder="Reason for reduced supplier billing, e.g., incorrect quantity and signed correction reference"/>
            </label>
            {original&&<div className="proc-match-editor">
              <strong>Credit original invoice lines</strong>
              {original.lines.map(line=>{
                const remaining=Math.max(0,Number(line.quantity)-(approvedCreditQty[line.id]||0));
                return <label key={line.id}>
                  <span>{line.description} · {cash(line.unit_price)} per {line.unit} · {remaining.toFixed(3)} available</span>
                  <input type="number" min="0" max={remaining} step=".001" value={quantities[line.id]||""}
                    onChange={e=>setQuantities(q=>({...q,[line.id]:e.target.value}))}
                    placeholder="Quantity to credit"/>
                </label>;
              })}
              <div className="proc-order-total"><span>Estimated credit value</span><strong>{cash(approx)}</strong></div>
              <small>The final amount is calculated and checked again during HQ approval; rounding residuals are reconciled on final full credit.</small>
            </div>}
            <button className="primary" type="submit" disabled={busy||!original||!number||approx<=0}>Submit for HQ credit approval <ArrowRight size={16}/></button>
            <div className="workflow-footnote"><ShieldCheck size={16}/> Neither creating nor approving a credit transfers money. Original invoice and journal remain available for audit.</div>
          </form>
        </section>
        <section className="panel workflow-panel">
          <div className="workflow-panel-top"><h3><BookOpen size={19}/> Supplier credit register</h3><span>{notes.length} RECORDS</span></div>
          <div className="proc-list">
            {notes.map(note=><article className="proc-card" key={note.id}>
              <div className="proc-card-head"><strong>{note.supplier_credit_number}</strong>
                <span className={`workflow-status ${note.status==="approved"?"approved":note.status==="pending"?"pending":"rejected"}`}>{note.status}</span></div>
              <small>{note.supplier_name} · {note.branch_name} · Invoice {note.supplier_invoice_number} · {note.issued_on}</small>
              <div className="proc-card-detail">Prepared by {note.submitted_by}{note.decided_by?` · Decided by ${note.decided_by}`:""}</div>
              <p>{note.reason}</p>
              <div className="proc-price"><strong>{cash(note.total||note.estimated_total)}</strong><span>{note.status==="approved"?"Posted credit":"Estimated value"}</span></div>
              <div className="proc-detail-lines">{note.lines.map(line=><div key={line.id}>
                <span>{line.description} · {line.quantity} {line.unit}</span>
                <strong>{cash(line.credited_amount||line.estimated_amount)}</strong>
              </div>)}</div>
              {note.status==="pending"&&canHQ&&note.submitted_by!==username&&<div className="proc-actions">
                <button type="button" onClick={()=>{setError("");setDecision({note,action:"approve"});setPostingDate(today());setDecisionNote("")}}><Check size={14}/> Post supplier credit</button>
                <button type="button" onClick={()=>{setError("");setDecision({note,action:"reject"});setDecisionNote("")}}><X size={14}/> Reject</button>
              </div>}
              {note.journal&&<div className="proc-audit"><BadgeCheck size={15}/> Posted ledger correction #{note.journal}; original AP journal preserved.</div>}
              {note.decision_note&&<div className="proc-audit">{note.decision_note}</div>}
            </article>)}
            {!loading&&!notes.length&&<div className="section-empty"><FileMinus2 size={28}/><strong>No credit notes</strong><span>Supplier billing corrections, reviewed journals and HQ decisions will appear here.</span></div>}
          </div>
        </section>
      </div>
    </>}
    {view==="aging"&&<>
      <div className="proc-aging-control">
        <label>Report as at <input type="date" value={asOf} max={today()} onChange={e=>setAsOf(e.target.value)}/></label>
        <span><Clock3 size={16}/> Calculated from posted supplier AP, posted credits and independently attested, journal-posted bank settlements.</span>
        <button className="secondary" type="button" onClick={()=>exportCsv(
          `supplier-payables-${asOf}.csv`,
          ["Supplier","Invoice","Branch","Invoice date","Due date","Days overdue","Gross ₵","Credits ₵","Unpaid balance ₵","Age bucket"],
          visibleAging.map(x=>[x.supplier_name,x.invoice_number,x.branch_name,x.invoice_date,x.due_date,x.days_overdue,x.gross_amount,x.posted_credits,x.historical_bank_payments,x.bank_returns,x.reconciled_payments,x.unpaid_balance,x.age_bucket])
        )}>Export CSV</button>
      </div>
      <div className="proc-aging-kpis">
        <div><span>Unsettled payable balance</span><strong>{cash(aging?.totals.outstanding||0)}</strong><small>After posted credits and manually attested bank settlements</small></div>
        {agingBuckets.map(([key,label])=><button type="button" key={key}
          className={ageGroup===key?"active":""} onClick={()=>setAgeGroup(ageGroup===key?"all":key)}>
          <span>{label}</span><strong>{cash(aging?.totals[key as keyof Aging["totals"]]||0)}</strong>
        </button>)}
      </div>
      <section className="panel proc-aging-report">
        <div className="workflow-panel-top"><h3><FileText size={19}/> Supplier payable invoice register</h3><span>{visibleAging.length} INVOICES</span></div>
        <div className="table-scroll"><table>
          <thead><tr><th>Supplier / invoice</th><th>Branch</th><th>Due</th><th className="ledger-money">Gross ₵</th>
            <th className="ledger-money">Credits ₵</th><th className="ledger-money">Bank-paid ₵</th><th className="ledger-money">Returned ₵</th><th className="ledger-money">Unsettled ₵</th><th>Age</th></tr></thead>
          <tbody>{visibleAging.map(row=><tr key={row.invoice}><td><strong>{row.supplier_name}</strong><small>{row.invoice_number}</small></td>
            <td>{row.branch_name}</td><td>{row.due_date}</td><td className="ledger-money">{cash(row.gross_amount)}</td>
            <td className="ledger-money">{cash(row.posted_credits)}</td><td className="ledger-money">{cash(row.reconciled_payments)}</td><td className="ledger-money">{cash(row.bank_returns)}</td><td className="ledger-money"><strong>{cash(row.unpaid_balance)}</strong></td>
            <td>{row.days_overdue>0?`${row.days_overdue} days`:"Current"}</td></tr>)}</tbody>
        </table></div>
        {!loading&&!visibleAging.length&&<div className="section-empty"><FileText size={28}/><strong>No payable invoices for this selection</strong><span>Only posted invoices and credit notes dated on or before the chosen date are counted.</span></div>}
        <div className="proc-aging-footnote"><LockKeyhole size={16}/> This report deducts independently attested, posted bank settlements and restores liabilities after independently reviewed bank returns. Source CSV files are not authenticated by a live bank feed; pending instructions and unconfirmed reversals do not change AP.</div>
      </section>
    </>}
    {decision&&<div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget&&!busy)setDecision(null)}}>
      <section className="modal workflow-decision-modal" role="dialog" aria-modal="true" aria-label="Approve or reject supplier credit">
        <header className="modal-head"><div><small>INDEPENDENT HQ FINANCE REVIEW</small>
          <h2>{decision.action==="approve"?"Post supplier credit correction":"Reject supplier credit note"}</h2></div>
          <button className="icon-button" aria-label="Close" disabled={busy} onClick={()=>setDecision(null)}><X size={20}/></button></header>
        <div className="workflow-form">
          <p>{decision.note.supplier_credit_number} · {decision.note.supplier_name} · {cash(decision.note.estimated_total)}</p>
          {decision.action==="approve"&&<>
            <label>Credit journal posting date<input required type="date" min={decision.note.issued_on} max={today()} value={postingDate} onChange={e=>setPostingDate(e.target.value)}/></label>
            <div className="workflow-footnote"><LockKeyhole size={16}/> Requires an open accounting month. Approval will debit the original AP liability and credit the corresponding original expense or asset posting accounts.</div>
          </>}
          <label>Review note {decision.action==="reject"?"(required)":""}
            <textarea rows={3} minLength={decision.action==="reject"?8:undefined} maxLength={500} value={decisionNote}
              onChange={e=>setDecisionNote(e.target.value)} placeholder="Supplier document reference or rejection rationale"/>
          </label>
          <div className="workflow-decision-actions"><button className="secondary" disabled={busy} onClick={()=>setDecision(null)}>Cancel</button>
            <button className="primary" disabled={busy||(decision.action==="reject"&&decisionNote.trim().length<8)}
              onClick={()=>void confirmDecision()}><Check size={17}/> Confirm {decision.action}</button></div>
          {error&&<div className="form-error"><CircleAlert size={16}/>{error}</div>}
        </div>
      </section>
    </div>}
  </div>;
}
