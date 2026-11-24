"use client";
import {useConfirmAction} from "./ConfirmationProvider";
import { useCallback, useEffect, useMemo, useState } from "react";
import SupplierCreditsStudio from "./SupplierCreditsStudio";
import PurchaseOrderClosuresStudio from "./PurchaseOrderClosuresStudio";
import SupplierPaymentPlansStudio from "./SupplierPaymentPlansStudio";
import BankReconciliationStudio from "./BankReconciliationStudio";
import {
  ArrowRight, BadgeCheck, Boxes, Building2, Check, CheckCircle2, ChevronDown,
  CircleAlert, ClipboardCheck, FileCheck2, FileText, LockKeyhole, PackageCheck,
  Plus, Receipt, RefreshCw, ShieldCheck, ShoppingCart, Truck, Wallet, X, FileMinus2, Clock3,
} from "lucide-react";

type Branch={id:number;name:string;status:string;is_head_office:boolean};
type Supplier={id:number;code:string;name:string;email:string;phone:string;active:boolean};
type Account={id:number;code:string;name:string;type:string;active?:boolean;posting_allowed?:boolean};
type Budget={id:number;organisation:number;branch:number;branch_name:string;category:string;period_month:string;ceiling:string;available:string;po_committed:string;active:boolean};
type POLine={id:number;line_number:number;description:string;unit:string;quantity:string;unit_price:string;total:string;debit_account:number;account_code:string};
type Order={id:number;organisation:number;branch:number;branch_name:string;supplier:number;supplier_name:string;number:string;purpose:string;status:string;created_by:string;created_at:string;decided_by:string|null;decision_note:string;total:string;
  budget:number|null;budget_month:string|null;budget_category:string|null;budget_committed:string;budget_released:string;budget_reserved:string;closed_by:string|null;closed_at:string|null;lines:POLine[]};
type ReceiptLine={order_line:number;description:string;quantity:string;unit:string};
type Delivery={id:number;organisation:number;branch:number;branch_name:string;order:number;order_number:string;number:string;status:string;received_on:string;notes:string;received_by:string;verified_by:string|null;decision_note:string;lines:ReceiptLine[]};
type InvoiceLine={id:number;order_line:number;description:string;quantity:string;unit:string;unit_price:string;total:string;debit_account:number};
type Invoice={id:number;organisation:number;branch:number;branch_name:string;supplier:number;supplier_name:string;order:number;order_number:string;
  supplier_invoice_number:string;invoice_date:string;due_date:string;status:string;submitted_by:string;decided_by:string|null;journal:number|null;
  decision_note:string;total:string;credited_total:string;net_accrued:string;reconciled_paid:string;net_payable:string;lines:InvoiceLine[]};
type Props={organisationId:number;branchId:number|null;branches:Branch[];username:string;
  canHQ:boolean;canBuy:boolean;canReceive:boolean;canFinance:boolean};
type Decision={kind:"po";id:number;action:"approve"|"reject"|"cancel";label:string}|{kind:"receipt";id:number;action:"verify"|"reject";label:string}|{kind:"invoice";id:number;action:"approve"|"reject";label:string};

const today=()=>new Date().toISOString().slice(0,10);
const money=(value:string|number)=>"₵"+Number(value||0).toLocaleString("en-GH",{minimumFractionDigits:2,maximumFractionDigits:2});
const emptyItem=()=>({description:"",unit:"unit",quantity:"",unit_price:"",debit_account:""});
function cookie(){const m=typeof document==="undefined"?null:document.cookie.match(/(?:^|; )csrftoken=([^;]*)/);return m?decodeURIComponent(m[1]):""}
async function api<T>(path:string,init?:RequestInit):Promise<T>{
  const response=await fetch("/api/v1"+path,{credentials:"same-origin",cache:"no-store",...init,
    headers:{...(init?.body?{"Content-Type":"application/json"}:{}),
      ...(init?.method&&init.method!=="GET"&&init.method!=="HEAD"?{"X-CSRFToken":cookie()}:{}),...(init?.headers||{})}});
  let body:unknown=null;try{body=await response.json()}catch{}
  if(!response.ok){
    if(body&&typeof body==="object"){const o=body as Record<string,unknown>;
      throw new Error(Object.entries(o).map(([k,v])=>`${k}: ${Array.isArray(v)?v.join("; "):String(v)}`).join(" • "));}
    throw new Error(`Request failed (HTTP ${response.status})`);
  }
  return body as T;
}
function labelStatus(status:string){return status.replaceAll("_"," ").replace(/^./,c=>c.toUpperCase())}

export default function ProcurementStudio({organisationId,branchId,branches,username,canHQ,canBuy,canReceive,canFinance}:Props){
  const confirmAction=useConfirmAction();
  const [tab,setTab]=useState<"orders"|"receipts"|"invoices"|"suppliers"|"credits"|"aging"|"closures"|"payment_plans"|"bank_reconciliation">("orders");
  const [suppliers,setSuppliers]=useState<Supplier[]>([]);
  const [orders,setOrders]=useState<Order[]>([]);
  const [budgets,setBudgets]=useState<Budget[]>([]);
  const [receipts,setReceipts]=useState<Delivery[]>([]);
  const [invoices,setInvoices]=useState<Invoice[]>([]);
  const [expenseAccounts,setExpenseAccounts]=useState<Account[]>([]);
  const [liabilityAccounts,setLiabilityAccounts]=useState<Account[]>([]);
  const [loading,setLoading]=useState(false);const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");const [success,setSuccess]=useState("");

  const [editingSupplier,setEditingSupplier]=useState<number|null>(null);
  const [supplierCode,setSupplierCode]=useState("");const [supplierName,setSupplierName]=useState("");
  const [supplierEmail,setSupplierEmail]=useState("");const [supplierPhone,setSupplierPhone]=useState("");
  const [selectedBranch,setSelectedBranch]=useState("");
  const [selectedSupplier,setSelectedSupplier]=useState("");
  const [poBudget,setPoBudget]=useState("");
  const [orderNumber,setOrderNumber]=useState("");const [orderPurpose,setOrderPurpose]=useState("");
  const [orderLines,setOrderLines]=useState([emptyItem()]);
  const [deliveryOrder,setDeliveryOrder]=useState("");
  const [deliveryNumber,setDeliveryNumber]=useState("");const [receivedOn,setReceivedOn]=useState(today());
  const [deliveryNotes,setDeliveryNotes]=useState("");
  const [receiptQuantities,setReceiptQuantities]=useState<Record<number,string>>({});
  const [invoiceOrder,setInvoiceOrder]=useState("");const [supplierInvoiceNumber,setSupplierInvoiceNumber]=useState("");
  const [invoiceDate,setInvoiceDate]=useState(today());const [dueDate,setDueDate]=useState(today());
  const [invoiceQuantities,setInvoiceQuantities]=useState<Record<number,string>>({});
  const [claimedTotal,setClaimedTotal]=useState("");
  const [decision,setDecision]=useState<Decision|null>(null);
  const [reason,setReason]=useState("");
  const [postingDate,setPostingDate]=useState(today());
  const [payableAccount,setPayableAccount]=useState("");
  const [expanded,setExpanded]=useState<string|null>(null);

  const query=useMemo(()=>`?organisation=${organisationId}${branchId?"&branch="+branchId:""}`,[organisationId,branchId]);
  const reload=useCallback(async()=>{
    setLoading(true);setError("");
    try{
      const [s,p,r,i,a,ledger,b]=await Promise.all([
        api<Supplier[]>(`/suppliers/?organisation=${organisationId}`),
        api<Order[]>("/purchase-orders/"+query),
        api<Delivery[]>("/goods-receipts/"+query),
        canFinance?api<Invoice[]>("/supplier-invoices/"+query):Promise.resolve([] as Invoice[]),
        api<Account[]>(`/procurement-accounts/?organisation=${organisationId}`),
        canFinance?api<Account[]>(`/ledger-accounts/?organisation=${organisationId}`):Promise.resolve([] as Account[]),
        api<Budget[]>("/branch-budgets/"+query),
      ]);
      setSuppliers(s);setOrders(p);setReceipts(r);setInvoices(i);setExpenseAccounts(a);setBudgets(b);
      setLiabilityAccounts(ledger.filter(x=>x.type==="liability"&&x.active&&x.posting_allowed));
    }catch(e){setError(e instanceof Error?e.message:"Unable to load purchasing records.");}
    finally{setLoading(false)}
  },[organisationId,query,canFinance]);
  useEffect(()=>{void reload()},[reload]);
  useEffect(()=>{
    const list=branches.filter(b=>b.status==="active");
    setSelectedBranch(String(list.find(b=>b.id===branchId)?.id||list[0]?.id||""));
  },[branchId,branches]);
  const month=today().slice(0,7);
  const currentBranchBudgets=budgets.filter(b=>String(b.branch)===selectedBranch&&b.period_month.slice(0,7)===month);
  const needsBudget=currentBranchBudgets.length>0;
  const selectedBudgetRecord=currentBranchBudgets.find(b=>String(b.id)===poBudget);
  const eligibleOrders=orders.filter(o=>o.status==="approved");
  const selectedDeliveryOrder=eligibleOrders.find(o=>String(o.id)===deliveryOrder);
  const eligibleInvoiceOrders=orders.filter(o=>["approved","closed"].includes(o.status));
  const selectedInvoiceOrder=eligibleInvoiceOrders.find(o=>String(o.id)===invoiceOrder);
  const estimatedPO=orderLines.reduce((v,x)=>v+(Number(x.quantity||0)*Number(x.unit_price||0)),0);
  const expectedInvoice=selectedInvoiceOrder?.lines.reduce((v,x)=>v+
    Math.round(Number(invoiceQuantities[x.id]||0)*Number(x.unit_price)*100)/100,0)||0;
  const orderPending=orders.filter(x=>x.status==="pending").length;
  const receiptPending=receipts.filter(x=>x.status==="pending").length;
  const invoicePending=invoices.filter(x=>x.status==="pending").length;

  async function submit<T>(path:string,payload:object,message:string,method="POST"):Promise<T|undefined>{
    setBusy(true);setError("");setSuccess("");
    try{
      const result=await api<T>(path,{method,body:JSON.stringify(payload)});
      setSuccess(message);await reload();return result;
    }catch(e){setError(e instanceof Error?e.message:"Request could not be completed.");}
    finally{setBusy(false)}
  }
  async function createSupplier(e:React.FormEvent){
    e.preventDefault();
    const done=await submit<Supplier>(editingSupplier?`/suppliers/${editingSupplier}/`:"/suppliers/",{
      ...(editingSupplier?{}:{organisation:organisationId,code:supplierCode}),
      name:supplierName,email:supplierEmail,phone:supplierPhone,
    },editingSupplier?"Supplier profile updated and audited.":"Supplier profile created for this company.",
      editingSupplier?"PATCH":"POST");
    if(done){setEditingSupplier(null);setSupplierCode("");setSupplierName("");setSupplierEmail("");setSupplierPhone("");setSelectedSupplier(String(done.id))}
  }
  function editSupplier(s:Supplier){
    setError("");setEditingSupplier(s.id);setSupplierCode(s.code);setSupplierName(s.name);
    setSupplierEmail(s.email);setSupplierPhone(s.phone);
  }
  async function toggleSupplier(s:Supplier){
    await submit<Supplier>(`/suppliers/${s.id}/`,{active:!s.active},
      s.active?"Supplier disabled for new orders. Existing history preserved.":"Supplier reactivated.", "PATCH");
  }
  async function createOrder(e:React.FormEvent){
    e.preventDefault();
    const done=await submit<Order>("/purchase-orders/",{
      organisation:organisationId,branch:Number(selectedBranch),supplier:Number(selectedSupplier),
      ...(poBudget?{budget:Number(poBudget)}:{}),
      number:orderNumber,purpose:orderPurpose,
      lines:orderLines.map(x=>({...x,debit_account:Number(x.debit_account)})),
    },"Purchase order submitted for independent head-office approval.");
    if(done){setOrderNumber("");setOrderPurpose("");setPoBudget("");setOrderLines([emptyItem()])}
  }
  async function createReceipt(e:React.FormEvent){
    e.preventDefault();
    if(!selectedDeliveryOrder)return;
    const lines=selectedDeliveryOrder.lines.filter(x=>Number(receiptQuantities[x.id]||0)>0).map(x=>({order_line:x.id,quantity:receiptQuantities[x.id]}));
    const done=await submit<Delivery>("/goods-receipts/",{
      order:selectedDeliveryOrder.id,number:deliveryNumber,received_on:receivedOn,notes:deliveryNotes,lines,
    },"Delivery recorded. Another authorized receiving officer must verify it.");
    if(done){setDeliveryOrder("");setDeliveryNumber("");setReceiptQuantities({});setDeliveryNotes("")}
  }
  async function createInvoice(e:React.FormEvent){
    e.preventDefault();
    if(!selectedInvoiceOrder)return;
    const lines=selectedInvoiceOrder.lines.filter(x=>Number(invoiceQuantities[x.id]||0)>0).map(x=>({
      order_line:x.id,quantity:invoiceQuantities[x.id],
    }));
    const done=await submit<Invoice>("/supplier-invoices/",{
      order:selectedInvoiceOrder.id,supplier_invoice_number:supplierInvoiceNumber,
      invoice_date:invoiceDate,due_date:dueDate,claimed_total:claimedTotal,lines,
    },"Supplier invoice captured. HQ finance must verify three-way matching and authorize AP posting.");
    if(done){setInvoiceOrder("");setSupplierInvoiceNumber("");setClaimedTotal("");setInvoiceQuantities({})}
  }
  async function decide(){
    if(!decision)return;
    const path=decision.kind==="po"?`/purchase-orders/${decision.id}/decision/`:
      decision.kind==="receipt"?`/goods-receipts/${decision.id}/decision/`:
      `/supplier-invoices/${decision.id}/decision/`;
    const payload={
      decision:decision.action,reason,
      ...(decision.kind==="invoice"&&decision.action==="approve"?{
        posting_date:postingDate,ap_account:Number(payableAccount),
      }:{}),
    };
    const done=await submit<Record<string,unknown>>(path,payload,
      decision.kind==="invoice"&&decision.action==="approve"?
        "Three-way matched supplier invoice approved and posted to accounts payable exactly once.":
        decision.kind==="receipt"&&decision.action==="verify"?
          "Receipt verified. Its accepted quantities can now support supplier invoice matching.":
          `Procurement record ${decision.action==="approve"?"approved":decision.action==="verify"?"verified":decision.action==="cancel"?"cancelled":"rejected"}.`);
    if(done){setDecision(null);setReason("")}
  }
  function openDecision(kind:Decision["kind"],id:number,action:Decision["action"],label:string){
    setError("");setDecision({kind,id,action,label} as Decision);setReason("");setPostingDate(today());
    setPayableAccount(String(liabilityAccounts.find(a=>a.code==="2000")?.id||liabilityAccounts[0]?.id||""));
  }
  const updateOrderLine=(index:number,field:keyof ReturnType<typeof emptyItem>,value:string)=>
    setOrderLines(lines=>lines.map((x,i)=>i===index?{...x,[field]:value}:x));
  return <div className="workflow-root procurement-root">
    <div className="studio-intro"><div className="studio-intro-icon"><ShoppingCart size={24}/></div>
      <div><h2>Accountable purchasing, from approved order to verified invoice.</h2>
        <p>Head office approves purchasing commitments. Branch operations independently confirm delivery; finance matches supplier claims against real receipts before accruing payables.</p></div>
      <span className="studio-company">PURCHASE TO PAY</span>
    </div>
    <div className="procurement-stats">
      {[["Active suppliers",suppliers.filter(x=>x.active).length,Building2],
        ["Orders to approve",orderPending,ShoppingCart],
        ["Deliveries to verify",receiptPending,Truck],
        ["Invoices awaiting match",canFinance?invoicePending:null,FileCheck2]].map(([label,value,Icon])=>{
          const ItemIcon=Icon as typeof ShoppingCart;
          return <div className="procurement-stat" key={String(label)}><span className="procurement-stat-icon"><ItemIcon size={19}/></span>
            <span>{label as string}</span><strong>{value===null?"—":Number(value).toLocaleString()}</strong></div>;
        })}
    </div>
    <div className="studio-tabs procurement-tabs">
      {([["orders","Purchase orders",ShoppingCart],["receipts","Goods & services received",PackageCheck],
        ["invoices","Supplier invoices",Receipt],["credits","Supplier credit notes",FileMinus2],
        ["aging","Payables ageing",Clock3],["payment_plans","Payment plans",Wallet],
        ["bank_reconciliation","Bank reconciliation",BadgeCheck],
        ["closures","PO closures",ClipboardCheck],
        ["suppliers","Supplier directory",Building2]] as const).filter(([name])=>
        !["invoices","credits","aging","payment_plans","bank_reconciliation"].includes(name)||canFinance).map(([name,label,Icon])=>
        <button key={name} className={tab===name?"selected":""} onClick={()=>setTab(name)}><Icon size={16}/>{label}</button>)}
      <button className="procurement-refresh" type="button" onClick={()=>reload()} title="Refresh records"><RefreshCw size={16}/>{loading?"Loading…":"Refresh"}</button>
    </div>
    {error&&<div className="form-error workflow-note"><CircleAlert size={17}/>{error}</div>}
    {success&&<div className="studio-success workflow-note"><CheckCircle2 size={17}/>{success}</div>}
    {tab==="closures"&&
      <PurchaseOrderClosuresStudio organisationId={organisationId} branchId={branchId}
        username={username} canHQ={canHQ} canBuy={canBuy} onChanged={()=>void reload()}/>}
    {tab==="payment_plans"&&canFinance&&
      <SupplierPaymentPlansStudio organisationId={organisationId} branchId={branchId}
        username={username} canHQ={canHQ} canFinance={canFinance} onChanged={()=>void reload()}/>}
    {tab==="bank_reconciliation"&&canFinance&&
      <BankReconciliationStudio organisationId={organisationId} branchId={branchId}
        branches={branches} username={username} canHQ={canHQ} canFinance={canFinance}
        onChanged={()=>void reload()}/>}
    {(tab==="credits"||tab==="aging")&&canFinance&&
      <SupplierCreditsStudio organisationId={organisationId} branchId={branchId} username={username}
        view={tab} canHQ={canHQ} onChanged={()=>void reload()}/>}
    {tab==="suppliers"&&<div className="workflow-columns">
      <section className="panel workflow-panel">
        <div className="workflow-panel-top"><h3><Plus size={19}/>{editingSupplier?"Edit company supplier":"Register company supplier"}</h3><span>HQ ADMINISTRATION</span></div>
        {canHQ?<form className="workflow-form" onSubmit={createSupplier}><p>Register vetted vendors once for the whole company. Only authorized head-office finance can create supplier profiles.</p>
          <label>Supplier code<input required disabled={editingSupplier!==null} minLength={2} maxLength={35} value={supplierCode} onChange={e=>setSupplierCode(e.target.value)} placeholder="e.g. SUP-FUEL-01"/></label>
          <label>Legal or trading name<input required minLength={2} maxLength={180} value={supplierName} onChange={e=>setSupplierName(e.target.value)} placeholder="Registered supplier name"/></label>
          <label>Supplier email<input type="email" value={supplierEmail} onChange={e=>setSupplierEmail(e.target.value)}/></label>
          <label>Telephone<input maxLength={45} value={supplierPhone} onChange={e=>setSupplierPhone(e.target.value)}/></label>
          <button className="primary" type="submit" disabled={busy}><Plus size={16}/>{editingSupplier?"Save supplier profile":"Register supplier"}</button>
          {editingSupplier!==null&&<button className="secondary" type="button" onClick={()=>{setEditingSupplier(null);setSupplierCode("");setSupplierName("");setSupplierEmail("");setSupplierPhone("")}}>Cancel editing</button>}
          <div className="workflow-footnote"><LockKeyhole size={15}/> Supplier bank details and actual payments are not processed through this workspace.</div>
        </form>:<div className="workflow-empty"><LockKeyhole size={21}/> Supplier onboarding is controlled by head-office finance. Existing vetted suppliers are shown here for all authorized branches.</div>}
      </section>
      <section className="panel workflow-panel"><div className="workflow-panel-top"><h3><Building2 size={19}/> Company suppliers</h3><span>{suppliers.length} RECORDS</span></div>
        <div className="proc-list">{suppliers.map(s=><article key={s.id} className="proc-card">
          <div className="proc-card-head"><strong>{s.name}</strong><span className={`workflow-status ${s.active?"approved":"rejected"}`}>{s.active?"Active":"Inactive"}</span></div>
          <small>{s.code}</small><div className="proc-card-detail">{s.email||"No email provided"}{s.phone?" · "+s.phone:""}</div>
          {canHQ&&<div className="proc-actions">
            <button type="button" onClick={()=>editSupplier(s)}>Edit profile</button>
            <button type="button" disabled={busy} onClick={async()=>{
              if(await confirmAction({
                title:s.active?"Disable supplier for new orders":"Reactivate supplier",
                description:s.active?
                  `Stop new purchasing against ${s.name}. Existing orders, invoices, payments and audit history will remain available.`:
                  `Reactivate ${s.name} for new purchasing, subject to normal approval and compliance controls.`,
                confirmLabel:s.active?"Disable supplier":"Reactivate supplier",
                tone:s.active?"danger":"standard",
              }))void toggleSupplier(s);
            }}>{s.active?"Disable":"Reactivate"}</button>
          </div>}
        </article>)}
        {!loading&&!suppliers.length&&<div className="section-empty"><Building2 size={26}/><strong>No suppliers registered</strong><span>Head office can create vetted company supplier accounts before purchasing starts.</span></div>}</div>
      </section>
    </div>}
    {tab==="orders"&&<div className="workflow-columns">
      <section className="panel workflow-panel"><div className="workflow-panel-top"><h3><ShoppingCart size={19}/> Prepare purchase order</h3><span>BRANCH PROCUREMENT</span></div>
        {canBuy?<form className="workflow-form" onSubmit={createOrder}>
          <p>Specify actual quantities, negotiated unit prices and the posting account. Every order begins pending and must be independently approved by HQ finance.</p>
          <div className="proc-form-grid">
            <label>Operating branch<select required value={selectedBranch} onChange={e=>{setSelectedBranch(e.target.value);setPoBudget("")}}><option value="">Choose branch</option>
              {branches.filter(b=>b.status==="active").map(b=><option value={b.id} key={b.id}>{b.name}</option>)}</select></label>
            <label>Supplier<select required value={selectedSupplier} onChange={e=>setSelectedSupplier(e.target.value)}><option value="">Choose supplier</option>
              {suppliers.filter(s=>s.active).map(s=><option key={s.id} value={s.id}>{s.name} · {s.code}</option>)}</select></label>
          </div>
          <label>Current-month spending allocation {needsBudget?"(required)":""}
            <select required={needsBudget} value={poBudget} onChange={e=>setPoBudget(e.target.value)}>
              <option value="">{needsBudget?"Choose a branch budget category":"No monthly budget configured · unreserved"}</option>
              {currentBranchBudgets.filter(b=>b.active).map(b=>
                <option key={b.id} value={b.id}>{b.category.replaceAll("_"," ")} · {b.period_month.slice(0,7)} · Available {money(b.available)}</option>)}
            </select>
          </label>
          <div className="workflow-footnote"><Wallet size={16}/>
            {needsBudget?"Head-office approval will reserve this order's full value against the selected branch category. Expense requests use the same limit.":
              "No budget is configured for this branch this month. This order will be explicitly unreserved; head office should configure a budget for enforced limits."}
          </div>
          {selectedBudgetRecord&&<div className="proc-budget-status">
            <span>Budget available <strong>{money(selectedBudgetRecord.available)}</strong></span>
            <span>Order request <strong>{money(estimatedPO)}</strong></span>
            <span>Remaining if approved <strong>{money(Number(selectedBudgetRecord.available)-estimatedPO)}</strong></span>
          </div>}
          <label>Purchase order number<input required minLength={3} maxLength={65} value={orderNumber} onChange={e=>setOrderNumber(e.target.value)} placeholder="e.g. PO-2026-0001"/></label>
          <label>Procurement justification<textarea required minLength={8} maxLength={800} rows={2} value={orderPurpose} onChange={e=>setOrderPurpose(e.target.value)}/></label>
          <div className="proc-line-heading"><strong>Order items and services</strong><button type="button" className="secondary" disabled={orderLines.length>=30} onClick={()=>setOrderLines([...orderLines,emptyItem()])}><Plus size={14}/> Add item</button></div>
          {orderLines.map((line,index)=><div className="proc-line-editor" key={index}>
            <div className="proc-line-heading"><strong>LINE {index+1}</strong>
              {orderLines.length>1&&<button type="button" aria-label="Remove item" onClick={()=>setOrderLines(orderLines.filter((_,i)=>i!==index))}><X size={15}/></button>}</div>
            <label>Goods / service description<input required minLength={3} maxLength={220} value={line.description} onChange={e=>updateOrderLine(index,"description",e.target.value)}/></label>
            <label>Asset or expense account<select required value={line.debit_account} onChange={e=>updateOrderLine(index,"debit_account",e.target.value)}><option value="">Choose accounting code</option>
              {expenseAccounts.map(a=><option value={a.id} key={a.id}>{a.code} · {a.name} ({a.type})</option>)}</select></label>
            <div className="proc-form-grid proc-qty-grid"><label>Quantity<input required type="number" step=".001" min=".001" value={line.quantity} onChange={e=>updateOrderLine(index,"quantity",e.target.value)}/></label>
              <label>Unit<input maxLength={24} required value={line.unit} onChange={e=>updateOrderLine(index,"unit",e.target.value)} placeholder="item, litre, hour"/></label>
              <label>Unit cost (₵)<input required type="number" min=".01" step=".01" value={line.unit_price} onChange={e=>updateOrderLine(index,"unit_price",e.target.value)}/></label></div>
            <div className="proc-line-total">Item value <strong>{money(Number(line.quantity||0)*Number(line.unit_price||0))}</strong></div>
          </div>)}
          <div className="proc-order-total"><span>Estimated purchase value</span><strong>{money(estimatedPO)}</strong></div>
          <button className="primary" disabled={busy||expenseAccounts.length===0||(needsBudget&&!poBudget)} type="submit">Submit order to HQ <ArrowRight size={17}/></button>
          <div className="workflow-footnote"><ShieldCheck size={16}/> PO submission neither spends money nor creates a general-ledger posting.</div>
        </form>:<div className="workflow-empty"><LockKeyhole size={20}/> This role is not authorized to create purchase orders.</div>}
      </section>
      <section className="panel workflow-panel"><div className="workflow-panel-top"><h3><ClipboardCheck size={19}/> Purchase order register</h3><span>{orderPending} AWAIT APPROVAL</span></div>
        <div className="proc-list">{orders.map(order=><article className="proc-card" key={order.id}>
          <div className="proc-card-head"><strong>{order.number}</strong><span className={`workflow-status ${["approved","closed"].includes(order.status)?"approved":order.status==="pending"?"pending":"rejected"}`}>{labelStatus(order.status)}</span></div>
          <small>{order.supplier_name} · {order.branch_name} · Prepared by {order.created_by}</small>
          <div className="proc-audit"><Wallet size={15}/>{order.budget?
            `${order.budget_category?.replaceAll("_"," ")} · ${order.budget_month?.slice(0,7)} · ${order.status==="approved"?"Committed":order.status==="closed"?"Retained":"Requested"} ${money(order.status==="closed"?order.budget_reserved:order.budget_committed)}`:
            "Unbudgeted · No purchase-order spending ceiling linked"}</div>
          {order.status==="closed"&&<div className="proc-audit">
            <ClipboardCheck size={15}/> Closed by {order.closed_by||"HQ"} · Original {money(order.budget_committed)} · Released {money(order.budget_released)} · Retained {money(order.budget_reserved)}
          </div>}
          <p>{order.purpose}</p>
          <div className="proc-price"><strong>{money(order.total)}</strong><button type="button" onClick={()=>setExpanded(expanded===`po${order.id}`?null:`po${order.id}`)}><ChevronDown size={15}/> {order.lines.length} lines</button></div>
          {expanded===`po${order.id}`&&<div className="proc-detail-lines">{order.lines.map(l=><div key={l.id}><span>{l.description} · {l.quantity} {l.unit}</span><strong>{money(l.total)}</strong></div>)}</div>}
          {order.status==="pending"&&<div className="proc-actions">
            {canHQ&&order.created_by!==username&&<><button onClick={()=>openDecision("po",order.id,"approve",order.number)}><Check size={14}/> Approve</button>
              <button onClick={()=>openDecision("po",order.id,"reject",order.number)}><X size={14}/> Reject</button></>}
            {(order.created_by===username||canHQ)&&<button onClick={()=>openDecision("po",order.id,"cancel",order.number)}>Cancel</button>}
          </div>}
          {order.decided_by&&<div className="proc-audit">Decision by {order.decided_by}{order.decision_note?" · "+order.decision_note:""}</div>}
        </article>)}
        {!loading&&!orders.length&&<div className="section-empty"><ShoppingCart size={26}/><strong>No purchase orders</strong><span>Submitted purchase requests and their HQ decisions will appear here.</span></div>}</div>
      </section>
    </div>}
    {tab==="receipts"&&<div className="workflow-columns">
      <section className="panel workflow-panel"><div className="workflow-panel-top"><h3><Truck size={19}/> Record goods or service acceptance</h3><span>OPERATIONS</span></div>
        {canReceive?<form className="workflow-form" onSubmit={createReceipt}>
          <p>Record what was physically delivered or performed against an approved PO. A different receiving officer must confirm the record before invoices can match.</p>
          <label>Approved purchase order<select value={deliveryOrder} required onChange={e=>{setDeliveryOrder(e.target.value);setReceiptQuantities({})}}><option value="">Choose approved purchase order</option>
            {eligibleOrders.map(o=><option key={o.id} value={o.id}>{o.number} · {o.supplier_name} · {o.branch_name}</option>)}</select></label>
          <div className="proc-form-grid"><label>Delivery / acceptance reference<input required minLength={3} maxLength={65} value={deliveryNumber} onChange={e=>setDeliveryNumber(e.target.value)} placeholder="GRN-2026-0001"/></label>
            <label>Date received<input required type="date" max={today()} value={receivedOn} onChange={e=>setReceivedOn(e.target.value)}/></label></div>
          {selectedDeliveryOrder&&<div className="proc-match-editor"><strong>Actual accepted quantities</strong>
            {selectedDeliveryOrder.lines.map(l=><label key={l.id}>{l.description} · ordered {l.quantity} {l.unit}
              <input type="number" min="0" step=".001" max={l.quantity} value={receiptQuantities[l.id]||""}
                onChange={e=>setReceiptQuantities(x=>({...x,[l.id]:e.target.value}))} placeholder="0.000"/></label>)}</div>}
          <label>Receiving evidence / notes<textarea rows={3} maxLength={500} value={deliveryNotes} onChange={e=>setDeliveryNotes(e.target.value)} placeholder="Delivery note, inspection observations, or service acceptance"/></label>
          <button type="submit" className="primary" disabled={busy||!deliveryOrder}>Submit receipt for verification <ArrowRight size={16}/></button>
        </form>:<div className="workflow-empty"><LockKeyhole size={20}/> Only authorized branch operations staff can record or verify physical delivery.</div>}
      </section>
      <section className="panel workflow-panel"><div className="workflow-panel-top"><h3><PackageCheck size={19}/> Delivery verification register</h3><span>{receiptPending} NEED VERIFICATION</span></div>
        <div className="proc-list">{receipts.map(r=><article className="proc-card" key={r.id}>
          <div className="proc-card-head"><strong>{r.number}</strong><span className={`workflow-status ${r.status==="verified"?"approved":r.status==="pending"?"pending":"rejected"}`}>{labelStatus(r.status)}</span></div>
          <small>PO {r.order_number} · {r.branch_name} · {r.received_on}</small>
          <div className="proc-card-detail">Received by {r.received_by}{r.verified_by?" · Verified by "+r.verified_by:""}</div>
          <div className="proc-detail-lines">{r.lines.map(l=><div key={l.order_line}><span>{l.description}</span><strong>{l.quantity} {l.unit}</strong></div>)}</div>
          {r.status==="pending"&&canReceive&&r.received_by!==username&&<div className="proc-actions">
            <button onClick={()=>openDecision("receipt",r.id,"verify",r.number)}><Check size={14}/> Verify delivery</button>
            <button onClick={()=>openDecision("receipt",r.id,"reject",r.number)}><X size={14}/> Reject</button>
          </div>}
          {r.decision_note&&<div className="proc-audit">{r.decision_note}</div>}
        </article>)}
        {!loading&&!receipts.length&&<div className="section-empty"><Truck size={26}/><strong>No deliveries recorded</strong><span>Receiving evidence is required before supplier invoices can be approved.</span></div>}</div>
      </section>
    </div>}
    {tab==="invoices"&&canFinance&&<div className="workflow-columns">
      <section className="panel workflow-panel"><div className="workflow-panel-top"><h3><Receipt size={19}/> Submit supplier invoice for match</h3><span>ACCOUNTS PAYABLE</span></div>
        <form className="workflow-form" onSubmit={createInvoice}>
          <p>Capture supplier invoice quantities and the supplier&apos;s claimed total. A closed PO may receive a late invoice only for quantities and value verified before closure. New deliveries remain blocked.</p>
          <label>Approved supplier purchase order<select required value={invoiceOrder} onChange={e=>{setInvoiceOrder(e.target.value);setInvoiceQuantities({});setClaimedTotal("")}}>
            <option value="">Choose purchase order</option>{eligibleInvoiceOrders.map(o=><option key={o.id} value={o.id}>{o.number} · {o.supplier_name} · {o.branch_name}{o.status==="closed"?" · closed (verified deliveries only)":""}</option>)}</select></label>
          <label>Supplier invoice reference<input required minLength={3} maxLength={90} value={supplierInvoiceNumber} onChange={e=>setSupplierInvoiceNumber(e.target.value)} placeholder="Vendor's original invoice number"/></label>
          <div className="proc-form-grid"><label>Invoice date<input required type="date" value={invoiceDate} onChange={e=>setInvoiceDate(e.target.value)}/></label>
            <label>Due date<input required type="date" min={invoiceDate} value={dueDate} onChange={e=>setDueDate(e.target.value)}/></label></div>
          {selectedInvoiceOrder&&<div className="proc-match-editor"><strong>Invoice allocations by PO line</strong>
            {selectedInvoiceOrder.lines.map(l=><label key={l.id}>{l.description} · {l.quantity} {l.unit} at {money(l.unit_price)}
              <input type="number" step=".001" min="0" max={l.quantity} value={invoiceQuantities[l.id]||""}
                onChange={e=>setInvoiceQuantities(v=>({...v,[l.id]:e.target.value}))} placeholder="0.000"/></label>)}
            <div className="proc-order-total"><span>Expected value at PO prices</span><strong>{money(expectedInvoice)}</strong></div>
          </div>}
          <label>Supplier&apos;s invoice total (₵)<input required type="number" min=".01" step=".01" value={claimedTotal} onChange={e=>setClaimedTotal(e.target.value)} placeholder="Enter amount stated on supplier invoice"/></label>
          <button className="primary" type="submit" disabled={busy||!invoiceOrder}>Submit for HQ three-way match <ArrowRight size={16}/></button>
          <div className="workflow-footnote"><ShieldCheck size={16}/> Invoice approval posts an accrued payable to the general ledger. It does not pay the supplier.</div>
        </form>
      </section>
      <section className="panel workflow-panel"><div className="workflow-panel-top"><h3><FileCheck2 size={19}/> Three-way matching register</h3><span>{invoicePending} PENDING</span></div>
        <div className="proc-list">{invoices.map(i=><article className="proc-card" key={i.id}>
          <div className="proc-card-head"><strong>{i.supplier_invoice_number}</strong><span className={`workflow-status ${i.status==="approved"?"approved":i.status==="pending"?"pending":"rejected"}`}>{labelStatus(i.status)}</span></div>
          <small>{i.supplier_name} · PO {i.order_number} · {i.branch_name}</small>
          <div className="proc-card-detail">Supplier invoice {i.invoice_date} · Due {i.due_date} · Submitted by {i.submitted_by}</div>
          <div className="proc-price"><strong>{money(i.status==="approved"?i.net_payable:i.total)}</strong><button type="button" onClick={()=>setExpanded(expanded===`inv${i.id}`?null:`inv${i.id}`)}><ChevronDown size={15}/> {i.lines.length} lines</button></div>
          {i.status==="approved"&&(Number(i.credited_total)>0||Number(i.reconciled_paid)>0)&&<div className="proc-audit">
            Original {money(i.total)} · Credited {money(i.credited_total)} · Statement-reconciled {money(i.reconciled_paid)} · Unpaid {money(i.net_payable)}</div>}
          {expanded===`inv${i.id}`&&<div className="proc-detail-lines">{i.lines.map(l=><div key={l.order_line}><span>{l.description} · {l.quantity} {l.unit}</span><strong>{money(l.total)}</strong></div>)}</div>}
          {i.status==="pending"&&canHQ&&i.submitted_by!==username&&<div className="proc-actions">
            <button onClick={()=>openDecision("invoice",i.id,"approve",i.supplier_invoice_number)}><BadgeCheck size={14}/> Match & post AP</button>
            <button onClick={()=>openDecision("invoice",i.id,"reject",i.supplier_invoice_number)}><X size={14}/> Reject</button></div>}
          {i.status==="approved"&&<div className="proc-audit"><CheckCircle2 size={15}/> Posted to ledger journal #{i.journal}. No money sent.</div>}
          {i.decision_note&&<div className="proc-audit">{i.decision_note}</div>}
        </article>)}
        {!loading&&!invoices.length&&<div className="section-empty"><Receipt size={26}/><strong>No supplier invoices submitted</strong><span>Approved matched invoices will have a linked general-ledger posting and remain available for audit.</span></div>}</div>
      </section>
    </div>}
    {decision&&<div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget&&!busy)setDecision(null)}}>
      <section className="modal workflow-decision-modal" role="dialog" aria-modal="true" aria-label="Confirm procurement approval">
        <header className="modal-head"><div><small>AUDITED PROCUREMENT DECISION</small><h2>{labelStatus(decision.action)} {decision.kind==="po"?"purchase order":decision.kind==="receipt"?"delivery":"supplier invoice"}</h2></div>
          <button className="icon-button" onClick={()=>setDecision(null)} disabled={busy} aria-label="Close"><X size={20}/></button></header>
        <div className="workflow-form"><p><strong>{decision.label}</strong> — {decision.action==="approve"&&decision.kind==="invoice"?
          "This action will create a real double-entry accrued payable once the receipt and PO quantities match.":
          "Confirm the intended review decision before updating the procurement register."}</p>
          {decision.kind==="invoice"&&decision.action==="approve"&&<>
            <label>General ledger posting date<input type="date" required max={today()} value={postingDate} onChange={e=>setPostingDate(e.target.value)}/></label>
            <label>Accounts payable liability account<select required value={payableAccount} onChange={e=>setPayableAccount(e.target.value)}>
              <option value="">Select liabilities ledger code</option>{liabilityAccounts.map(a=><option value={a.id} key={a.id}>{a.code} · {a.name}</option>)}</select></label>
            <div className="workflow-footnote"><LockKeyhole size={16}/> The selected period must already be open. Posted expense and payable journal lines cannot be edited or posted again.</div>
          </>}
          <label>Decision note {decision.action==="reject"?"(required)":""}<textarea rows={3} maxLength={500} minLength={decision.action==="reject"?8:undefined}
            value={reason} onChange={e=>setReason(e.target.value)} placeholder="Receipt evidence, matched documents, or reason for rejection"/></label>
          <div className="workflow-decision-actions"><button className="secondary" onClick={()=>setDecision(null)} disabled={busy}>Cancel</button>
            <button className="primary" onClick={decide} disabled={busy||(decision.action==="reject"&&reason.trim().length<8)||
              (decision.kind==="invoice"&&decision.action==="approve"&&!payableAccount)}><Check size={17}/> Confirm decision</button></div>
          {error&&<div className="form-error"><CircleAlert size={15}/>{error}</div>}
        </div>
      </section>
    </div>}
  </div>;
}
