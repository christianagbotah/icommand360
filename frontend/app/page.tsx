"use client";
import {themeTokens} from "../lib/brandTheme";
import {formatMoney,ghanaInput,ghanaInputToUtc} from "../lib/ghanaFormat";
import {csvRows} from "../lib/csvSafety";
import {useConfirmAction} from "../components/ConfirmationProvider";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import InspectionDialog, { type Inspection } from "../components/InspectionDialog";
import AppearanceStudio from "../components/AppearanceStudio";
import TenantPlans from "../components/TenantPlans";
import ClientServicePortal from "../components/ClientServicePortal";
import LocationPolicyStudio from "../components/LocationPolicyStudio";
import BranchNetwork, { type BranchSummary } from "../components/BranchNetwork";
import BranchWorkflows from "../components/BranchWorkflows";
import BranchFinance from "../components/BranchFinance";
import ReceivableReminders from "../components/ReceivableReminders";
import ContractInvoiceDrafts from "../components/ContractInvoiceDrafts";
import ReceivablePosting from "../components/ReceivablePosting";
import CustomerCreditProposals from "../components/CustomerCreditProposals";
import PayrollAdjustmentProposals from "../components/PayrollAdjustmentProposals";
import PayrollReleaseReviews from "../components/PayrollReleaseReviews";
import WorkforceReviews from "../components/WorkforceReviews";
import RecruitmentStudio from "../components/RecruitmentStudio";
import PersonnelCaseReview from "../components/PersonnelCaseReview";
import BranchAccessStudio from "../components/BranchAccessStudio";
import LedgerStudio from "../components/LedgerStudio";
import ProcurementStudio from "../components/ProcurementStudio";
import PatrolStudio from "../components/PatrolStudio";
import AttendanceCorrections from "../components/AttendanceCorrections";
import AttendanceCoverage from "../components/AttendanceCoverage";
import AttendanceReport from "../components/AttendanceReport";
import ShiftHandovers from "../components/ShiftHandovers";
import ControlRoomStudio from "../components/ControlRoomStudio";
import ResilienceStudio from "../components/ResilienceStudio";
import { ControlRoomInbox, ResponderAssignments } from "../components/ControlRoomAlerts";
import type { Branding } from "../components/WebsiteCanvas";
import type { CSSProperties } from "react";
import {
  Activity, AlertCircle, ArrowDownToLine, ArrowRight, Bell, Building2, CalendarClock,
  Check, ChevronDown, ChevronLeft, ChevronRight, CircleAlert, ClipboardList, Command,
  CreditCard, FileCheck2, FileClock, FileText, Fingerprint, Globe2, HardHat, LayoutDashboard, BookOpen, ShoppingCart,
  LockKeyhole, LogOut, MapPin, Menu, MoreHorizontal, Palette, Plus, RefreshCw, Search, Shield,
  ShieldCheck, ShieldHalf, Siren, Radio, Users, Wallet, X, type LucideIcon
} from "lucide-react";

type Item = Record<string, unknown>;
type Person = { username: string; is_superuser: boolean; grants: { organisation_id: number; organisation__name: string; role: string; branch_id: number|null; region_id: number|null; client_id: number|null; site_id: number|null }[]; employee?: Item | null };
type Organisation = { id: number; name: string; slug: string };
type Branch = { id:number; organisation:number; name:string; code:string; region:number|null; region_name:string; manager:number|null; manager_name:string; is_head_office:boolean; status:string; address:string; phone:string; email:string };
type Overview = {
  organisation_id: number; branch_id: number|null; scope: "head_office_consolidated"|"branch"; as_of: string;
  branches: BranchSummary[];
  metrics: { clients: number; sites: number; active_staff: number; guards: number; supervisors: number; control_room: number;
    active_deployments: number; active_contracts: number; open_incidents: number; shifts_today: number; outstanding_receivables: string|null; receivables_reconciliation_required?:number; currency: string };
  regions: { id: number; name: string; active_employees: number; active_sites: number }[];
  renewals: { id: number; client: string; title: string; contract_number: string; ends_on: string }[];
  incidents: { id: number; title: string; reference: string; status: string; severity: string; site__name: string; occurred_at: string }[];
};
type Nav = { id: string; label: string; icon: LucideIcon; group: string; path?: string; readOnly?: boolean };
type Field = { name: string; label: string; kind?: "select" | "date" | "datetime-local" | "number" | "textarea" | "email"; required?: boolean;
  choices?: { value: string | number; label: string }[]; ref?: string };
const apiBase = "/api/v1";
const nav: Nav[] = [
  { id: "overview", label: "Command overview", icon: LayoutDashboard, group: "COMMAND" },
  { id: "branches", label: "Branches & head office", icon: Building2, group: "COMMAND" },
  { id: "workflows", label: "Transfers & invitations", icon: Users, group: "COMMAND" },
  { id: "regions", label: "Operating regions", icon: MapPin, group: "COMMAND" },
  { id: "employees", label: "Workforce", icon: Users, group: "PEOPLE" },
  { id: "deployments", label: "Deployments", icon: HardHat, group: "PEOPLE" },
  { id: "shifts", label: "Shift planning", icon: CalendarClock, group: "PEOPLE" },
  { id: "patrol", label: "Patrols & checkpoints", icon: ClipboardList, group: "OPERATIONS" },
  { id: "control-room", label: "Control room command", icon: Radio, group: "COMMAND" },
  { id: "clients", label: "Clients", icon: Building2, group: "OPERATIONS" },
  { id: "sites", label: "Security sites", icon: MapPin, group: "OPERATIONS" },
  { id: "contracts", label: "Contracts", icon: FileCheck2, group: "OPERATIONS" },
  { id: "incidents", label: "Incidents", icon: Siren, group: "OPERATIONS" },
  { id: "procurement", label: "Purchasing & payables", icon: ShoppingCart, group: "FINANCE" },
  { id: "finances", label: "Budgets & expenses", icon: Wallet, group: "FINANCE" },
  { id: "ledger", label: "General ledger & reports", icon: BookOpen, group: "FINANCE" },
  { id: "invoices", label: "Billing & receivables", icon: CreditCard, group: "FINANCE", readOnly: true },
  { id: "payroll-runs", label: "Payroll", icon: Wallet, group: "FINANCE", readOnly: true },
  { id: "attendance-reviews", label: "Attendance corrections", icon: CalendarClock, group: "PEOPLE", readOnly: true },
  { id: "shift-handovers", label: "Shift handovers", icon: ClipboardList, group: "PEOPLE", readOnly: true },
  { id: "my-shifts", label: "My shifts", icon: ClipboardList, group: "SELF SERVICE", readOnly: true },
  { id: "my-response-alerts", label: "My response alerts", icon: Bell, group: "SELF SERVICE", readOnly: true },
  { id: "my-payslips", label: "My payslips", icon: FileText, group: "SELF SERVICE", readOnly: true },
  { id: "access", label: "Manage branch access", icon: Fingerprint, group: "SETTINGS" },
  { id: "client-service", label: "Client service releases", icon: FileCheck2, group: "OPERATIONS" },
  { id: "client-portal", label: "My client service portal", icon: FileCheck2, group: "SELF SERVICE" },
  { id: "tenant-plans", label: "Company plan & usage", icon: CreditCard, group: "SETTINGS" },
  { id: "appearance", label: "Brand & website studio", icon: Palette, group: "SETTINGS" },
  { id: "resilience", label: "Platform resilience", icon: ShieldCheck, group: "PLATFORM" },
];

const structure: Record<string, { title: string; description: string; columns: { key: string; title: string }[]; fields?: Field[] }> = {
  branches: {
    title:"Branches & head office",description:"Organize autonomous branch operations with consolidated head-office oversight",
    columns:[{key:"branch_name",title:"Branch"},{key:"code",title:"Branch code"},{key:"name",title:"Operating unit"},
      {key:"region_name",title:"Region"},{key:"manager_name",title:"Branch manager"},
      {key:"is_head_office",title:"Office type"},{key:"status",title:"Status"}],
    fields:[{name:"code",label:"Branch code",required:true},{name:"name",label:"Branch name",required:true},
      {name:"region",label:"Region",kind:"select",ref:"regions"},
      {name:"manager",label:"Branch manager",kind:"select",ref:"employees"},
      {name:"address",label:"Office address",kind:"textarea"},
      {name:"phone",label:"Phone number"},{name:"email",label:"Email address",kind:"email"},
      {name:"status",label:"Status",kind:"select",choices:[{value:"active",label:"Active"},{value:"inactive",label:"Inactive"}]}],
  },
  regions: {
    title:"Operating regions",description:"Define the geographical regions available for branch locations and security posts",
    columns:[{key:"code",title:"Region code"},{key:"name",title:"Region"}],
    fields:[{name:"code",label:"Region code",required:true},{name:"name",label:"Region name",required:true}],
  },
  clients: {
    title: "Client portfolio", description: "Your organization's contracted and prospective customers",
    columns: [{key:"branch_name",title:"Branch"},{key:"name",title:"Client"},{key:"industry",title:"Industry"},{key:"contact_person",title:"Contact"},{key:"status",title:"Status"}],
    fields:[{name:"name",label:"Client name",required:true},{name:"industry",label:"Industry"},{name:"contact_person",label:"Primary contact"},
      {name:"contact_email",label:"Contact email",kind:"email"},{name:"contact_phone",label:"Contact number"},
      {name:"status",label:"Client status",kind:"select",choices:[{value:"prospect",label:"Prospect"},{value:"active",label:"Active"},{value:"inactive",label:"Inactive"}]}],
  },
  sites: {
    title: "Managed security sites", description: "The operating locations and posts under your company's care",
    columns:[{key:"branch_name",title:"Branch"},{key:"code",title:"Site code"},{key:"name",title:"Location"},{key:"client_name",title:"Client"},{key:"region_name",title:"Region"},{key:"required_headcount",title:"Target officers"},{key:"status",title:"Status"}],
    fields:[{name:"code",label:"Site code",required:true},{name:"name",label:"Site name",required:true},{name:"client",label:"Client",kind:"select",ref:"clients",required:true},
      {name:"region",label:"Region",kind:"select",ref:"regions",required:true},{name:"address",label:"Physical address",kind:"textarea"},
      {name:"required_headcount",label:"Required officers",kind:"number"},{name:"status",label:"Status",kind:"select",choices:[{value:"active",label:"Active"},{value:"inactive",label:"Inactive"}]}],
  },
  employees: {
    title: "People & workforce", description: "Find every field officer, supervisor and office team member",
    columns:[{key:"branch_name",title:"Branch"},{key:"employee_number",title:"Staff ID"},{key:"full_name",title:"Full name"},{key:"role",title:"Position"},{key:"region_name",title:"Region"},{key:"status",title:"Status"}],
    fields:[{name:"employee_number",label:"Employee number",required:true},{name:"first_name",label:"First name",required:true},
      {name:"last_name",label:"Last name",required:true},{name:"phone",label:"Telephone"},{name:"email",label:"Email",kind:"email"},
      {name:"role",label:"Job function",kind:"select",choices:[
        {value:"guard",label:"Security officer"},{value:"supervisor",label:"Field supervisor"},{value:"control_room",label:"Control room"},
        {value:"administration",label:"Administration"},{value:"management",label:"Management"},
        {value:"technician",label:"Technician"},{value:"other",label:"Other"}]},
      {name:"region",label:"Region",kind:"select",ref:"regions"},
      {name:"supervisor",label:"Reporting supervisor",kind:"select",ref:"employees"},
      {name:"employed_on",label:"Employment date",kind:"date"},
      {name:"status",label:"Status",kind:"select",choices:[{value:"active",label:"Active"},{value:"leave",label:"On leave"},{value:"suspended",label:"Suspended"},{value:"exited",label:"Exited"}]}],
  },
  contracts: {
    title: "Contract lifecycle", description: "Commercial terms, expiry windows and renewal oversight",
    columns:[{key:"branch_name",title:"Branch"},{key:"contract_number",title:"Contract"},{key:"title",title:"Service"},{key:"client_name",title:"Client"},{key:"ends_on",title:"Expiry"},{key:"monthly_value",title:"Monthly value (₵)"},{key:"status",title:"Status"}],
    fields:[{name:"contract_number",label:"Contract reference",required:true},{name:"title",label:"Contract title",required:true},
      {name:"client",label:"Client",kind:"select",ref:"clients",required:true},{name:"signed_on",label:"Signed date",kind:"date"},
      {name:"starts_on",label:"Start date",kind:"date",required:true},{name:"ends_on",label:"End date",kind:"date",required:true},
      {name:"notice_days",label:"Renewal notice (days)",kind:"number"},{name:"monthly_value",label:"Monthly contract value (₵)",kind:"number"},
      {name:"status",label:"Contract status",kind:"select",choices:[{value:"draft",label:"Draft"},{value:"active",label:"Active"},
        {value:"expired",label:"Expired"},{value:"terminated",label:"Terminated"}]}],
  },
  deployments: {
    title: "Field deployments", description: "Know precisely who is working at each client location",
    columns:[{key:"branch_name",title:"Branch"},{key:"employee_name",title:"Officer"},{key:"site_name",title:"Assigned site"},{key:"starts_on",title:"From"},{key:"ends_on",title:"Until"},{key:"status",title:"Status"}],
    fields:[{name:"employee",label:"Employee",kind:"select",ref:"employees",required:true},
      {name:"site",label:"Site",kind:"select",ref:"sites",required:true},{name:"contract",label:"Contract",kind:"select",ref:"contracts"},
      {name:"supervisor",label:"Supervisor",kind:"select",ref:"employees"},
      {name:"starts_on",label:"Start date",kind:"date",required:true},{name:"ends_on",label:"End date",kind:"date"},
      {name:"monthly_bill_rate",label:"Client billing rate (₵)",kind:"number"},
      {name:"status",label:"Status",kind:"select",choices:[{value:"scheduled",label:"Scheduled"},{value:"active",label:"Active"},{value:"ended",label:"Ended"}]}]
  },
  shifts: {
    title: "Shift management", description: "Schedule operational coverage and assigned supervisors",
    columns:[{key:"branch_name",title:"Branch"},{key:"site_name",title:"Site"},{key:"starts_at",title:"Shift starts"},{key:"ends_at",title:"Shift ends"},{key:"supervisor",title:"Supervisor"}],
    fields:[{name:"site",label:"Security site",kind:"select",ref:"sites",required:true},
      {name:"starts_at",label:"Shift begins (Ghana time)",kind:"datetime-local",required:true},
      {name:"ends_at",label:"Shift ends (Ghana time)",kind:"datetime-local",required:true},
      {name:"supervisor",label:"Supervisor",kind:"select",ref:"employees"},{name:"notes",label:"Shift instructions",kind:"textarea"}],
  },
  incidents: {
    title: "Incident command", description: "Log, triage and resolve events at contracted premises",
    columns:[{key:"reference",title:"Reference"},{key:"title",title:"Incident"},{key:"site_name",title:"Site"},{key:"severity",title:"Priority"},{key:"status",title:"Status"}],
    fields:[{name:"reference",label:"Incident reference",required:true},{name:"title",label:"Incident title",required:true},
      {name:"site",label:"Security site",kind:"select",ref:"sites",required:true},{name:"description",label:"What happened?",kind:"textarea",required:true},
      {name:"occurred_at",label:"Occurred at (Ghana time)",kind:"datetime-local",required:true},
      {name:"severity",label:"Severity",kind:"select",choices:[{value:"low",label:"Low"},{value:"medium",label:"Medium"},{value:"high",label:"High"},{value:"critical",label:"Critical"}]},
      {name:"status",label:"Status",kind:"select",choices:[{value:"open",label:"Open"},{value:"investigating",label:"Investigating"},{value:"resolved",label:"Resolved"},{value:"closed",label:"Closed"}]}],
  },
  invoices: {
    title: "Billing & receivables", description: "View issued invoices, payment dates and receivables",
    columns:[{key:"branch_name",title:"Branch"},{key:"number",title:"Invoice"},{key:"client_name",title:"Client"},{key:"issued_on",title:"Issued"},{key:"due_on",title:"Due"},{key:"total",title:"Amount"},{key:"status",title:"Status"}],
  },
  "payroll-runs": {
    title: "Payroll administration", description: "Track payroll approval and payment status",
    columns:[{key:"branch_name",title:"Branch"},{key:"period_month",title:"Payroll month"},{key:"status",title:"Status"},{key:"organisation",title:"Organization"}],
  },
  "my-shifts": {
    title: "My shifts", description: "Your personal duty roster and attendance",
    columns:[{key:"site_name",title:"Assigned site"},{key:"starts_at",title:"Start"},{key:"ends_at",title:"End"},{key:"attendance",title:"Attendance"},{key:"check_in",title:"Checked in"},{key:"check_out",title:"Checked out"}],
  },
  "my-payslips": {
    title: "My payslips", description: "Your finalized payroll history",
    columns:[{key:"payroll_run",title:"Pay run"},{key:"basic",title:"Basic (₵)"},{key:"allowances",title:"Allowances (₵)"},{key:"deductions",title:"Deductions (₵)"},{key:"net_pay",title:"Net (₵)"}],
  },
};

async function api<T = Item>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${apiBase}${path}`, { credentials:"same-origin", cache:"no-store", ...init,
    headers: { ...(init?.body ? {"Content-Type":"application/json", "X-CSRFToken":getCookie("csrftoken")} : {}), ...(init?.headers || {}) }});
  let body: Item | null = null;
  try { body = await response.json(); } catch {}
  if (!response.ok) {
    const detail = body?.detail;
    if (typeof detail === "string") throw new Error(detail);
    if (body) throw new Error(Object.entries(body).map(([key,val]) => `${key}: ${Array.isArray(val)?val.join(", "):String(val)}`).join(" • "));
    throw new Error(`Request failed (${response.status})`);
  }
  return body as T;
}
function getCookie(name: string): string {
  if (typeof document === "undefined") return "";
  const result = document.cookie.match(new RegExp("(?:^|; )" + name + "=([^;]*)"));
  return result ? decodeURIComponent(result[1]) : "";
}
const money=formatMoney;
function formatCell(val: unknown, key: string, currency?:string) {
  if (val === undefined || val === null || val === "") return "—";
  if (key === "monthly_value" || key === "total" || key === "net_pay" || key === "basic" || key === "allowances" || key === "deductions") return money(String(val),currency);
  if (["starts_at","ends_at","occurred_at","check_in","check_out"].includes(key) && typeof val === "string") return new Date(val).toLocaleString("en-GH",{timeZone:"Africa/Accra",dateStyle:"medium",timeStyle:"short"});
  if (key === "is_head_office") return val ? "Head office" : "Branch";
  if (key === "status" || key === "severity" || key === "attendance") return String(val).replaceAll("_"," ").replace(/^./,c=>c.toUpperCase());
  return String(val);
}

// UX availability is advisory; the API validates the server clock and assigned employee.
function availableDutyAction(record:Item):"check-in"|"check-out"|null {
  const start=Date.parse(String(record.starts_at||""));
  const end=Date.parse(String(record.ends_at||""));
  const now=Date.now();
  if(!Number.isFinite(start)||!Number.isFinite(end))return null;
  if(record.check_out)return null;
  if(record.check_in)return now<=end+12*60*60*1000?"check-out":null;
  if(String(record.attendance)==="absent")return null;
  return now>=start-60*60*1000&&now<end?"check-in":null;
}
function Brand({small=false}:{small?:boolean}) {
  return <div className="brand"><div className="brand-symbol"><ShieldHalf size={small?21:26} strokeWidth={1.8}/></div>
    <div className="brand-text"><strong>iCOMMAND<span>360</span></strong><small>SECURITY ENTERPRISE OS</small></div></div>;
}
function Login({onSuccess}:{onSuccess:()=>Promise<void>}) {
  const [username,setUsername]=useState("");const [password,setPassword]=useState("");
  const [busy,setBusy]=useState(false);const [error,setError]=useState("");
  const [demoAccounts,setDemoAccounts]=useState<{username:string;label:string}[]>([]);
  const [selectedDemo,setSelectedDemo]=useState("");
  useEffect(()=>{
    let active=true;
    api<{accounts:{username:string;label:string}[]}>("/auth/demo-accounts/")
      .then(response=>{if(active)setDemoAccounts(response.accounts);})
      .catch(()=>{if(active)setDemoAccounts([]);});
    return ()=>{active=false};
  },[]);
  const submit=async (e:React.FormEvent)=>{e.preventDefault();setBusy(true);setError("");
    try {await fetch(`${apiBase}/auth/csrf/`,{credentials:"same-origin"});await api("/auth/login/",{method:"POST",body:JSON.stringify({username,password})});await onSuccess();}
    catch(e){setError(e instanceof Error?e.message:"Sign-in failed");}finally{setBusy(false);}
  };
  const enterDemo=async ()=>{
    if(!selectedDemo || busy)return;
    setBusy(true);setError("");
    try {
      await fetch(`${apiBase}/auth/csrf/`,{credentials:"same-origin",cache:"no-store"});
      await api("/auth/demo-login/",{method:"POST",body:JSON.stringify({username:selectedDemo})});
      await onSuccess();
    }catch(e){setError(e instanceof Error?e.message:"Demo sign-in failed");}
    finally{setBusy(false);}
  };
  return <main className="login-screen">
    <section className="login-story"><div className="login-story-inner"><Brand/><div className="story-main">
      <div className="eyebrow gold"><span className="eyebrow-dot"/> THE FUTURE OF SECURITY MANAGEMENT</div>
      <h1>Every person.<br/>Every site.<br/><em>One command.</em></h1>
      <p>Connected operations, trusted oversight and intelligent decision-making for modern security enterprises.</p>
      <div className="story-divider"/><div className="story-line"><ShieldCheck size={21}/><span>Enterprise-grade access governance</span></div>
      <div className="story-line"><Activity size={21}/><span>Live operational visibility from real data</span></div>
      <div className="story-line"><Globe2 size={21}/><span>Built for Ghana. Designed to scale.</span></div>
    </div><div className="story-footer">iCOMMAND360 <span>•</span> SECURE ENTERPRISE PLATFORM</div></div></section>
    <section className="login-form-side"><div className="mobile-brand"><Brand small/></div><div className="login-panel">
      <div className="login-badge"><LockKeyhole size={16}/> AUTHORIZED PERSONNEL ONLY</div>
      <h2>Welcome back</h2><p className="muted">Sign in to your secure operations workspace.</p>
      {demoAccounts.length>0&&<section className="demo-login" aria-label="Explore demonstration accounts">
        <div className="demo-login-heading"><span><ShieldCheck size={17}/> Explore the demo</span><span className="demo-status">SAMPLE DATA</span></div>
        <p>Choose a role to explore iCommand360 instantly. No password required; demonstration records only.</p>
        <label htmlFor="demo-persona">Demo user</label>
        <select id="demo-persona" value={selectedDemo} onChange={e=>setSelectedDemo(e.target.value)} disabled={busy}>
          <option value="">Select a demo role...</option>
          {demoAccounts.map(account=><option key={account.username} value={account.username}>{account.label}</option>)}
        </select>
        <button className="demo-launch" type="button" onClick={enterDemo} disabled={!selectedDemo||busy}>
          {busy?"Opening workspace…":"Explore selected role"}<ArrowRight size={16}/>
        </button>
      </section>}
      <form onSubmit={submit}><label>Username<input autoComplete="username" required value={username} onChange={e=>setUsername(e.target.value)} placeholder="Your username"/></label>
        <label>Password<input autoComplete="current-password" type="password" required value={password} onChange={e=>setPassword(e.target.value)} placeholder="Enter your password"/></label>
        {error&&<div className="form-error"><CircleAlert size={17}/>{error}</div>}
        <button className="primary full" type="submit" disabled={busy}>{busy?"Authenticating…":"Secure sign in"}<ArrowRight size={19}/></button>
      </form>
      <div className="login-hint"><Fingerprint size={21}/><span>All system access is role-controlled and logged. Contact your company administrator if you need an account.</span></div>
    </div><p className="login-credit">iCommand360 · Private enterprise system</p></section>
  </main>;
}

function Dialog({title,children,onClose}:{title:string;children:React.ReactNode;onClose:()=>void}) {
  useEffect(()=>{const handler=(e:KeyboardEvent)=>{if(e.key==="Escape")onClose()};window.addEventListener("keydown",handler);return()=>window.removeEventListener("keydown",handler)},[onClose]);
  return <div className="modal-backdrop" role="presentation" onMouseDown={e=>{if(e.target===e.currentTarget)onClose()}}>
    <section className="modal" role="dialog" aria-modal="true" aria-label={title}><header className="modal-head"><div><small>RECORD MANAGEMENT</small><h2>{title}</h2></div><button aria-label="Close dialog" className="icon-button" onClick={onClose}><X size={19}/></button></header>{children}</section>
  </div>;
}
function MetricCard({label,value,icon:Icon,sub,className=""}:{label:string;value:string|number;icon:LucideIcon;sub:string;className?:string}) {
  return <div className={`metric-card ${className}`}><div className="metric-top"><span>{label}</span><div className="metric-icon"><Icon size={20}/></div></div><div className="metric-value">{value}</div><div className="metric-sub">{sub}</div></div>;
}
function StatusTag({value}:{value:string}) {
  const type=["active","paid","present","resolved","closed","approved"].includes(value)?"green":
    ["critical","overdue","terminated","suspended"].includes(value)?"red":
    ["high","part_paid","draft","investigating","scheduled"].includes(value)?"amber":"neutral";
  return <span className={`status ${type}`}><i/>{value.replaceAll("_"," ")}</span>;
}
function labelOf(record:Item,resource:string) {
  if(resource==="employees")return String(record.full_name||record.employee_number);
  if(resource==="contracts")return String(record.contract_number||record.title);
  return String(record.name || record.title || record.id);
}
function Exports({rows,columns,title}:{rows:Item[];columns:{key:string;title:string}[];title:string}) {
  const download=()=>{
    const csv=csvRows([columns.map(c=>c.title),...rows.map(r=>columns.map(c=>formatCell(r[c.key],c.key,typeof r.currency==="string"?r.currency:undefined)))]);
    const url=URL.createObjectURL(new Blob(["\ufeff"+csv],{type:"text/csv;charset=utf-8"}));
    const a=document.createElement("a");a.href=url;a.download=`icommand360-${title.toLowerCase().replaceAll(" ","-")}.csv`;a.click();
    URL.revokeObjectURL(url);
  };
  return <button className="secondary" onClick={download} disabled={!rows.length}><ArrowDownToLine size={16}/> Export visible rows</button>;
}
export default function Home() {
  const confirmAction=useConfirmAction();
  const [booting,setBooting]=useState(true);
  const [person,setPerson]=useState<Person|null>(null);
  const [organisations,setOrganisations]=useState<Organisation[]>([]);
  const [branchData,setBranches]=useState<Branch[]>([]);
  const [branchesKey,setBranchesKey]=useState("");
  const [branchId,setBranchId]=useState<number|null>(null);
  const [brandingData,setBranding]=useState<Branding|null>(null);
  const [brandingKey,setBrandingKey]=useState("");
  const [orgId,setOrgId]=useState<number|null>(null);
  const [section,setSection]=useState("overview");
  const [menuOpen,setMenuOpen]=useState(false);
  const [overviewData,setOverview]=useState<Overview|null>(null);
  const [itemData,setItems]=useState<Item[]>([]);
  const [page,setPage]=useState(1);
  const [itemTotal,setTotal]=useState(0);
  const [loadedKey,setLoadedKey]=useState("");
  const [search,setSearch]=useState("");
  const [loading,setLoading]=useState(false);
  const [attendanceBusy,setAttendanceBusy]=useState<number|null>(null);
  const [attendanceNotice,setAttendanceNotice]=useState("");
  const [error,setError]=useState("");
  const [modal,setModal]=useState<"add"|"edit"|null>(null);
  const [editing,setEditing]=useState<Item|null>(null);
  const [values,setValues]=useState<Record<string,string>>({});
  const [refs,setRefs]=useState<Record<string,Item[]>>({});
  const [saving,setSaving]=useState(false);
  const [inspection,setInspection]=useState<Inspection|null>(null);
  const companyKey=JSON.stringify([person?.username??null,orgId]);
  const scopeKey=JSON.stringify([companyKey,branchId,section]);
  const recordKey=JSON.stringify([scopeKey,page]);
  const companyRef=useRef(companyKey),scopeRef=useRef(scopeKey),recordRef=useRef(recordKey);
  companyRef.current=companyKey;scopeRef.current=scopeKey;recordRef.current=recordKey;
  const brandVersion=useRef(0),branchVersion=useRef(0),recordVersion=useRef(0),editorVersion=useRef(0),inspectionVersion=useRef(0);
  const [editorScope,setEditorScope]=useState(""),[inspectionScope,setInspectionScope]=useState("");
  const branches=branchesKey===companyKey?branchData:[];
  const branding=brandingKey===companyKey?brandingData:null;
  const overview=loadedKey===recordKey?overviewData:null;
  const items=loadedKey===recordKey?itemData:[];
  const total=loadedKey===recordKey?itemTotal:0;
  const sidebarRef=useRef<HTMLElement|null>(null),menuButton=useRef<HTMLButtonElement|null>(null),closeButton=useRef<HTMLButtonElement|null>(null);
  useEffect(()=>{
    if(!menuOpen)return;
    const media=window.matchMedia("(max-width:1024px)");
    if(!media.matches){setMenuOpen(false);return;}
    closeButton.current?.focus();
    const keydown=(e:KeyboardEvent)=>{
      if(e.key==="Escape"){e.preventDefault();setMenuOpen(false);return;}
      if(e.key!=="Tab")return;
      const controls=Array.from(sidebarRef.current?.querySelectorAll<HTMLElement>("button:not([disabled]),a[href],input:not([disabled]),select:not([disabled])")??[]).filter(el=>el.getClientRects().length>0);
      if(!controls.length)return;
      const first=controls[0],last=controls[controls.length-1];
      if(e.shiftKey&&(document.activeElement===first||!sidebarRef.current?.contains(document.activeElement))){e.preventDefault();last.focus();}
      else if(!e.shiftKey&&(document.activeElement===last||!sidebarRef.current?.contains(document.activeElement))){e.preventDefault();first.focus();}
    };
    const resize=()=>{if(!media.matches)setMenuOpen(false);};
    document.addEventListener("keydown",keydown);media.addEventListener("change",resize);
    return()=>{document.removeEventListener("keydown",keydown);media.removeEventListener("change",resize);if(media.matches)menuButton.current?.focus();};
  },[menuOpen]);
  useEffect(()=>{
    editorVersion.current++;inspectionVersion.current++;
    setModal(null);setEditing(null);setInspection(null);setRefs({});setError("");setAttendanceNotice("");
  },[scopeKey]);


  const bootstrap=useCallback(async()=>{
    try{
      const me=await api<Person>("/me/");
      setPerson(me);
      const management = me.is_superuser || me.grants.some(g=>
        ["executive","admin","operations","hr","finance"].includes(g.role)
        && !g.region_id && !g.client_id && !g.site_id);
      const clientOnly=!me.is_superuser&&me.grants.length>0&&me.grants.every(g=>g.role==="client");
      setSection(clientOnly?"client-portal":management?"overview":"my-shifts");
      const result=await api<{results:Organisation[]}>("/organisations/");
      setOrganisations(result.results);
      setOrgId(previous=>previous&&result.results.some(o=>o.id===previous)?previous:result.results[0]?.id||null);
    }catch{setPerson(null);}
    finally{setBooting(false);}
  },[]);
  useEffect(()=>{bootstrap()},[bootstrap]);

  const refreshBrand=useCallback(async()=>{
    const version=++brandVersion.current;
    if(!person||!orgId){setBranding(null);setBrandingKey("");return;}
    try{const result=await api<Branding>(`/branding/?organisation_id=${orgId}`);
      if(version===brandVersion.current&&companyRef.current===companyKey){setBranding(result);setBrandingKey(companyKey);}}
    catch{if(version===brandVersion.current&&companyRef.current===companyKey){setBranding(null);setBrandingKey("");}}
  },[person,orgId,companyKey]);
  useEffect(()=>{void refreshBrand();return()=>{brandVersion.current++;}},[refreshBrand]);

  const refreshBranches=useCallback(async()=>{
    const version=++branchVersion.current;
    if(!person||!orgId){setBranches([]);setBranchesKey("");setBranchId(null);return;}
    try{
      const result=await api<{results:Branch[]}>(`/branches/?organisation=${orgId}`);
      if(version!==branchVersion.current||companyRef.current!==companyKey)return;
      const permitted=result.results;
      setBranches(permitted);setBranchesKey(companyKey);
      const headOfficePermission=person.is_superuser||person.grants.some(g=>
        g.organisation_id===orgId && ["admin","executive","operations","hr","finance"].includes(g.role)
        && !g.branch_id && !g.region_id && !g.site_id && !g.client_id);
      setBranchId(previous=>previous&&permitted.some(b=>b.id===previous)?previous:headOfficePermission?null:permitted[0]?.id??null);
    }catch{if(version===branchVersion.current&&companyRef.current===companyKey){setBranches([]);setBranchesKey("");setBranchId(null);}}
  },[person,orgId,companyKey]);
  useEffect(()=>{void refreshBranches();return()=>{branchVersion.current++;}},[refreshBranches]);

  const load=useCallback(async()=>{
    if(recordRef.current!==recordKey)return;
    const version=++recordVersion.current;
    if(["client-service","client-portal","tenant-plans","appearance","workflows","finances","access","ledger","procurement","patrol","control-room","my-response-alerts","resilience","attendance-reviews","shift-handovers"].includes(section)){setLoading(false);return;}
    if(!orgId&&section!=="my-shifts"&&section!=="my-payslips")return;
    const current=()=>version===recordVersion.current&&recordRef.current===recordKey;
    setLoading(true);setError("");
    try{
      if(section==="overview"){
        const response=await api<Overview>(`/overview/?organisation_id=${orgId}${branchId?"&branch_id="+branchId:""}`);
        if(!current())return;
        setOverview(response);setItems([]);setTotal(0);
      }else{
        const own=section.startsWith("my-");
        const dutyQuery=new URLSearchParams();if(orgId)dutyQuery.set("organisation",String(orgId));if(branchId!==null)dutyQuery.set("branch",String(branchId));
        const result=await api<{results:Item[];count:number}|Item[]>(own?`/${section}/${section==="my-shifts"?"?"+dutyQuery.toString():""}`:`/${section}/?organisation=${orgId}&page=${page}${branchId&&!["branches","regions"].includes(section)?"&branch="+branchId:""}`);
        if(!current())return;
        setItems(Array.isArray(result)?result:result.results);setTotal(Array.isArray(result)?result.length:result.count);setOverview(null);
      }
      setLoadedKey(recordKey);
    }catch(e){if(current()){setError(e instanceof Error?e.message:"Unable to retrieve records");setLoadedKey("");}}
    finally{if(current())setLoading(false);}
  },[orgId,branchId,section,page,recordKey]);
  useEffect(()=>{if(person)void load();return()=>{recordVersion.current++;}},[person,load]);
  useEffect(()=>{setPage(1);setSearch("");},[section,orgId,branchId]);

  const selfDutyAction=async(record:Item)=>{
    const capturedScope=scopeKey;
    const action=availableDutyAction(record);
    const id=Number(record.id);
    if(!action||!Number.isInteger(id)||attendanceBusy!==null)return;
    const verb=action==="check-in"?"check in":"check out";
    if(!(await confirmAction({
      title:action==="check-in"?"Confirm duty check-in":"Confirm duty check-out",
      description:`Record that you want to ${verb} for ${String(record.site_name||"your assigned site")}. This is a self-reported attendance timestamp, not location or biometric verification.`,
      confirmLabel:action==="check-in"?"Record check-in":"Record check-out",
      tone:"standard",
    })))return;
    if(scopeRef.current!==capturedScope)return;
    setAttendanceBusy(id);setAttendanceNotice("");setError("");
    try{
      await api(`/my-shifts/${id}/${action}/`,{method:"POST",body:"{}"});
      if(scopeRef.current!==capturedScope)return;
      setAttendanceNotice(`Duty ${action==="check-in"?"check-in":"check-out"} recorded. Your supervisor can review the timestamp.`);
      await load();
    }catch(e){if(scopeRef.current===capturedScope)setError(e instanceof Error?e.message:"Unable to record attendance");}
    finally{setAttendanceBusy(null);}
  };

  const canEdit=useMemo(()=>{
    if(!person)return false;
    if(person.is_superuser)return true;
    const corp=person.grants.filter(g=>g.organisation_id===orgId
      && !g.branch_id && !g.region_id && !g.client_id && !g.site_id).map(g=>g.role);
    if(section==="branches"||section==="regions")return corp.includes("admin")||corp.includes("executive");
    const scoped=person.grants.filter(g=>g.organisation_id===orgId && branchId && g.branch_id===branchId
      && !g.region_id && !g.client_id && !g.site_id).map(g=>g.role);
    const roles=[...new Set([...corp,...scoped])];
    const admins=roles.some(r=>r==="admin"||r==="executive");
    if(admins)return true;
    if(section==="employees")return roles.includes("hr");
    if(["clients","sites","deployments","shifts","incidents"].includes(section))return roles.includes("operations");
    if(section==="contracts")return roles.includes("finance");
    return false;
  },[person,orgId,branchId,section]);

  const openEditor=async(record?:Item)=>{
    const version=++editorVersion.current;
    setEditorScope(scopeKey);setRefs({});setError("");setEditing(record||null);setModal(record?"edit":"add");
    const fields=structure[section]?.fields||[];
    const defaults:Record<string,string>={};
    for(const f of fields)defaults[f.name]=record&&record[f.name]!=null?(f.kind==="datetime-local"?ghanaInput(String(record[f.name])):String(record[f.name])):String(f.choices?.[0]?.value||"");
    setValues(defaults);
    const resources=[...new Set(fields.map(f=>f.ref).filter(Boolean))] as string[];
    const results=await Promise.all(resources.map(async r=>{
      try{const ownerBranch=record?Number(record.branch||branchId||0):branchId;
        const result=await api<{results:Item[]}>(`/${r}/?organisation=${orgId}&page_size=100${ownerBranch&&r!=="regions"?"&branch="+ownerBranch:""}`);
        return [r,result.results] as const;}catch{return[r,[]] as const;}}));
    if(version===editorVersion.current&&scopeRef.current===scopeKey)setRefs(Object.fromEntries(results));
  };
  const saveRecord=async(e:React.FormEvent)=>{
    e.preventDefault();if(!orgId||scopeRef.current!==editorScope||saving)return;
    const capturedScope=scopeKey;
    setSaving(true);setError("");
    const form:Record<string,unknown>={organisation:orgId};
    if(!["branches","regions"].includes(section)){
      const target=editing?.branch?Number(editing.branch):branchId;
      if(!target){setSaving(false);setError("Please choose an operating branch before creating a record.");return;}
      form.branch=target;
    }
    for(const f of structure[section]?.fields||[]){
      const raw=values[f.name]||"";
      if(!raw){if(editing)form[f.name]=(f.ref||f.kind==="date"||f.kind==="datetime-local")?null:"";continue;}
      if(f.ref||f.kind==="number")form[f.name]=Number(raw);
      else if(f.kind==="datetime-local"){const stamp=ghanaInputToUtc(raw);if(!stamp){setSaving(false);setError("Choose a valid Ghana date and time.");return;}form[f.name]=stamp;}
      else form[f.name]=raw;
    }
    try{
      await api(`/${section}/${editing?`${editing.id}/`:""}`,{
        method:editing?"PATCH":"POST",body:JSON.stringify(form)
      });
      if(scopeRef.current===capturedScope){setModal(null);setEditing(null);await load();}
    }catch(e){if(scopeRef.current===capturedScope)setError(e instanceof Error?e.message:"Save was unsuccessful");}
    finally{setSaving(false);}
  };
  const inspect=async(kind:"region"|"client",id:number)=>{
    const version=++inspectionVersion.current;setInspection(null);setError("");
    try {const data=await api<Item>(kind==="region"?`/region-supervision/?region_id=${id}&organisation_id=${orgId}${branchId?"&branch_id="+branchId:""}`:`/client-account/?client_id=${id}`);if(version===inspectionVersion.current&&scopeRef.current===scopeKey){setInspection({kind,data});setInspectionScope(scopeKey);}}
    catch(e){if(version===inspectionVersion.current&&scopeRef.current===scopeKey)setError(e instanceof Error?e.message:"Unable to load details");}
  };
  const canAppearanceEdit=Boolean(person?.is_superuser || person?.grants.some(g=>g.organisation_id===orgId
    && (g.role==="admin"||g.role==="executive") && !g.branch_id && !g.region_id && !g.site_id && !g.client_id));
  const logout=async()=>{
    try{await api("/auth/logout/",{method:"POST",body:"{}"});}finally{brandVersion.current++;branchVersion.current++;recordVersion.current++;editorVersion.current++;inspectionVersion.current++;setLoadedKey("");setBranchesKey("");setBrandingKey("");setPerson(null);setOrganisations([]);setBranches([]);setBranchId(null);setOrgId(null);setBranding(null);setSection("overview");}
  };

  if(booting)return <div className="loading-screen"><Brand/><span className="loading-pulse"/><p>Connecting to secure workspace…</p></div>;
  if(!person)return <Login onSuccess={bootstrap}/>;
  const title=section==="client-portal"?"My client service portal":section==="client-service"?"Client service releases":section==="shift-handovers"?"Shift handovers":section==="attendance-reviews"?"Attendance corrections":section==="overview"?"Command overview":section==="tenant-plans"?"Company plan & usage":section==="appearance"?"Brand & website studio":section==="workflows"?"Staff mobility & branch access":section==="finances"?"Operating budgets & expenses":section==="access"?"Branch user permissions":section==="ledger"?"General ledger & financial reports":section==="procurement"?"Purchasing & supplier payables":section==="patrol"?"Patrol command & checkpoints":section==="control-room"?"Security control room":section==="resilience"?"Platform resilience":section==="my-response-alerts"?"My response alerts":structure[section]?.title||"Operations";
  const desc=section==="client-portal"?"Only separately approved status summaries for your authorized sites.":section==="client-service"?"Review minimal service status sharing under verified contracts and consent.":section==="shift-handovers"?"Signed duty briefings, incoming officer acknowledgment and independent branch supervisor decisions.":section==="attendance-reviews"?"Review disputed duty attendance within authorized operating branches, with original timestamps preserved for audit.":section==="overview"?"Your enterprise at a glance. Every site, every shift, every decision.":section==="tenant-plans"?"Independently reviewed commercial terms and advisory company usage.":section==="appearance"?"Your company identity, application colors and website design — managed in one place.":section==="workflows"?"Secure cross-branch transfer requests, independent HQ approvals and manager onboarding.":section==="finances"?"Allocate monthly spending limits, approve branch expenses and record external settlements.":section==="access"?"Manage roles of existing company accounts with audited head-office permission changes.":section==="ledger"?"Balanced journals, monthly period controls, trial balances, and independent branch results.":section==="procurement"?"Supplier management, independent purchase approvals, delivery verification, invoice matching and controlled accounts payable.":section==="patrol"?"Create checkpoint routes, schedule patrols, and review verified site-code submissions by assigned officers.":section==="control-room"?"Track incident intake, responsible responders, operational updates and explicit control-room handovers.":section==="resilience"?"Platform-only visibility into verified evidence backups, malware scanning, offsite recovery and storage pressure.":section==="my-response-alerts"?"Internal response assignments and SLA notifications visible to your authorized account.":structure[section]?.description;
  const config=structure[section];
  const visible=items.filter(row=>Object.values(row).some(value=>typeof value==="string"&&value.toLowerCase().includes(search.toLowerCase())));
  const currentOrg=organisations.find(o=>o.id===orgId);
  const canCreate=Boolean(config?.fields?.length)&&canEdit&&(["branches","regions"].includes(section)||branchId!=null)&&!["invoices","payroll-runs"].includes(section);
  const groups=[...new Set(nav.map(n=>n.group))];
  const managementRoles=person.grants.filter(g=>g.organisation_id===orgId
    && !g.region_id && !g.site_id && !g.client_id
    && (!g.branch_id || g.branch_id===branchId)).map(g=>g.role);
  const hasManagementRole=(role:string)=>managementRoles.includes(role);
  const fullAccess=person.is_superuser||hasManagementRole("admin")||hasManagementRole("executive");
  const clientOnly=!person.is_superuser&&person.grants.length>0&&person.grants.every(g=>g.role==="client");
  const ownNav=nav.filter(n=>{
    if(clientOnly)return n.id==="client-portal";
    if(n.id==="client-portal")return false;
    if(n.id==="client-service")return person.is_superuser||managementRoles.some(r=>["admin","executive","operations"].includes(r));
    if(n.id==="resilience")return person.is_superuser;
    if(n.id==="workflows")return person.is_superuser||person.grants.some(g=>g.organisation_id===orgId &&
      ["admin","executive","operations","hr"].includes(g.role) &&
      !g.region_id && !g.site_id && !g.client_id && (!g.branch_id || g.branch_id===branchId));
    if(n.id==="access")return person.is_superuser||person.grants.some(g=>g.organisation_id===orgId &&
      ["admin","executive"].includes(g.role) && !g.branch_id && !g.region_id && !g.site_id && !g.client_id);
    if(n.id==="finances")return person.is_superuser||managementRoles.some(r=>
      ["admin","executive","finance","operations"].includes(r));
    if(n.id==="ledger")return person.is_superuser||managementRoles.some(r=>
      ["admin","executive","finance"].includes(r));
    if(n.id==="procurement")return person.is_superuser||managementRoles.some(r=>
      ["admin","executive","finance","operations"].includes(r));
    if(n.id==="appearance"||n.id==="tenant-plans")return canAppearanceEdit;
    if(n.id==="branches"||n.id==="regions")return managementRoles.some(r=>["admin","executive","operations","hr","finance"].includes(r));
    if(n.id==="control-room")return person.is_superuser||person.grants.some(g=>
      g.organisation_id===orgId &&
      ["admin","executive","operations","supervisor"].includes(g.role) &&
      !g.region_id && !g.site_id && !g.client_id &&
      (!g.branch_id || g.branch_id===branchId));
    if(n.id==="attendance-reviews")return person.is_superuser||person.grants.some(g=>
      (orgId===null || g.organisation_id===orgId) &&
      ["supervisor","operations","hr","admin","executive"].includes(g.role) &&
      !g.region_id && !g.site_id && !g.client_id &&
      (!g.branch_id || !branchId || g.branch_id===branchId));
    if(n.id==="my-shifts"||n.id==="my-payslips"||n.id==="patrol"||n.id==="my-response-alerts"||n.id==="shift-handovers")return true;
    if(fullAccess)return true;
    if(n.id==="overview")return ["finance","operations","hr"].some(hasManagementRole);
    if(n.id==="employees")return hasManagementRole("hr")||hasManagementRole("operations");
    if(["clients","sites","contracts","deployments","shifts","incidents"].includes(n.id))
      return hasManagementRole("operations")||(hasManagementRole("finance")&&["clients","contracts"].includes(n.id));
    if(n.id==="invoices")return hasManagementRole("finance");
    if(n.id==="payroll-runs")return hasManagementRole("finance")||hasManagementRole("hr");
    return false;
  });

  const themeStyle=themeTokens(branding) as CSSProperties;
  return <div className="app-shell" style={themeStyle}>
    <a className="skip-to-content" href="#workspace-main">Skip to workspace</a>
    <aside ref={sidebarRef} id="workspace-sidebar" className={`sidebar ${menuOpen?"sidebar-open":""}`}>
      <div className="sidebar-top"><Brand small/><button ref={closeButton} className="sidebar-close icon-button" aria-label="Close menu" onClick={()=>setMenuOpen(false)}><X size={20}/></button></div>
      <div className="workspace-label">YOUR WORKSPACE</div>
      <div className="workspace-pill"><div className="workspace-mark">{branding?.logo_url?.startsWith("https://")?
      <img src={branding.logo_url} alt="Organization logo" referrerPolicy="no-referrer"/>:
      (branding?.short_name||currentOrg?.name||"I").charAt(0).toUpperCase()}</div><div><strong>{branding?.display_name||currentOrg?.name||"iCommand360"}</strong><small>Enterprise workspace</small></div><ChevronDown size={15}/></div>
      <nav aria-label="Primary navigation" id="primary-navigation">{groups.map(group=>{
        const children=ownNav.filter(n=>n.group===group);
        if(!children.length)return null;
        return <div className="nav-group" key={group} role="group" aria-label={group}><div className="nav-label" aria-hidden="true">{group}</div>
          {children.map(({id,label,icon:Icon})=><button key={id} onClick={()=>{setSection(id);setMenuOpen(false)}} aria-current={section===id?"page":undefined} className={`nav-link ${section===id?"active":""}`}>
            <Icon size={19} strokeWidth={1.8}/><span>{label}</span>{section===id&&<span className="nav-active-dot"/>}
          </button>)}
        </div>;
      })}</nav>
      <div className="sidebar-bottom"><div className="secure-notice"><ShieldCheck size={19}/><div><strong>Protected environment</strong><span>Role-controlled access</span></div></div>
        <div className="sidebar-foot"><span>COMMAND360</span><span>FOUNDATION v0.2</span></div></div>
    </aside>
    {menuOpen&&<div className="sidebar-overlay" aria-hidden="true" onClick={()=>setMenuOpen(false)}/>}
    <div className="main-shell" inert={menuOpen}>
      <header className="topbar"><div className="topbar-left"><button ref={menuButton} className="mobile-toggle icon-button" aria-label="Open menu" aria-expanded={menuOpen} aria-controls="workspace-sidebar" onClick={()=>setMenuOpen(true)}><Menu size={22}/></button>
        <div className="topbar-crumb">WORKSPACE <ChevronRight size={14}/> <strong>{title}</strong></div></div>
        <div className="topbar-right"><span className="env-chip"><span/> SECURE WORKSPACE</span><span className="topbar-divider"/>
          <button className="topbar-refresh icon-button" aria-label="Refresh records" title="Refresh records" onClick={()=>load()}><RefreshCw size={18}/></button>
          <div className="topbar-user"><span className="avatar">{person.username.slice(0,2).toUpperCase()}</span><div><strong>{person.username}</strong><small>{person.is_superuser?"System administrator":person.grants[0]?.role||"Employee"}</small></div></div>
          <button className="icon-button" aria-label="Sign out" title="Sign out" onClick={logout}><LogOut size={19}/></button></div>
      </header>
      <main id="workspace-main" tabIndex={-1} className="content">
        <section className="page-header"><div><div className="page-kicker"><span className="live-dot"/> iCOMMAND360 ENTERPRISE OPERATIONS</div>
          <h1>{title}</h1><p>{desc}</p></div>
          <div className="header-actions">
            {organisations.length>1&&<select className="org-select" aria-label="Choose organization" value={orgId||""} onChange={e=>{setBranchId(null);setOrgId(Number(e.target.value));}}>
              {organisations.map(org=><option key={org.id} value={org.id}>{org.name}</option>)}</select>}
            {branches.length>0&&<select className="org-select branch-select" aria-label="Select operating branch" value={branchId??"all"}
              onChange={e=>setBranchId(e.target.value==="all"?null:Number(e.target.value))}>
              {person.is_superuser||person.grants.some(g=>g.organisation_id===orgId &&
                ["executive","admin","operations","finance","hr"].includes(g.role) &&
                !g.branch_id && !g.region_id && !g.site_id && !g.client_id)?
                <option value="all">All branches · HQ</option>:null}
              {branches.map(b=><option key={b.id} value={b.id}>{b.is_head_office?"🏢 ":""}{b.name}</option>)}
            </select>}
            <button className="secondary" onClick={()=>load()}><RefreshCw size={16}/> Refresh</button>
            {canCreate&&<button className="primary" onClick={()=>openEditor()}><Plus size={17}/> New record</button>}
          </div>
        </section>
        <div key={scopeKey} className="workspace-content">
        {!orgId&&section!=="resilience"&&section!=="attendance-reviews"&&section!=="shift-handovers"&&!section.startsWith("my-")?<section className="empty-state welcome-empty"><Building2 size={35}/><h3>Set up your first organization</h3>
          <p>Ask the system administrator to create the organization and assign you an access grant. No company data is loaded by default.</p></section>:
        section==="resilience" && person.is_superuser?
          <ResilienceStudio/>
        :section==="my-response-alerts"?
          <><ResponderAssignments/><ControlRoomInbox/></>
        :section==="control-room" && orgId?
          <ControlRoomStudio orgId={orgId} branchId={branchId}/>
        :section==="shift-handovers"?
          <ShiftHandovers organisation={orgId} branch={branchId}/>
        :section==="attendance-reviews"?
          <><AttendanceReport organisation={orgId} branch={branchId}/>
          <AttendanceCoverage organisation={orgId} branch={branchId}/>
          <AttendanceCorrections mode="review" organisation={orgId} branch={branchId}/></>
        :section==="patrol" && orgId?
          <PatrolStudio orgId={orgId} branchId={branchId}
            canManage={person.is_superuser||person.grants.some(g=>g.organisation_id===orgId &&
              ["admin","executive","operations","supervisor"].includes(g.role) &&
              !g.region_id && !g.site_id && !g.client_id && (!g.branch_id || !branchId || g.branch_id===branchId))}/>
        :section==="client-portal" && clientOnly && orgId?
          <ClientServicePortal orgId={orgId} branchId={null} clientMode/>:
        section==="client-service" && orgId && !clientOnly?
          <ClientServicePortal orgId={orgId} branchId={branchId} clientMode={false}/>:
        section==="tenant-plans" && orgId && canAppearanceEdit?
          <TenantPlans key={String(orgId)} orgId={orgId}/>:
        section==="appearance" && orgId?
          <AppearanceStudio orgId={orgId} initial={branding} editable={canAppearanceEdit} onSaved={(next)=>{if(companyRef.current===companyKey){setBranding(next);setBrandingKey(companyKey);}}}/>:
        section==="workflows" && orgId?
          <BranchWorkflows organisationId={orgId} branchId={branchId} currentUsername={person.username}
            canRequest={person.is_superuser||person.grants.some(g=>g.organisation_id===orgId &&
              ["admin","executive","operations","hr"].includes(g.role) &&
              !g.region_id && !g.site_id && !g.client_id && (!g.branch_id || g.branch_id===branchId))}
            canApprove={person.is_superuser||person.grants.some(g=>g.organisation_id===orgId &&
              ["admin","executive","operations","hr"].includes(g.role) &&
              !g.region_id && !g.site_id && !g.client_id && !g.branch_id)}
            canInvite={person.is_superuser||person.grants.some(g=>g.organisation_id===orgId &&
              ["admin","executive"].includes(g.role) &&
              !g.region_id && !g.site_id && !g.client_id && !g.branch_id)}
          />:
        section==="finances" && orgId?
          <BranchFinance organisationId={orgId} branchId={branchId} branches={branches} username={person.username}
            canManageBudgets={person.is_superuser||person.grants.some(g=>g.organisation_id===orgId &&
              ["admin","executive","finance"].includes(g.role) &&
              !g.branch_id && !g.region_id && !g.site_id && !g.client_id)}
            canApprove={person.is_superuser||person.grants.some(g=>g.organisation_id===orgId &&
              ["admin","executive","finance"].includes(g.role) &&
              !g.branch_id && !g.region_id && !g.site_id && !g.client_id)}
            canRequest={person.is_superuser||managementRoles.some(r=>
              ["admin","executive","finance","operations"].includes(r))}/>
        :section==="access" && orgId?
          <BranchAccessStudio organisationId={orgId} branches={branches} currentUsername={person.username}/>
        :section==="procurement" && orgId?
          <ProcurementStudio organisationId={orgId} branchId={branchId} branches={branches} username={person.username}
            canHQ={person.is_superuser||person.grants.some(g=>g.organisation_id===orgId &&
              ["admin","executive","finance"].includes(g.role) &&
              !g.branch_id && !g.region_id && !g.site_id && !g.client_id)}
            canBuy={person.is_superuser||managementRoles.some(r=>["admin","executive","operations","finance"].includes(r))}
            canReceive={person.is_superuser||managementRoles.some(r=>["admin","executive","operations"].includes(r))}
            canFinance={person.is_superuser||managementRoles.some(r=>["admin","executive","finance"].includes(r))}/>
        :section==="ledger" && orgId?
          <LedgerStudio organisationId={orgId} branchId={branchId} branches={branches} username={person.username}
            canManage={person.is_superuser||person.grants.some(g=>g.organisation_id===orgId &&
              ["admin","executive","finance"].includes(g.role) &&
              !g.branch_id && !g.region_id && !g.site_id && !g.client_id)}
            canDraft={person.is_superuser||managementRoles.some(r=>
              ["admin","executive","finance"].includes(r))}/>
        :section==="overview"?
          <>{error?<div className="inline-error"><AlertCircle size={17}/>{error}</div>:null}
          {loading&&!overview?<div className="panel loading-panel">Loading live business indicators…</div>:overview&&<>
            <div className="insight-strip"><div className="insight-icon"><Activity size={22}/></div>
              <div><strong>Operational intelligence</strong><span>These indicators come from the private operational database. No synthetic reporting figures.</span></div>
              <div className="insight-date">AS OF {new Date(overview.as_of).toLocaleDateString("en-GH",{timeZone:"Africa/Accra",day:"numeric",month:"short",year:"numeric"})}</div>
            </div>
            <div className="scope-strip"><Building2 size={16}/>
              <strong>{overview.scope==="head_office_consolidated"?"Head office · Consolidated across branches":
                branches.find(b=>b.id===overview.branch_id)?.name||"Branch workspace"}</strong>
              <span>{overview.scope==="head_office_consolidated"?"Company-wide view":
                "This view contains only this branch's operations"}</span>
            </div>
            <section className="metrics-grid">
              <MetricCard label="Active workforce" value={overview.metrics.active_staff.toLocaleString()} icon={Users} sub="Currently employed team members" className="highlighted"/>
              <MetricCard label="Security officers" value={overview.metrics.guards.toLocaleString()} icon={Shield} sub="Active field personnel"/>
              <MetricCard label="Field supervisors" value={overview.metrics.supervisors.toLocaleString()} icon={HardHat} sub="Active supervisors"/>
              <MetricCard label="Client organizations" value={overview.metrics.clients.toLocaleString()} icon={Building2} sub="Active clients"/>
              <MetricCard label="Managed sites" value={overview.metrics.sites.toLocaleString()} icon={MapPin} sub="Operational locations"/>
              <MetricCard label="Open incidents" value={overview.metrics.open_incidents.toLocaleString()} icon={Siren} sub="Requires response or follow-up"/>
              <MetricCard label="Active contracts" value={overview.metrics.active_contracts.toLocaleString()} icon={FileCheck2} sub="Signed and in force"/>
              <MetricCard label="Receivables" value={money(overview.metrics.outstanding_receivables,overview.metrics.currency)} icon={Wallet} sub={overview.metrics.receivables_reconciliation_required?"Finance reconciliation required":"Issued invoices less payments"}/>
            </section>
            {overview.scope==="head_office_consolidated"&&<BranchNetwork branches={overview.branches}
              selected={branchId} onSelect={(id)=>setBranchId(id)}/>}
            <div className="dashboard-grid">
              <section className="panel region-panel"><div className="panel-head"><div><div className="panel-kicker">COVERAGE MAP</div><h2>Workforce by region</h2></div><MapPin size={19}/></div>
                {overview.regions.length?<div className="regions">{overview.regions.map(r=>{
                  const maximum=Math.max(1,...overview.regions.map(v=>v.active_employees));
                  return <div className="region-row" key={r.id}><div className="region-row-top"><span>{r.name}</span><strong>{r.active_employees} <small>staff</small></strong></div>
                    <div className="progress-track"><div style={{width:`${Math.round(r.active_employees/maximum*100)}%`}}/></div>
                    <div className="region-meta"><span className="region-sub">{r.active_sites} active site{r.active_sites===1?"":"s"}</span><button className="region-detail" onClick={()=>inspect("region",r.id)}>Supervisors & team <ArrowRight size={13}/></button></div></div>
                })}</div>:<div className="section-empty"><MapPin size={25}/><strong>No regions configured</strong><span>Regions and operational areas will appear here once added.</span></div>}
              </section>
              <section className="panel renewals-panel"><div className="panel-head"><div><div className="panel-kicker">COMMERCIAL OVERSIGHT</div><h2>Contract renewals</h2></div><FileClock size={20}/></div>
                {overview.renewals.length?<div className="renewals">{overview.renewals.map(c=><div className="renewal-row" key={c.id}>
                  <div className="renewal-icon"><FileText size={18}/></div><div><strong>{c.client}</strong><span>{c.title}</span></div>
                  <div className="renewal-date">{new Date(c.ends_on+"T00:00:00Z").toLocaleDateString("en-GH",{timeZone:"Africa/Accra",day:"numeric",month:"short"})}</div></div>)}</div>
                  :<div className="section-empty"><FileCheck2 size={25}/><strong>No renewals due in 60 days</strong><span>Contract expiry alerts are generated from registered dates.</span></div>}
                <button className="panel-link" onClick={()=>setSection("contracts")}>View contracts <ArrowRight size={17}/></button>
              </section>
            </div>
            <section className="panel incident-panel"><div className="panel-head"><div><div className="panel-kicker">SECURITY COMMAND</div><h2>Open incidents</h2></div><button className="text-button" onClick={()=>setSection("incidents")}>Incident centre <ArrowRight size={16}/></button></div>
              {overview.incidents.length?<div className="incident-list">{overview.incidents.map(x=><div className="incident-item" key={x.id}>
                <span className="incident-symbol"><Siren size={18}/></span><div><strong>{x.title}</strong><small>{x.reference} · {x.site__name}</small></div>
                <StatusTag value={x.severity}/><StatusTag value={x.status}/></div>)}</div>
                :<div className="section-empty short"><ShieldCheck size={25}/><strong>No outstanding incidents</strong><span>Newly logged events will appear here automatically.</span></div>}
            </section>
            <div className="footer-note"><ShieldCheck size={15}/> Data is role-filtered and reflects current records · Financial figures are denominated in Ghana cedis (₵).</div>
          </>}</>:
        <><div className="records-toolbar"><label className="search-field"><Search size={18}/><input placeholder="Search visible records…" value={search} onChange={e=>setSearch(e.target.value)}/></label>
          {config&&<Exports rows={visible} columns={config.columns} title={config.title}/>}
          <span className="result-count">{total.toLocaleString()} record{total===1?"":"s"}</span>
        </div>
        {error&&<div className="inline-error"><AlertCircle size={17}/>{error}</div>}
        {section==="sites"&&orgId&&canEdit&&<LocationPolicyStudio orgId={orgId} branchId={branchId}/>}
        {section==="employees"&&orgId&&canEdit&&<><WorkforceReviews key={"workforce:"+orgId+":"+String(branchId)} orgId={orgId} branchId={branchId}/><RecruitmentStudio key={"recruitment:"+orgId+":"+String(branchId)} orgId={orgId} branchId={branchId}/><PersonnelCaseReview key={"personnel:"+orgId+":"+String(branchId)} orgId={orgId} branchId={branchId}/></>}
        {section==="payroll-runs"&&orgId&&(person.is_superuser||person.grants.some(g=>g.organisation_id===orgId&&["admin","executive","finance"].includes(g.role)&&!g.branch_id&&!g.region_id&&!g.site_id&&!g.client_id))&&<PayrollReleaseReviews orgId={orgId} branchId={branchId}/>}
        {section==="payroll-runs"&&orgId&&<PayrollAdjustmentProposals orgId={orgId} branchId={branchId}/>}
        {section==="invoices"&&orgId&&<ReceivablePosting key={"ar-postings:"+orgId+":"+String(branchId)} orgId={orgId} branchId={branchId}/>}
        {section==="invoices"&&orgId&&<ContractInvoiceDrafts key={"contract-billing:"+orgId+":"+String(branchId)} orgId={orgId} branchId={branchId}/>}
        {section==="invoices"&&orgId&&<CustomerCreditProposals key={"customer-credit:"+orgId+":"+String(branchId)} orgId={orgId} branchId={branchId}/>}
        {section==="invoices"&&orgId&&<ReceivableReminders key={"receivables:"+orgId+":"+String(branchId)} orgId={orgId} branchId={branchId}/>}
        {section==="my-shifts"&&<AttendanceCorrections mode="mine" organisation={orgId} branch={branchId}/>}
        {section==="my-shifts"&&<p className="duty-attestation-hint"><ShieldCheck size={16}/> Duty check-in/out records your personal declaration and the server timestamp. It does not independently verify your location.</p>}
        {attendanceNotice&&section==="my-shifts"&&<div className="duty-success"><Check size={16}/>{attendanceNotice}</div>}
        <section className={`panel records-panel ${section==="my-shifts"?"duty-panel":""}`}>
          {section==="my-shifts"&&<div className="duty-mobile-list">{!loading&&visible.map(record=><article className="duty-mobile-card" key={String(record.id)}>
            <div className="duty-mobile-head"><strong>{String(record.site_name||"Assigned post")}</strong><StatusTag value={String(record.attendance||"scheduled")}/></div>
            <div className="duty-mobile-times"><span><strong>Starts</strong>{formatCell(record.starts_at,"starts_at")}</span><span><strong>Ends</strong>{formatCell(record.ends_at,"ends_at")}</span><span><strong>Checked in</strong>{formatCell(record.check_in,"check_in")}</span><span><strong>Checked out</strong>{formatCell(record.check_out,"check_out")}</span></div>
            {availableDutyAction(record)?<button className="duty-action-btn" type="button" disabled={attendanceBusy!==null} onClick={()=>selfDutyAction(record)}>{attendanceBusy===Number(record.id)?"Recording…":availableDutyAction(record)==="check-in"?"Check in to duty":"Check out of duty"}</button>:
              <span className="duty-muted">{record.check_out?"Duty completed":record.check_in?"Checkout not available; contact supervisor":"Check-in available from 60 minutes before your shift"}</span>}
          </article>)}</div>}
          <div className="table-scroll"><table><thead><tr>{(config?.columns||[]).map(c=><th key={c.key}>{c.title}</th>)}{section==="my-shifts"&&<th>Duty action</th>}{canEdit&&config?.fields&&<th className="action-header">Action</th>}</tr></thead>
            <tbody>{!loading&&visible.map((record,index)=><tr key={String(record.id||index)}>{(config?.columns||[]).map(c=><td key={c.key}>
              {c.key==="status"||c.key==="severity"||c.key==="attendance"?<StatusTag value={String(record[c.key]||"unknown")}/>:c.key==="name"||c.key==="full_name"||c.key==="title"?<strong>{formatCell(record[c.key],c.key,typeof record.currency==="string"?record.currency:undefined)}</strong>:formatCell(record[c.key],c.key,typeof record.currency==="string"?record.currency:undefined)}
            </td>)}{section==="my-shifts"&&<td>{availableDutyAction(record)?<button className="duty-action-btn" type="button" disabled={attendanceBusy!==null} onClick={()=>selfDutyAction(record)}>{attendanceBusy===Number(record.id)?"Recording…":availableDutyAction(record)==="check-in"?"Check in":"Check out"}</button>:<span className="duty-muted">{record.check_out?"Completed":record.check_in?"Contact supervisor":"Outside window"}</span>}</td>}{canEdit&&config?.fields&&<td className="actions-cell">{section==="clients"&&<button className="table-action account-action" onClick={()=>inspect("client",Number(record.id))}>Account <ArrowRight size={14}/></button>}<button className="table-action" onClick={()=>openEditor(record)}>Edit <ArrowRight size={14}/></button></td>}</tr>)}</tbody></table></div>
          {loading?<div className="section-empty"><RefreshCw className="spin" size={25}/><strong>Retrieving records…</strong></div>:
          !visible.length?<div className="section-empty empty-table"><ClipboardList size={29}/><strong>{search?"No matching records":"No records yet"}</strong>
            <span>{search?"Try another search term.":"Records will appear here when they are created. Your system does not use fictional operational data."}</span>
            {!search&&canCreate&&<button className="secondary" onClick={()=>openEditor()}><Plus size={16}/> Add first record</button>}</div>:null}
          {total>30&&!section.startsWith("my-")&&<div className="pagination"><span>Page {page} · {total} total</span>
            <div><button disabled={page===1} onClick={()=>setPage(p=>p-1)}><ChevronLeft size={17}/></button><button disabled={page*30>=total} onClick={()=>setPage(p=>p+1)}><ChevronRight size={17}/></button></div></div>}
        </section>
        <div className="footer-note"><LockKeyhole size={15}/> Access is controlled by your company administrators. Record changes are audited.</div></>}
        </div>
      </main>
    </div>
    <InspectionDialog inspection={inspectionScope===scopeKey?inspection:null} onClose={()=>{inspectionVersion.current++;setInspection(null);}}/>
    {modal&&editorScope===scopeKey&&config?.fields&&<Dialog title={editing?`Edit ${config.title.toLowerCase()}`:`Add ${config.title.toLowerCase()}`} onClose={()=>{editorVersion.current++;setModal(null);setError("")}}>
      <form className="record-form" onSubmit={saveRecord}><p className="form-intro">Fields are validated on the server. Cross-company records cannot be linked.</p>
        <div className="form-grid">{config.fields.map(field=><label className={field.kind==="textarea"?"span-two":""} key={field.name}>
          {field.label}{field.required&&<span className="required">*</span>}
          {field.kind==="select"?<select required={field.required} value={values[field.name]||""} onChange={e=>setValues({...values,[field.name]:e.target.value})}>
            <option value="">Select {field.label.toLowerCase()}</option>
            {(field.choices||(refs[field.ref||""]||[]).map(row=>({value:Number(row.id),label:labelOf(row,field.ref||"")}))).map(c=><option key={c.value} value={c.value}>{c.label}</option>)}
          </select>:field.kind==="textarea"?<textarea rows={3} required={field.required} value={values[field.name]||""} onChange={e=>setValues({...values,[field.name]:e.target.value})}/>:
          <input type={field.kind||"text"} required={field.required} step={field.kind==="number"?"any":undefined}
            value={values[field.name]||""} onChange={e=>setValues({...values,[field.name]:e.target.value})}/>}
        </label>)}</div>
        {error&&<div className="form-error"><CircleAlert size={17}/>{error}</div>}
        <div className="modal-actions"><button className="secondary" type="button" onClick={()=>setModal(null)}>Cancel</button><button className="primary" type="submit" disabled={saving}>{saving?"Saving…":editing?"Save changes":"Create record"}<Check size={17}/></button></div>
      </form>
    </Dialog>}
  </div>;
}
