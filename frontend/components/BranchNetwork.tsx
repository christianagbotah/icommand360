"use client";
import {formatMoney} from "../lib/ghanaFormat";
import { ArrowRight, Building2, HardHat, Layers3, MapPin, ShieldCheck, Users, Wallet } from "lucide-react";

export type BranchSummary = {
  id:number; name:string; code:string; is_head_office:boolean;
  metrics:{active_staff:number;guards:number;supervisors:number;sites:number;clients:number;
    open_incidents:number;outstanding_receivables:string|null;receivables_reconciliation_required?:number;active_deployments:number}
};
const ced=formatMoney;

export default function BranchNetwork({branches,selected,onSelect}:{
  branches:BranchSummary[];selected:number|null;onSelect:(id:number|null)=>void
}) {
  return <section className="panel branch-network"><div className="panel-head">
    <div><div className="panel-kicker">HEAD OFFICE VISIBILITY</div><h2>Operating branches</h2></div>
    <div className="network-title"><Layers3 size={16}/> {branches.length} operating unit{branches.length===1?"":"s"}</div>
  </div>
  {branches.length ? <div className="branch-network-grid">
    {branches.map(b=><article className={`branch-network-item ${selected===b.id?"selected":""}`} key={b.id}>
      <div className="branch-network-heading">
        <span className="branch-network-icon">{b.is_head_office?<ShieldCheck size={21}/>:<Building2 size={21}/>}</span>
        <div><strong>{b.name}</strong><small>{b.code} · {b.is_head_office?"Head office":"Branch office"}</small></div>
      </div>
      <div className="branch-network-stats">
        <span><Users size={15}/> {b.metrics.active_staff} staff</span>
        <span><HardHat size={15}/> {b.metrics.guards} officers</span>
        <span><MapPin size={15}/> {b.metrics.sites} sites</span>
        <span><Wallet size={15}/> {b.metrics.receivables_reconciliation_required?"Reconciliation required":ced(b.metrics.outstanding_receivables)+" due"}</span>
      </div>
      <button onClick={()=>onSelect(b.id)}>View {b.is_head_office?"head office":"branch"} operations <ArrowRight size={15}/></button>
    </article>)}
  </div>:<div className="section-empty"><Building2 size={26}/><strong>No branches registered</strong><span>Create a branch to start tracking operations independently.</span></div>}
  </section>;
}
