"use client";
import {useConfirmAction} from "./ConfirmationProvider";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ArrowRight, BookOpen, Check, CheckCircle2, ChevronDown, CircleAlert,
  FileCheck2, FileMinus2, FilePlus2, Landmark, LockKeyhole, Plus, RefreshCw,
  ScrollText, ShieldCheck, Wallet, X,
} from "lucide-react";

type Branch={id:number;name:string;status:string;is_head_office:boolean};
type Account={id:number;organisation:number;code:string;name:string;type:string;parent:number|null;active:boolean;posting_allowed:boolean};
type Period={id:number;organisation:number;month:string;status:"open"|"locked";locked_at:string|null};
type LedgerLine={id:number;line_number:number;account:number;account_code:string;account_name:string;memo:string;debit:string;credit:string};
type Journal={id:number;organisation:number;branch:number;branch_name:string;period:number;entry_date:string;reference:string;description:string;
  status:"draft"|"posted"|"reversed"|"void";created_by:string;posted_by:string|null;created_at:string;posted_at:string|null;reversal_of:number|null;total:string;lines:LedgerLine[]};
type TrialBalance={organisation:number;branch:number|null;as_of:string;accounts:{account:number;code:string;name:string;type:string;debit:string;credit:string;movement_debit:string;movement_credit:string}[];totals:{debit:string;credit:string;movement_debit:string;movement_credit:string;balanced:boolean};basis:string};
type Income={organisation:number;branch:number|null;from:string;to:string;branches:{branch:number;name:string;revenue:string;expenses:string;net_result:string}[];
  totals:{revenue:string;expenses:string;net_result:string};basis:string};
type Props={organisationId:number;branchId:number|null;branches:Branch[];canManage:boolean;canDraft:boolean;username:string};
type DraftLine={account:string;debit:string;credit:string;memo:string};
type Decision={type:"post"|"void"|"reverse";journal:Journal}|{type:"lock";period:Period};
const today=()=>new Date().toISOString().slice(0,10);
const month=()=>today().slice(0,7);
const money=(value:string|number)=>"₵"+Number(value||0).toLocaleString("en-GH",{minimumFractionDigits:2,maximumFractionDigits:2});
const defaultLines=():DraftLine[]=>[{account:"",debit:"",credit:"",memo:""},{account:"",debit:"",credit:"",memo:""}];
function csrf(){const match=typeof document==="undefined"?null:document.cookie.match(/(?:^|; )csrftoken=([^;]*)/);return match?decodeURIComponent(match[1]):""}
async function api<T>(url:string,config?:RequestInit):Promise<T>{
  const response=await fetch("/api/v1"+url,{
    credentials:"same-origin",cache:"no-store",...config,
    headers:{...(config?.body?{"Content-Type":"application/json"}:{}),
      ...(config?.method&&config.method!=="GET"&&config.method!=="HEAD"?{"X-CSRFToken":csrf()}:{}),
      ...(config?.headers||{})}
  });
  let result:unknown=null;
  try{result=await response.json()}catch{}
  if(!response.ok){
    if(result&&typeof result==="object"){
      const object=result as Record<string,unknown>;
      throw new Error(Object.entries(object).map(([k,v])=>`${k}: ${Array.isArray(v)?v.join("; "):String(v)}`).join(" · "));
    }
    throw new Error(`Request failed with HTTP ${response.status}`);
  }
  return result as T;
}
function downloadCsv(name:string,headers:string[],rows:(string|number)[][]){
  const safe=(v:string|number)=>{
    let text=String(v??"");
    if(/^[=+@-]/.test(text))text="'"+text;
    return '"'+text.replaceAll('"','""')+'"';
  };
  const csv=[headers,...rows].map(row=>row.map(safe).join(",")).join("\r\n");
  const file=new Blob(["\uFEFF"+csv],{type:"text/csv;charset=utf-8;"});
  const url=URL.createObjectURL(file);
  const link=document.createElement("a");link.href=url;link.download=name;document.body.appendChild(link);link.click();link.remove();
  URL.revokeObjectURL(url);
}
const TYPES:[string,string][]=[["asset","Asset"],["liability","Liability"],["equity","Equity"],["revenue","Revenue"],["expense","Expense"]];

export default function LedgerStudio({organisationId,branchId,branches,canManage,canDraft,username}:Props){
  const confirmAction=useConfirmAction();
  const [section,setSection]=useState<"reports"|"journals"|"accounts"|"periods">("reports");
  const [accounts,setAccounts]=useState<Account[]>([]);
  const [periods,setPeriods]=useState<Period[]>([]);
  const [journals,setJournals]=useState<Journal[]>([]);
  const [trial,setTrial]=useState<TrialBalance|null>(null);
  const [income,setIncome]=useState<Income|null>(null);
  const [from,setFrom]=useState(month()+"-01");
  const [asOf,setAsOf]=useState(today());
  const [journalBranch,setJournalBranch]=useState("");
  const [journalPeriod,setJournalPeriod]=useState("");
  const [journalDate,setJournalDate]=useState(today());
  const [reference,setReference]=useState("");
  const [description,setDescription]=useState("");
  const [lines,setLines]=useState<DraftLine[]>(defaultLines);
  const [newAccountCode,setNewAccountCode]=useState("");
  const [newAccountName,setNewAccountName]=useState("");
  const [newAccountType,setNewAccountType]=useState("expense");
  const [newPeriodMonth,setNewPeriodMonth]=useState(month());
  const [decision,setDecision]=useState<Decision|null>(null);
  const [decisionReason,setDecisionReason]=useState("");
  const [reversalDate,setReversalDate]=useState(today());
  const [expanded,setExpanded]=useState<number|null>(null);
  const [loading,setLoading]=useState(false);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [success,setSuccess]=useState("");
  const query=useMemo(()=>`organisation=${organisationId}${branchId?"&branch="+branchId:""}`,[organisationId,branchId]);
  const reload=useCallback(async()=>{
    setLoading(true);setError("");
    try{
      const [a,p,j,t,i]=await Promise.all([
        api<Account[]>(`/ledger-accounts/?organisation=${organisationId}`),
        api<Period[]>(`/ledger-periods/?organisation=${organisationId}`),
        api<Journal[]>(`/ledger-journals/?${query}`),
        api<TrialBalance>(`/ledger-trial-balance/?${query}&as_of=${asOf}`),
        api<Income>(`/ledger-income-statement/?${query}&from=${from}&to=${asOf}`),
      ]);
      setAccounts(a);setPeriods(p);setJournals(j);setTrial(t);setIncome(i);
      if(!journalPeriod&&p.length)setJournalPeriod(String(p.find(x=>x.month.startsWith(month())&&x.status==="open")?.id||p.find(x=>x.status==="open")?.id||""));
    }catch(e){setError(e instanceof Error?e.message:"Unable to retrieve the accounting records.");}
    finally{setLoading(false)}
  },[organisationId,query,asOf,from,journalPeriod]);
  useEffect(()=>{void reload()},[reload]);
  useEffect(()=>{
    const b=branches.find(b=>b.id===branchId&&b.status==="active")||branches.find(b=>b.status==="active");
    setJournalBranch(String(b?.id||""));
  },[branchId,branches]);
  const openPeriods=periods.filter(p=>p.status==="open");
  const activeAccounts=accounts.filter(a=>a.active&&a.posting_allowed);
  const totals=lines.reduce((obj,line)=>({debit:obj.debit+Number(line.debit||0),credit:obj.credit+Number(line.credit||0)}),{debit:0,credit:0});
  const balanced=totals.debit>0&&Math.abs(totals.debit-totals.credit)<.001;
  const updateLine=(index:number,field:keyof DraftLine,value:string)=>setLines(prev=>prev.map((row,i)=>i===index?{...row,[field]:value}:row));
  async function transact<T>(uri:string,body:object,action:string,method="POST"):Promise<T|undefined>{
    setBusy(true);setError("");setSuccess("");
    try{
      const result=await api<T>(uri,{method,body:JSON.stringify(body)});
      setSuccess(action);await reload();return result;
    }catch(e){setError(e instanceof Error?e.message:"The accounting transaction failed.");}
    finally{setBusy(false)}
  }
  async function createAccount(event:React.FormEvent){
    event.preventDefault();
    const result=await transact<Account>("/ledger-accounts/",{
      organisation:organisationId,code:newAccountCode,name:newAccountName,type:newAccountType,
    },"New ledger account created.");
    if(result){setNewAccountCode("");setNewAccountName("");}
  }
  async function createPeriod(event:React.FormEvent){
    event.preventDefault();
    const result=await transact<Period>("/ledger-periods/",{
      organisation:organisationId,month:newPeriodMonth+"-01",
    },"Accounting period opened.");
    if(result){setJournalPeriod(String(result.id));}
  }
  async function createJournal(event:React.FormEvent){
    event.preventDefault();
    if(!balanced){setError("Draft must have equal debit and credit totals.");return;}
    const result=await transact<Journal>("/ledger-journals/",{
      organisation:organisationId,branch:Number(journalBranch),period:Number(journalPeriod),
      entry_date:journalDate,reference,description,
      lines:lines.map(x=>({account:Number(x.account),debit:x.debit||"0",credit:x.credit||"0",memo:x.memo})),
    },"Balanced draft saved. A different head-office finance officer must post it.");
    if(result){setReference("");setDescription("");setLines(defaultLines());setSection("journals");}
  }
  async function confirmDecision(){
    if(!decision)return;
    const uri=decision.type==="lock"?`/ledger-periods/${decision.period.id}/lock/`:
      `/ledger-journals/${decision.journal.id}/${decision.type}/`;
    const body=decision.type==="lock"?{}:decision.type==="post"?{}:decision.type==="reverse"?
      {reason:decisionReason,entry_date:reversalDate}:{reason:decisionReason};
    const message=decision.type==="post"?"Journal posted to the general ledger.":
      decision.type==="reverse"?"Correcting reversal posted; original journal remains in history.":
      decision.type==="void"?"Unposted draft voided.":"Accounting period locked against new postings.";
    const done=await transact<Record<string,unknown>>(uri,body,message);
    if(done){setDecision(null);setDecisionReason("");}
  }
  const openDecision=(value:Decision)=>{
    setError("");setDecision(value);setDecisionReason("");setReversalDate(today());
  };
  const periodForJournal=periods.find(p=>String(p.id)===journalPeriod);
  const samePeriod=periodForJournal?.month.slice(0,7)===journalDate.slice(0,7);
  const canSubmitDraft=Boolean(canDraft&&periodForJournal?.status==="open"&&samePeriod&&balanced&&journalBranch&&reference&&description.trim().length>=8);
  const trialRows=trial?.accounts||[];
  const incomeBranches=income?.branches||[];

  return <div className="workflow-root ledger-root">
    <div className="studio-intro"><div className="studio-intro-icon"><Landmark size={25}/></div>
      <div><h2>Double-entry accounting with headquarters oversight.</h2>
        <p>One company chart of accounts, branch-specific journals, locked months and consolidated reporting. Transactions are recognized only when independently posted.</p>
      </div><span className="studio-company">GENERAL LEDGER</span>
    </div>
    <div className="ledger-kpis">
      <div className="finance-stat"><span>Posted journal debit movement</span><strong>{money(trial?.totals.movement_debit||0)}</strong><small>Inception to {asOf}</small></div>
      <div className="finance-stat"><span>Period revenue</span><strong>{money(income?.totals.revenue||0)}</strong><small>{from} to {asOf}</small></div>
      <div className="finance-stat"><span>Period expenditure</span><strong>{money(income?.totals.expenses||0)}</strong><small>Posted journal lines only</small></div>
      <div className="finance-stat"><span>Period result</span><strong>{money(income?.totals.net_result||0)}</strong><small>{branchId?"Selected operating branch":"HQ · consolidated"}</small></div>
    </div>
    <div className="studio-tabs ledger-tabs">
      {([
        ["reports","Financial reports",BookOpen],
        ["journals","Journal register",ScrollText],
        ["accounts","Chart of accounts",Wallet],
        ["periods","Accounting periods",LockKeyhole]
      ] as const).map(([key,label,Icon])=><button key={key} className={section===key?"selected":""} onClick={()=>setSection(key)}>
        <Icon size={16}/>{label}</button>)}
      <button className="workflow-refresh" onClick={()=>reload()} title="Refresh"><RefreshCw size={17}/>{loading?"Loading…":"Refresh"}</button>
    </div>
    {error&&<div className="form-error workflow-note"><CircleAlert size={17}/>{error}</div>}
    {success&&<div className="studio-success workflow-note"><CheckCircle2 size={17}/>{success}</div>}
    {section==="reports"&&<>
      <div className="ledger-report-control">
        <label>From <input type="date" value={from} max={asOf} onChange={e=>setFrom(e.target.value)}/></label>
        <label>Through <input type="date" value={asOf} min={from} onChange={e=>setAsOf(e.target.value)}/></label>
        <span className="ledger-basis"><ShieldCheck size={16}/> Reports exclude drafts, unposted expenses, invoices and payroll until formally journalized.</span>
      </div>
      <section className="panel ledger-report">
        <div className="workflow-panel-top"><h3><BookOpen size={19}/> Trial balance</h3><div className="ledger-report-actions">
          <span className={`workflow-status ${trial?.totals.balanced?"approved":"rejected"}`}>{trial?.totals.balanced?"Balanced":"Requires review"}</span>
          <button className="secondary" onClick={()=>downloadCsv(`trial-balance-${asOf}.csv`,
            ["Account code","Account","Type","Debit ₵","Credit ₵"],
            trialRows.map(a=>[a.code,a.name,a.type,a.debit,a.credit]))}>Export CSV</button></div></div>
        <div className="table-scroll"><table><thead><tr><th>Code</th><th>Account</th><th>Type</th><th className="ledger-money">Debit ₵</th><th className="ledger-money">Credit ₵</th></tr></thead>
          <tbody>{trialRows.map(row=><tr key={row.account}>
            <td>{row.code}</td><td><strong>{row.name}</strong></td><td>{row.type}</td><td className="ledger-money">{money(row.debit)}</td><td className="ledger-money">{money(row.credit)}</td>
          </tr>)}
          {trialRows.length>0&&<tr className="ledger-total"><td colSpan={3}>Total</td><td className="ledger-money">{money(trial?.totals.debit||0)}</td><td className="ledger-money">{money(trial?.totals.credit||0)}</td></tr>}</tbody></table></div>
        {!trialRows.length&&<div className="section-empty"><BookOpen size={27}/><strong>No posted ledger movements yet</strong><span>Drafts and operational expense approvals are not financial postings.</span></div>}
      </section>
      <section className="panel ledger-report">
        <div className="workflow-panel-top"><h3><Landmark size={19}/> Branch results · Income statement</h3>
          <button className="secondary" onClick={()=>downloadCsv(`branch-results-${from}-${asOf}.csv`,
            ["Branch","Revenue ₵","Expenses ₵","Net result ₵"],
            incomeBranches.map(b=>[b.name,b.revenue,b.expenses,b.net_result]))}>Export CSV</button></div>
        <div className="table-scroll"><table><thead><tr><th>Operating branch</th><th className="ledger-money">Revenue ₵</th><th className="ledger-money">Expenses ₵</th><th className="ledger-money">Net result ₵</th></tr></thead>
          <tbody>{incomeBranches.map(b=><tr key={b.branch}><td><strong>{b.name}</strong></td><td className="ledger-money">{money(b.revenue)}</td><td className="ledger-money">{money(b.expenses)}</td><td className="ledger-money">{money(b.net_result)}</td></tr>)}
          {incomeBranches.length>0&&<tr className="ledger-total"><td>Consolidated result</td><td className="ledger-money">{money(income?.totals.revenue||0)}</td><td className="ledger-money">{money(income?.totals.expenses||0)}</td><td className="ledger-money">{money(income?.totals.net_result||0)}</td></tr>}</tbody></table></div>
        {!incomeBranches.length&&<div className="section-empty"><Wallet size={27}/><strong>No posted income or expense entries in this range</strong><span>The income statement will populate from posted general-ledger journals.</span></div>}
      </section>
    </>}
    {section==="journals"&&<div className="workflow-columns ledger-columns">
      <section className="panel workflow-panel">
        <div className="workflow-panel-top"><h3><FilePlus2 size={19}/> Create balanced journal</h3><span>DRAFT ONLY</span></div>
        {canDraft?<form className="workflow-form ledger-form" onSubmit={createJournal}>
          <p>Enter the debits and credits for a genuine business transaction. Another authorized HQ finance officer must independently post this draft.</p>
          <div className="ledger-fields-two">
            <label>Branch<select required value={journalBranch} onChange={e=>setJournalBranch(e.target.value)}>
              <option value="">Choose branch</option>{branches.filter(b=>b.status==="active").map(b=><option key={b.id} value={b.id}>{b.name}</option>)}</select></label>
            <label>Posting period<select required value={journalPeriod} onChange={e=>setJournalPeriod(e.target.value)}>
              <option value="">Choose open period</option>{openPeriods.map(p=><option key={p.id} value={p.id}>{p.month.slice(0,7)}</option>)}</select></label>
            <label>Journal date<input required type="date" value={journalDate} max={today()} onChange={e=>setJournalDate(e.target.value)}/></label>
            <label>Unique reference<input required maxLength={65} value={reference} onChange={e=>setReference(e.target.value)} placeholder="JV-2026-0001"/></label>
          </div>
          <label>Reason / transaction description<textarea required minLength={8} maxLength={1200} rows={3}
            value={description} onChange={e=>setDescription(e.target.value)} placeholder="What business event is this journal recognizing?"/></label>
          <div className="ledger-lines-heading"><strong>Debit & credit lines</strong><button type="button" className="secondary" onClick={()=>setLines([...lines,{account:"",debit:"",credit:"",memo:""}])} disabled={lines.length>=50}><Plus size={15}/> Add line</button></div>
          <div className="ledger-lines">
          {lines.map((line,index)=><div className="ledger-line" key={index}>
            <div className="ledger-line-head"><strong>LINE {index+1}</strong>
              {lines.length>2&&<button type="button" aria-label={`Remove line ${index+1}`} onClick={()=>setLines(lines.filter((_,i)=>i!==index))}><X size={15}/></button>}</div>
            <label>Posting account<select required value={line.account} onChange={e=>updateLine(index,"account",e.target.value)}>
              <option value="">Choose an active account</option>{activeAccounts.map(a=><option key={a.id} value={a.id}>{a.code} · {a.name}</option>)}</select></label>
            <div className="ledger-fields-two">
              <label>Debit ₵<input type="number" min="0" step=".01" value={line.debit} onChange={e=>updateLine(index,"debit",e.target.value)} placeholder="0.00"/></label>
              <label>Credit ₵<input type="number" min="0" step=".01" value={line.credit} onChange={e=>updateLine(index,"credit",e.target.value)} placeholder="0.00"/></label>
            </div>
            <label>Line memo (optional)<input maxLength={240} value={line.memo} onChange={e=>updateLine(index,"memo",e.target.value)}/></label>
          </div>)}
          </div>
          <div className={`ledger-balance-preview ${balanced?"balanced":""}`}><span>Debits {money(totals.debit)} <strong>=</strong> Credits {money(totals.credit)}</span>
            <strong>{balanced?"Balanced":"Not balanced"}</strong></div>
          <button type="submit" className="primary" disabled={busy||!canSubmitDraft}>Save journal draft <ArrowRight size={16}/></button>
          <div className="workflow-footnote"><LockKeyhole size={16}/> Posted entries are immutable. Corrections use an audited reversing entry in an open period.</div>
        </form>:<div className="workflow-empty"><LockKeyhole size={20}/> Only an authorized branch or headquarters finance officer may prepare journal entries.</div>}
      </section>
      <section className="panel workflow-panel">
        <div className="workflow-panel-top"><h3><ScrollText size={19}/> Journal register</h3><span>{journals.length} ENTRIES</span></div>
        <div className="ledger-journal-list">
          {journals.map(j=><article key={j.id} className="workflow-transfer ledger-journal">
            <div className="workflow-transfer-head"><strong>{j.reference}</strong><span className={`workflow-status ${j.status==="posted"?"approved":j.status==="draft"?"pending":"rejected"}`}>{j.status}</span></div>
            <div className="workflow-transfer-id">{j.branch_name} · {j.entry_date} · Prepared by {j.created_by}</div>
            <p>{j.description}</p><div className="ledger-entry-amount">{money(j.total)} <span>balanced debits / credits</span></div>
            <div className="workflow-transfer-bottom"><small>{j.posted_at?`Posted by ${j.posted_by}`:"Awaiting independent posting"}</small>
              <button type="button" onClick={()=>setExpanded(expanded===j.id?null:j.id)}><ChevronDown size={15}/> {expanded===j.id?"Hide lines":"View lines"}</button></div>
            {expanded===j.id&&<div className="ledger-journal-lines">
              {j.lines.map(line=><div key={line.id}><span>{line.account_code} · {line.account_name}</span>
                <span>Dr {money(line.debit)}</span><span>Cr {money(line.credit)}</span></div>)}
            </div>}
            <div className="ledger-entry-actions">
              {j.status==="draft"&&canManage&&j.created_by!==username&&<button onClick={()=>openDecision({type:"post",journal:j})}><Check size={14}/> Post</button>}
              {j.status==="draft"&&(canManage||j.created_by===username)&&<button onClick={()=>openDecision({type:"void",journal:j})}><X size={14}/> Void</button>}
              {j.status==="posted"&&canManage&&j.posted_by!==username&&<button onClick={()=>openDecision({type:"reverse",journal:j})}><FileMinus2 size={14}/> Reverse</button>}
            </div>
          </article>)}
          {!loading&&!journals.length&&<div className="section-empty"><ScrollText size={27}/><strong>No journals in this branch scope</strong><span>Prepare balanced drafts to begin the controlled posting process.</span></div>}
        </div>
      </section>
    </div>}
    {section==="accounts"&&<div className="workflow-columns">
      <section className="panel workflow-panel">
        <div className="workflow-panel-top"><h3><FilePlus2 size={19}/> Company chart setup</h3><span>HEAD OFFICE</span></div>
        {canManage?<form className="workflow-form" onSubmit={createAccount}>
          <p>Create company-wide posting codes shared by all branches. Existing account codes cannot be silently changed after journals have been entered.</p>
          <label>Account code<input required minLength={2} maxLength={24} value={newAccountCode} onChange={e=>setNewAccountCode(e.target.value)} placeholder="e.g. 5150"/></label>
          <label>Account name<input required minLength={3} maxLength={160} value={newAccountName} onChange={e=>setNewAccountName(e.target.value)} placeholder="e.g. Patrol fuel"/></label>
          <label>Account type<select value={newAccountType} onChange={e=>setNewAccountType(e.target.value)}>
            {TYPES.map(([code,label])=><option key={code} value={code}>{label}</option>)}</select></label>
          <button className="primary" disabled={busy} type="submit"><Plus size={16}/> Create account</button>
          <div className="workflow-footnote"><ShieldCheck size={15}/> New companies may start with the security company chart template. It never replaces or renames a customized existing code.</div>
          <button type="button" className="secondary" disabled={busy} onClick={async()=>{
            if(await confirmAction({
              title:"Install accounting starter chart",
              description:"Add any missing security-company chart of accounts. Existing account codes, names, journal history and customized entries will remain unchanged.",
              confirmLabel:"Install missing accounts",tone:"caution",
            }))void transact("/ledger-accounts/starter/",{organisation:organisationId},
              "Starter chart applied; existing customized codes were preserved.");
          }}>Install starter chart</button>
        </form>:<div className="workflow-empty"><LockKeyhole size={20}/> HQ finance manages the account directory. Authorized branch accountants can select valid posting codes.</div>}
      </section>
      <section className="panel workflow-panel">
        <div className="workflow-panel-top"><h3><BookOpen size={19}/> Ledger accounts</h3><span>{accounts.length} ACCOUNTS</span></div>
        <div className="ledger-account-list">
        {accounts.map(a=><div key={a.id} className="ledger-account">
          <strong>{a.code}</strong><div><strong>{a.name}</strong><small>{a.type}{a.posting_allowed?" · Posting account":" · Grouping only"}</small></div>
          <span className={`workflow-status ${a.active?"approved":"rejected"}`}>{a.active?"Active":"Inactive"}</span>
        </div>)}
        {!loading&&!accounts.length&&<div className="section-empty"><BookOpen size={28}/><strong>No chart of accounts configured</strong><span>Head office can install a starter chart or add individual accounts.</span></div>}
        </div>
      </section>
    </div>}
    {section==="periods"&&<div className="workflow-columns">
      <section className="panel workflow-panel">
        <div className="workflow-panel-top"><h3><FileCheck2 size={19}/> Open accounting period</h3><span>MONTHLY</span></div>
        {canManage?<form className="workflow-form" onSubmit={createPeriod}>
          <p>Only HQ finance can authorize periods. A month cannot be closed while draft entries remain unposted or unvoided.</p>
          <label>Month<input required type="month" value={newPeriodMonth} onChange={e=>setNewPeriodMonth(e.target.value)}/></label>
          <button className="primary" disabled={busy} type="submit"><Plus size={16}/> Open month</button>
          <div className="workflow-footnote"><LockKeyhole size={16}/> Closing is permanent in this phase. Historical corrections are posted as reversals in a different open month.</div>
        </form>:<div className="workflow-empty"><LockKeyhole size={20}/> Only head-office finance can open or lock financial periods.</div>}
      </section>
      <section className="panel workflow-panel">
        <div className="workflow-panel-top"><h3><LockKeyhole size={19}/> Period register</h3><span>{periods.length} MONTHS</span></div>
        <div className="ledger-period-list">
          {periods.map(p=><article key={p.id} className="finance-budget-row ledger-period">
            <div><strong>{p.month.slice(0,7)}</strong><span className={`workflow-status ${p.status==="open"?"approved":"rejected"}`}>{p.status}</span></div>
            <p>{p.status==="open"?"Accepts approved postings":"Permanently closed to posting"}</p>
            {p.status==="open"&&canManage&&<button type="button" className="secondary" onClick={()=>openDecision({type:"lock",period:p})}><LockKeyhole size={15}/> Close period</button>}
          </article>)}
          {!loading&&!periods.length&&<div className="section-empty"><LockKeyhole size={26}/><strong>No authorized months</strong><span>Open a financial period before the first journal can be prepared.</span></div>}
        </div>
      </section>
    </div>}
    {decision&&<div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget&&!busy)setDecision(null)}}>
      <section className="modal workflow-decision-modal" role="dialog" aria-modal="true" aria-label="Confirm accounting action">
        <header className="modal-head"><div><small>CONTROLLED ACCOUNTING ACTION</small>
          <h2>{decision.type==="post"?"Post double-entry journal":decision.type==="reverse"?"Post reversing journal":decision.type==="void"?"Void draft journal":"Close accounting period"}</h2></div>
          <button className="icon-button" aria-label="Close" onClick={()=>setDecision(null)} disabled={busy}><X size={20}/></button></header>
        <div className="workflow-form">
          <p>{decision.type==="lock"?`Close ${decision.period.month.slice(0,7)}. This cannot be undone from the portal.`:
            `${decision.journal.reference} · ${decision.journal.branch_name} · ${money(decision.journal.total)}`}</p>
          {decision.type==="void"||decision.type==="reverse"?<label>Reason for correction
            <textarea minLength={8} maxLength={500} rows={3} value={decisionReason} onChange={e=>setDecisionReason(e.target.value)}
              placeholder="Explain the documented accounting correction" required/></label>:null}
          {decision.type==="reverse"&&<label>Reversal journal date
            <input type="date" max={today()} min={decision.journal.entry_date} value={reversalDate} onChange={e=>setReversalDate(e.target.value)}/></label>}
          <div className="workflow-footnote"><CircleAlert size={16}/> Posted entries cannot be deleted or modified. Only an authorized different officer can post or reverse journal entries.</div>
          <div className="workflow-decision-actions"><button className="secondary" disabled={busy} onClick={()=>setDecision(null)}>Cancel</button>
            <button className="primary" disabled={busy||((decision.type==="void"||decision.type==="reverse")&&decisionReason.trim().length<8)}
              onClick={confirmDecision}><Check size={17}/> Confirm action</button></div>
          {error&&<div className="form-error"><CircleAlert size={16}/>{error}</div>}
        </div>
      </section>
    </div>}
  </div>;
}
