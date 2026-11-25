"use client";

import {useCallback,useEffect,useState} from "react";
import {AlertTriangle,CheckCircle2,CloudOff,Database,HardDrive,RefreshCw,ShieldCheck,ShieldX} from "lucide-react";

type State="healthy"|"attention"|"warning"|"critical"|"failed"|"stale"|"offline"|"unknown"|"not_configured"|"remote_copy_checked"|"not_verified";
type Snapshot={state:State;hours_since_snapshot:number|null;verified_restore:boolean;schedule_active:boolean};
type Scanner={state:State;signature_hours_old:number|null;self_test_hours_ago:number|null;self_test_passed:boolean;schedule_active:boolean};
type Offsite={state:State;independent_recovery_certified:boolean};
type Storage={state:State;used_percent:number|null;free_gb:number|null};
type OperationalAlert={code:string;severity:"critical"|"warning";title:string;action:string};
type Summary={
  generated_at:string;overall:"healthy"|"attention"|"critical";
  local_backup:Snapshot;malware_scanner:Scanner;offsite_backup:Offsite;
  storage:Storage;real_client_evidence_uploads:"approval_required";alerts:OperationalAlert[];
};
const niceState=(value:State)=>value.replaceAll("_"," ").replace(/^./,x=>x.toUpperCase());
const age=(value:number|null)=>value===null?"Not verified":value<1?"Less than 1 hour ago":`${value.toLocaleString("en-GH",{maximumFractionDigits:1})} hours ago`;
const integer=(value:number|null,unit:string)=>value===null?"Unavailable":`${value.toLocaleString("en-GH",{maximumFractionDigits:1})}${unit}`;

export default function ResilienceStudio(){
  const [summary,setSummary]=useState<Summary|null>(null);
  const [loading,setLoading]=useState(true);
  const [refreshing,setRefreshing]=useState(false);
  const [error,setError]=useState("");

  const load=useCallback(async(quiet=false)=>{
    if(!quiet)setLoading(true);else setRefreshing(true);
    try{
      const response=await fetch("/api/v1/system/resilience/",{
        method:"GET",credentials:"same-origin",cache:"no-store",
        headers:{"Accept":"application/json"},
      });
      if(!response.ok)throw new Error(response.status===403
        ?"Only the platform administrator can view system resilience."
        :response.status===503?"The infrastructure monitor has not provided a fresh verified status."
        :`Resilience status is unavailable (HTTP ${response.status}).`);
      const next=await response.json() as Summary;
      setSummary(next);setError("");
    }catch(e){
      setSummary(null);
      setError(e instanceof Error?e.message:"Unable to verify the latest recovery status.");
    }finally{
      setLoading(false);setRefreshing(false);
    }
  },[]);

  useEffect(()=>{
    void load();
    const interval=window.setInterval(()=>void load(true),60000);
    return()=>window.clearInterval(interval);
  },[load]);

  const state=summary?.overall;
  const sampled=summary?new Date(summary.generated_at).toLocaleString("en-GH",{
    dateStyle:"medium",timeStyle:"short",timeZone:"Africa/Accra",
  }):null;

  return <section className="resilience-workspace" aria-label="Platform resilience monitoring">
    <header className="resilience-hero">
      <span className="resilience-hero-mark"><ShieldCheck size={25}/></span>
      <div>
        <span className="resilience-eyebrow">PLATFORM SECURITY · INTERNAL ONLY</span>
        <h2>Recovery and evidence safeguards</h2>
        <p>Verified operational checks from the protected VPS monitor. This is not a guarantee of offsite disaster recovery or malware-free evidence.</p>
      </div>
      <button type="button" onClick={()=>void load(true)} disabled={loading||refreshing}
        className="resilience-refresh"><RefreshCw size={16} className={refreshing?"spin":""}/>
        {refreshing?"Refreshing…":"Check status"}</button>
    </header>

    {loading&&!summary?<div className="panel loading-panel">Verifying protected backup and scanner checks…</div>:null}
    {error?<div role="alert" className="resilience-error"><ShieldX size={19}/><span>{error} Do not assume backups or malware scanning are healthy.</span></div>:null}

    {summary&&<>
      <div className={`resilience-verdict resilience-verdict-${state}`} role="status">
        {state==="healthy"?<CheckCircle2 size={21}/>:<AlertTriangle size={21}/>}
        <div><strong>{state==="attention"?"Operational safeguards need attention":state==="critical"?"Recovery safeguards require urgent attention":"Checks verified"}</strong>
          <span>Latest monitor sample: {sampled} (Ghana time)</span></div>
        <span className="resilience-state">{state==="attention"?"Needs attention":niceState(state||"unknown")}</span>
      </div>
      {summary.alerts.length>0&&<section className="resilience-alerts" aria-label="Required operator actions">
        <div className="resilience-alerts-header"><AlertTriangle size={19}/>
          <div><h3>Action required</h3><p>These outstanding checks need platform operator attention. They do not automatically change customer evidence controls.</p></div>
          <strong>{summary.alerts.length} open</strong>
        </div>
        {summary.alerts.map(alert=><article key={alert.code} className={`resilience-alert-row resilience-alert-${alert.severity}`}>
          <span className="resilience-alert-mark"><AlertTriangle size={16}/></span>
          <div><strong>{alert.title}</strong><p>{alert.action}</p></div>
          <span>{alert.severity}</span>
        </article>)}
      </section>}
      <div className="resilience-grid">
        <article className="resilience-card">
          <div className="resilience-card-heading"><Database size={22}/><span>Encrypted local backup</span>
            <span className={`resilience-chip ${summary.local_backup.state==="healthy"?"good":"risk"}`}>{niceState(summary.local_backup.state)}</span></div>
          <strong>{age(summary.local_backup.hours_since_snapshot)}</strong>
          <p>{summary.local_backup.verified_restore?"A protected backup receipt exists and the latest backup service reported success.":"No verified backup receipt is available."}</p>
          <small>Daily backup timer: {summary.local_backup.schedule_active?"Active":"Not confirmed"}</small>
        </article>
        <article className="resilience-card">
          <div className="resilience-card-heading"><ShieldCheck size={22}/><span>Malware scanner</span>
            <span className={`resilience-chip ${summary.malware_scanner.state==="healthy"?"good":"risk"}`}>{niceState(summary.malware_scanner.state)}</span></div>
          <strong>Signatures: {age(summary.malware_scanner.signature_hours_old)}</strong>
          <p>{summary.malware_scanner.self_test_passed?"Latest benign-file and EICAR scanner health check succeeded.":"Scanner readiness could not be verified; evidence must remain quarantined."}</p>
          <small>Self-test: {age(summary.malware_scanner.self_test_hours_ago)} · Timers: {summary.malware_scanner.schedule_active?"Active":"Not confirmed"}</small>
        </article>
        <article className="resilience-card">
          <div className="resilience-card-heading"><CloudOff size={22}/><span>Independent off-VPS recovery</span>
            <span className="resilience-chip risk">{niceState(summary.offsite_backup.state)}</span></div>
          <strong>{summary.offsite_backup.independent_recovery_certified?"Certified":"Not certified"}</strong>
          <p>A separate approved storage destination, independently protected recovery credentials and an off-VPS restore drill are required.</p>
          <small>Real-client evidence intake remains subject to a separate approval gate.</small>
        </article>
        <article className="resilience-card">
          <div className="resilience-card-heading"><HardDrive size={22}/><span>VPS storage</span>
            <span className={`resilience-chip ${summary.storage.state==="healthy"?"good":"risk"}`}>{niceState(summary.storage.state)}</span></div>
          <strong>{integer(summary.storage.used_percent,"%")} used</strong>
          <p>Available capacity: {integer(summary.storage.free_gb," GB")}. Monitor disk growth before enabling large evidence retention.</p>
          <small>Capacity alert threshold: 85% · Critical: 95%</small>
        </article>
      </div>
      <p className="resilience-footnote">
        <ShieldCheck size={16}/> This is a platform-administrator view. No passwords, original evidence, backup IDs or private storage paths are exposed. An offsite copy on the same VPS does not constitute disaster recovery.
      </p>
    </>}
  </section>;
}
