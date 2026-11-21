"use client";
import {useCallback,useEffect,useMemo,useState} from "react";
import {AlertTriangle,BadgeCheck,Banknote,ChevronLeft,ChevronRight,Download,Filter,RefreshCw,ShieldCheck} from "lucide-react";

type Status="all"|"posted"|"pending"|"unclassified"|"aged_unclassified"|"integrity_alert"|"claim_conflict";
type Account={bank_account:number;bank_account_code:string;bank_account_name:string;total_rows:number;posted:number;pending:number;unclassified:number;integrity_alert:number;claim_conflict:number};
type Summary={total_rows:number;statement_imports:number;verified_imports:number;failed_imports:number;debit_amount:string;credit_amount:string;posted:number;pending:number;unclassified:number;aged_unclassified:number;integrity_alert:number;claim_conflict:number;posted_debit:string;posted_credit:string;unclassified_debit:string;unclassified_credit:string};
type CoverageRow={id:number;statement:number;source_label:string;source_sha256:string;branch:number;branch_name:string;bank_account:number;bank_account_code:string;bank_account_name:string;reference:string;posted_on:string;direction:"debit"|"credit";amount:string;description:string;days_since_bank_posting:number;rejected_review_attempts:number;source_integrity:"verified"|"failed";status:Exclude<Status,"all"|"aged_unclassified">;workflow:string|null;review_id:number|null;journal:number|null;posting_date:string|null;aged_unclassified:boolean};
type Report={organisation:number;branch:number|null;date_from:string;date_to:string;snapshot_at:string;source_basis:string;coverage_basis:string;warning:string;summary:Summary;accounts:Account[];status:Status;matched_rows:number;page:number;page_size:number;has_next:boolean;rows:CoverageRow[]};
type LedgerAccount={id:number;code:string;name:string;type:string;active:boolean;posting_allowed:boolean};
type Props={organisationId:number;branchId:number|null;bankAccounts:LedgerAccount[]};
const cash=(v:string|number)=>"₵"+Number(v||0).toLocaleString("en-GH",{minimumFractionDigits:2,maximumFractionDigits:2});
const isoDay=(d:Date)=>d.toISOString().slice(0,10);
const defaultFrom=()=>{const d=new Date();d.setUTCDate(d.getUTCDate()-89);return isoDay(d)};
const nice:Record<Status,string>={all:"All imported",posted:"GL posted",pending:"Awaiting review",unclassified:"Unclassified",aged_unclassified:"Unclassified · 7+ days",integrity_alert:"Integrity alert",claim_conflict:"Competing claims"};
const sourceNice:Record<string,string>={supplier_payment:"Supplier payment",supplier_return:"Bank return",bank_charge:"Bank fee",bank_fee_refund:"Fee refund"};
const statuses:Status[]=["all","unclassified","aged_unclassified","pending","posted","integrity_alert","claim_conflict"];
function queryParams(org:number,branch:number|null,start:string,end:string,status:Status,account:string,page:number){
  const q=new URLSearchParams({organisation:String(org),from:start,to:end,status,page:String(page),page_size:"75"});
  if(branch)q.set("branch",String(branch));
  if(account)q.set("bank_account",account);
  return q;
}
export default function BankExceptionDashboard({organisationId,branchId,bankAccounts}:Props){
  const [from,setFrom]=useState(defaultFrom);
  const [to,setTo]=useState(()=>isoDay(new Date()));
  const [status,setStatus]=useState<Status>("all");
  const [account,setAccount]=useState("");
  const [applied,setApplied]=useState<{from:string;to:string;status:Status;account:string}>({
    from:defaultFrom(),to:isoDay(new Date()),status:"all",account:""
  });
  const [page,setPage]=useState(1);
  const [report,setReport]=useState<Report|null>(null);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const query=useMemo(()=>queryParams(organisationId,branchId,applied.from,applied.to,applied.status,applied.account,page).toString(),[organisationId,branchId,applied,page]);
  const load=useCallback(async()=>{
    setBusy(true);setError("");
    try{
      const response=await fetch("/api/v1/bank-reconciliation-exceptions/?"+query,{credentials:"same-origin",cache:"no-store"});
      const json:unknown=await response.json().catch(()=>null);
      if(!response.ok){
        if(json&&typeof json==="object")throw new Error(Object.entries(json as Record<string,unknown>).map(([key,v])=>key+": "+(Array.isArray(v)?v.join("; "):String(v))).join(" · "));
        throw new Error("Could not read the imported bank transaction coverage.");
      }
      setReport(json as Report);
    }catch(e){setError(e instanceof Error?e.message:"Unable to verify statement coverage.")}
    finally{setBusy(false)}
  },[query]);
  useEffect(()=>{void load()},[load]);
  useEffect(()=>{setPage(1);setAccount("");setStatus("all");setApplied({from:defaultFrom(),to:isoDay(new Date()),status:"all",account:""})},[organisationId,branchId]);
  const csv=useMemo(()=>{
    const q=queryParams(organisationId,branchId,applied.from,applied.to,applied.status,applied.account,1);
    q.delete("page");q.delete("page_size");q.set("export","csv");
    return "/api/v1/bank-reconciliation-exceptions/?"+q.toString();
  },[organisationId,branchId,applied]);
  function apply(event:React.FormEvent){
    event.preventDefault();setPage(1);setApplied({from,to,status,account});
  }
  const summary=report?.summary;
  return <section className="panel workflow-panel bank-exception-dashboard" aria-label="Bank imported transaction coverage and exceptions">
    <div className="workflow-panel-top">
      <h3><ShieldCheck size={18}/> Bank evidence coverage & exception queue</h3>
      <span>READ-ONLY · FINANCE</span>
    </div>
    <p className="bank-return-intro">
      Audit the imported bank transactions that are <strong>posted, awaiting independent review, or not yet classified</strong>.
      Source files are checked against AES-256-GCM evidence and their posted journal links.
      <strong> This is not bank API authentication, an external bank-balance reconciliation or proof that all statements were uploaded.</strong>
    </p>
    <div className="proc-credit-summary">
      <div className="proc-credit-metric"><span>Uploaded transactions</span><strong>{summary?.total_rows??"—"}</strong></div>
      <div className="proc-credit-metric"><span>Posted to supported GL flows</span><strong>{summary?.posted??"—"}</strong></div>
      <div className="proc-credit-metric"><span>Awaiting HQ review</span><strong>{summary?.pending??"—"}</strong></div>
      <div className="proc-credit-metric"><span>Unclassified</span><strong>{summary?.unclassified??"—"}</strong></div>
      <div className="proc-credit-metric"><span>Unclassified · bank date 7+ days</span><strong>{summary?.aged_unclassified??"—"}</strong></div>
      <div className="proc-credit-metric"><span>Integrity / claim alerts</span><strong>{summary?(summary.integrity_alert+summary.claim_conflict):"—"}</strong></div>
    </div>
    {summary&&<div className="bank-exception-totals">
      <span>Imported outflows <strong>{cash(summary.debit_amount)}</strong></span>
      <span>Imported inflows <strong>{cash(summary.credit_amount)}</strong></span>
      <span>Source files passing integrity checks <strong>{summary.verified_imports}/{summary.statement_imports}</strong></span>
      {summary.failed_imports>0&&<span className="bank-exception-critical"><AlertTriangle size={14}/> {summary.failed_imports} source file(s) failed integrity checks</span>}
    </div>}
    <form className="bank-exception-filters" onSubmit={apply}>
      <label>From<input aria-label="Bank coverage date from" type="date" value={from} max={to} onChange={e=>setFrom(e.target.value)} required/></label>
      <label>To<input aria-label="Bank coverage date to" type="date" value={to} min={from} max={isoDay(new Date())} onChange={e=>setTo(e.target.value)} required/></label>
      <label>Status<select aria-label="Bank coverage status" value={status} onChange={e=>setStatus(e.target.value as Status)}>
        {statuses.map(s=><option key={s} value={s}>{nice[s]}</option>)}
      </select></label>
      <label>Bank ledger account<select aria-label="Bank coverage ledger account" value={account} onChange={e=>setAccount(e.target.value)}>
        <option value="">All permitted bank accounts</option>
        {bankAccounts.filter(a=>a.type==="asset"&&a.active&&(a.name.toLowerCase().includes("bank")||a.code.startsWith("1010"))).map(a=><option key={a.id} value={a.id}>{a.code} · {a.name}</option>)}
      </select></label>
      <button className="primary" type="submit" disabled={busy}><Filter size={15}/> Apply</button>
      <button className="secondary" type="button" disabled={busy} onClick={()=>void load()}><RefreshCw size={15}/> Refresh</button>
      <a className="secondary bank-exception-export" href={csv} download="icommand360-bank-coverage.csv"><Download size={15}/> Export CSV</a>
    </form>
    {error&&<div className="form-error workflow-note"><AlertTriangle size={16}/>{error}</div>}
    <div className="workflow-footnote"><ShieldCheck size={15}/>
      {report?.warning||"Unclassified records may represent valid transactions outside supplier workflows."}
    </div>
    {report&&<details className="bank-exception-account-breakdown">
      <summary><Banknote size={15}/> Bank account coverage by ledger · {report.accounts.length} account(s)</summary>
      <div className="bank-exception-accounts">
        {report.accounts.map(a=><div key={a.bank_account}>
          <strong>{a.bank_account_code} · {a.bank_account_name}</strong>
          <span>{a.total_rows} imports · {a.posted} posted · {a.pending} pending · {a.unclassified} unclassified · {a.integrity_alert+a.claim_conflict} alerts</span>
        </div>)}
      </div>
    </details>}
    <div className="bank-exception-results-heading">
      <strong>Source-linked bank transaction coverage</strong>
      <span>{report?.matched_rows??0} filtered row(s) · Status reflects current review and journal records</span>
    </div>
    <div className="bank-exception-table-wrap" role="region" aria-label="Imported bank transaction coverage table" tabIndex={0}>
      <table className="bank-exception-table">
        <thead><tr><th>Bank date & reference</th><th>Amount</th><th>Ledger account</th><th>Classification</th><th>Workflow & journal</th><th>Evidence</th></tr></thead>
        <tbody>
          {report?.rows.map(r=><tr key={r.id}>
            <td><strong>{r.reference}</strong><small>{r.posted_on} · {r.branch_name}</small><small className="bank-exception-description">{r.description}</small></td>
            <td><strong>{cash(r.amount)}</strong><small>{r.direction==="debit"?"Outflow":"Inflow"}</small></td>
            <td><strong>{r.bank_account_code}</strong><small>{r.bank_account_name}</small></td>
            <td><span className={`bank-exception-status bank-exception-status--${r.status}`}>{nice[r.status]}</span>
              {r.aged_unclassified&&<small><AlertTriangle size={12}/> {r.days_since_bank_posting} days since bank date</small>}
              {r.rejected_review_attempts>0&&<small>{r.rejected_review_attempts} rejected review(s)</small>}</td>
            <td><strong>{r.workflow?sourceNice[r.workflow]||r.workflow:"No supplier-workflow claim"}</strong>
              <small>{r.journal?"GL journal #"+r.journal:r.status==="pending"?"Awaiting independent HQ review":"No posted journal linked"}</small></td>
            <td><span className={r.source_integrity==="verified"?"bank-exception-evidence-ok":"bank-exception-critical"}>
              {r.source_integrity==="verified"?<BadgeCheck size={14}/>:<AlertTriangle size={14}/>}
              {r.source_integrity==="verified"?"Source intact":"Source failed"}</span>
              <small title={r.source_sha256}>SHA-256 {r.source_sha256.slice(0,12)}…</small></td>
          </tr>)}
          {report&&!report.rows.length&&<tr><td colSpan={6} className="bank-exception-empty">No imported bank transactions match the selected filters.</td></tr>}
        </tbody>
      </table>
    </div>
    {report&&<div className="bank-exception-pagination">
      <span>Page {report.page} · Showing {report.rows.length} of {report.matched_rows}</span>
      <div><button type="button" className="secondary" disabled={busy||page===1} onClick={()=>setPage(n=>Math.max(1,n-1))}><ChevronLeft size={15}/> Previous</button>
      <button type="button" className="secondary" disabled={busy||!report.has_next} onClick={()=>setPage(n=>n+1)}>Next <ChevronRight size={15}/></button></div>
    </div>}
  </section>;
}
