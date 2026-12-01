"use client";
import {formatMoney} from "../lib/ghanaFormat";
import { Building2, ChevronRight, FileCheck2, HardHat, MapPin, ShieldCheck, Users, Wallet, X } from "lucide-react";
export type Inspection = { kind: "region"|"client"; data: Record<string, unknown> };
type Supervisor = { id:number; employee_number:string; name:string; phone:string; active_team_size:number;
  team:{id:number;employee_number:string;name:string;site:string|null;client:string|null}[] };
type RegionData = {region:string;supervisor_count:number;supervisors:Supervisor[]};
type ClientData = {client:{id:number;name:string;status:string}; currency:string; active_contracts:number;
  monthly_contracted_value:string;issued_invoices_total:string|null;payments_recorded:string|null;outstanding:string|null;reconciliation_required?:number;
  sites:{id:number;name:string;region:string;required_headcount:number;active_deployments:number}[]};
const currency=formatMoney;
export default function InspectionDialog({inspection,onClose}:{inspection:Inspection|null;onClose:()=>void}) {
  if(!inspection)return null;
  const region=inspection.kind==="region"?inspection.data as unknown as RegionData:null;
  const account=inspection.kind==="client"?inspection.data as unknown as ClientData:null;
  return <div className="modal-backdrop" role="presentation" onMouseDown={e=>{if(e.target===e.currentTarget)onClose()}}>
    <section className="modal inspection-modal" role="dialog" aria-modal="true" aria-label="Management drilldown">
      <header className="modal-head"><div><small>{region?"REGIONAL WORKFORCE":"COMMERCIAL ACCOUNT"}</small>
        <h2>{region?region.region:account?.client.name}</h2></div>
        <button className="icon-button" onClick={onClose} aria-label="Close details"><X size={21}/></button></header>
      {region?<div className="inspection-content">
        <div className="detail-kpis"><div><HardHat size={22}/><strong>{region.supervisor_count}</strong><span>Active supervisors</span></div>
          <div><Users size={22}/><strong>{region.supervisors.reduce((sum,s)=>sum+s.active_team_size,0)}</strong><span>Supervised assignments*</span></div></div>
        <div className="inspection-helper">Supervisory relationships come from registered reporting lines and active site deployments. A staff member may appear with more than one supervisor.</div>
        {region.supervisors.length?region.supervisors.map(s=><article className="supervisor-card" key={s.id}>
          <div className="supervisor-head"><div className="supervisor-avatar">{s.name.split(" ").slice(0,2).map(n=>n[0]).join("")}</div>
            <div><strong>{s.name}</strong><span>{s.employee_number} · {s.phone||"No phone on record"}</span></div>
            <div className="team-count">{s.active_team_size} staff</div></div>
          {s.team.length?<div className="inspection-table"><table><thead><tr><th>STAFF</th><th>DEPLOYMENT SITE</th><th>CLIENT</th></tr></thead>
            <tbody>{s.team.map(officer=><tr key={officer.id}><td><strong>{officer.name}</strong><small>{officer.employee_number}</small></td>
              <td>{officer.site||"Reporting line only"}</td><td>{officer.client||"—"}</td></tr>)}</tbody></table></div>
            :<p className="inspection-empty">No directly assigned staff or deployments recorded yet.</p>}
        </article>):<div className="section-empty"><ShieldCheck size={28}/><strong>No supervisors recorded</strong><span>Add supervisory employees, reporting relationships and field deployments to populate this report.</span></div>}
      </div>:null}
      {account?<div className="inspection-content"><div className="detail-kpis client-kpis">
        <div><FileCheck2 size={20}/><strong>{account.active_contracts}</strong><span>Active contracts</span></div>
        <div><Wallet size={20}/><strong>{currency(account.monthly_contracted_value,account.currency)}</strong><span>Monthly contracted value</span></div>
        <div><Wallet size={20}/><strong>{currency(account.outstanding,account.currency)}</strong><span>Outstanding invoices</span></div></div>
        {account.reconciliation_required? <p role="status" className="inspection-helper">Finance reconciliation required. Totals are withheld because recorded invoice or receipt history is inconsistent or contains another currency.</p>:null}
        <section className="client-finance"><div><span>Issued invoices</span><strong>{currency(account.issued_invoices_total,account.currency)}</strong></div>
          <div><span>Recorded payments</span><strong>{currency(account.payments_recorded,account.currency)}</strong></div></section>
        <div className="inspection-section-title"><Building2 size={18}/> Managed sites <span>{account.sites.length}</span></div>
        {account.sites.length?<div className="inspection-table"><table><thead><tr><th>SITE</th><th>REGION</th><th>REQUIRED STAFF</th><th>ACTIVE DEPLOYMENTS</th></tr></thead>
          <tbody>{account.sites.map(site=><tr key={site.id}><td><strong>{site.name}</strong></td><td>{site.region}</td><td>{site.required_headcount}</td><td>{site.active_deployments}</td></tr>)}</tbody></table></div>
          :<div className="inspection-empty">No client sites registered yet.</div>}
        <div className="inspection-helper">Values reflect only entered and issued financial records; not a verified general ledger, bank reconciliation or profit calculation.</div>
      </div>:null}
      <footer className="modal-actions inspection-footer"><button className="secondary" onClick={onClose}>Close details</button></footer>
    </section>
  </div>;
}
