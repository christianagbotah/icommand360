"use client";
import {useConfirmAction} from "./ConfirmationProvider";
import { useCallback, useEffect, useState } from "react";
import { ArrowRight, Building2, Check, CheckCircle2, CircleAlert, Clock3, KeyRound, RefreshCw, Search, ShieldCheck, UserRoundPlus, Users, X } from "lucide-react";

type Transfer = {
  id:number; organisation:number; employee:number; employee_name:string; employee_number:string;
  from_branch:number; from_name:string; to_branch:number; to_name:string;
  reason:string; status:string; requested_by_name:string; requested_at:string;
  decided_by_name:string|null;decided_at:string|null; decision_note:string
};
type Destination={id:number;name:string;code:string};
type Employee={id:number;full_name:string;employee_number:string;branch:number|null;branch_name:string;status:string};
type Invitation={id:string;organisation:number;branch:number;branch_name:string;email:string;role:string;
  status:string;created_at:string;expires_at:string};
type Props={
  organisationId:number;branchId:number|null;
  canRequest:boolean;canApprove:boolean;canInvite:boolean;currentUsername:string;
};
function getCookie(name:string){
  if(typeof document==="undefined")return "";
  const match=document.cookie.match(new RegExp("(?:^|; )"+name+"=([^;]*)"));
  return match?decodeURIComponent(match[1]):"";
}
async function request<T>(path:string,init?:RequestInit):Promise<T>{
  const response=await fetch(`/api/v1${path}`,{
    credentials:"same-origin",cache:"no-store",...init,
    headers:{...(init?.body?{"Content-Type":"application/json","X-CSRFToken":getCookie("csrftoken")}:{}),...(init?.headers||{})}
  });
  let body:unknown=null;try{body=await response.json()}catch{}
  if(!response.ok){
    if(body&&typeof body==="object"){
      const data=body as Record<string,unknown>;
      throw new Error(Object.entries(data).map(([key,value])=>`${key}: ${Array.isArray(value)?value.join("; "):String(value)}`).join(" · "));
    }
    throw new Error(`Request failed (${response.status})`);
  }
  return body as T;
}
const niceDate=(iso:string)=>new Date(iso).toLocaleDateString("en-GH",{timeZone:"Africa/Accra",day:"numeric",month:"short",year:"numeric"});
export default function BranchWorkflows({organisationId,branchId,canRequest,canApprove,canInvite,currentUsername}:Props){
  const confirmAction=useConfirmAction();
  const [tab,setTab]=useState<"transfers"|"invitations">("transfers");
  const [transfers,setTransfers]=useState<Transfer[]>([]);
  const [invitations,setInvitations]=useState<Invitation[]>([]);
  const [destinations,setDestinations]=useState<Destination[]>([]);
  const [employees,setEmployees]=useState<Employee[]>([]);
  const [staffSearch,setStaffSearch]=useState("");
  const [selectedEmployee,setSelectedEmployee]=useState("");
  const [destination,setDestination]=useState("");
  const [reason,setReason]=useState("");
  const [inviteEmail,setInviteEmail]=useState("");
  const [inviteRole,setInviteRole]=useState("admin");
  const [inviteBranch,setInviteBranch]=useState("");
  const [deciding,setDeciding]=useState<Transfer|null>(null);
  const [decisionNote,setDecisionNote]=useState("");
  const [busy,setBusy]=useState(false);
  const [loading,setLoading]=useState(false);
  const [error,setError]=useState("");
  const [success,setSuccess]=useState("");

  const refresh=useCallback(async()=>{
    setLoading(true);setError("");
    try{
      const [requests,locations,invites]=await Promise.all([
        request<Transfer[]>(`/staff-transfers/?organisation=${organisationId}${branchId?"&branch="+branchId:""}`),
        request<Destination[]>(`/staff-transfer-destinations/?organisation=${organisationId}`),
        canInvite?request<Invitation[]>(`/branch-invitations/?organisation=${organisationId}`):Promise.resolve([])
      ]);
      setTransfers(requests);setDestinations(locations);setInvitations(invites);
      if(!inviteBranch&&locations.length)setInviteBranch(String(locations[0].id));
    }catch(e){setError(e instanceof Error?e.message:"Unable to load branch workflows");}
    finally{setLoading(false);}
  },[organisationId,branchId,canInvite,inviteBranch]);
  useEffect(()=>{void refresh()},[refresh]);

  const findEmployees=async()=>{
    setError("");setEmployees([]);setSelectedEmployee("");
    try{
      const params=new URLSearchParams({organisation:String(organisationId),search:staffSearch});
      if(branchId)params.set("branch",String(branchId));
      const list=await request<{results:Employee[]}>(`/employees/?${params.toString()}`);
      setEmployees(list.results);
      if(!list.results.length)setError("No matching staff were found in the authorized branch.");
    }catch(e){setError(e instanceof Error?e.message:"Staff search failed");}
  };
  async function createTransfer(e:React.FormEvent){
    e.preventDefault();setError("");setSuccess("");
    if(!selectedEmployee||!destination||reason.trim().length<8){
      setError("Select a staff member, destination and reason.");return;
    }
    setBusy(true);
    try{
      await request("/staff-transfers/",{method:"POST",body:JSON.stringify({
        employee:Number(selectedEmployee),to_branch:Number(destination),reason:reason.trim()
      })});
      setReason("");setSelectedEmployee("");setEmployees([]);setStaffSearch("");
      setSuccess("Transfer submitted. It is awaiting an independent head-office decision.");
      await refresh();
    }catch(e){setError(e instanceof Error?e.message:"Transfer could not be submitted");}
    finally{setBusy(false);}
  }
  async function decide(decision:"approve"|"reject"|"cancel",record:Transfer){
    setError("");setSuccess("");
    if(decision==="reject"&&decisionNote.trim().length<5){
      setError("Provide a reason of at least five characters for rejecting a transfer.");return;
    }
    setBusy(true);
    try{
      await request(`/staff-transfers/${record.id}/decision/`,{
        method:"POST",body:JSON.stringify({decision,decision_note:decisionNote.trim()})
      });
      setDeciding(null);setDecisionNote("");
      setSuccess(decision==="approve"?"Transfer approved. Employee access and assigned branch were updated.":decision==="reject"?"Transfer rejected.":"Request cancelled.");
      await refresh();
    }catch(e){setError(e instanceof Error?e.message:"Decision could not be recorded");}
    finally{setBusy(false);}
  }
  async function invite(e:React.FormEvent){
    e.preventDefault();setError("");setSuccess("");setBusy(true);
    try{
      await request("/branch-invitations/",{method:"POST",body:JSON.stringify({
        branch:Number(inviteBranch),email:inviteEmail.trim(),role:inviteRole
      })});
      setSuccess("A 48-hour invitation was sent to the selected email address.");
      setInviteEmail("");await refresh();
    }catch(e){setError(e instanceof Error?e.message:"Invitation could not be sent");}
    finally{setBusy(false);}
  }
  async function revoke(item:Invitation){
    if(!(await confirmAction({
      title:"Revoke manager invitation",
      description:`Disable the invitation for ${item.email} at ${item.branch_name}. Its secure setup link will stop working; the audit history is retained.`,
      confirmLabel:"Revoke invitation",tone:"danger",
    })))return;
    setBusy(true);setError("");setSuccess("");
    try{
      await request(`/branch-invitations/${item.id}/revoke/`,{method:"POST",body:"{}"});
      setSuccess("Invitation revoked.");await refresh();
    }catch(e){setError(e instanceof Error?e.message:"Revoke failed");}
    finally{setBusy(false);}
  }
  const pending=transfers.filter(t=>t.status==="pending").length;

  return <section className="workflow-root">
    <div className="studio-intro"><div className="studio-intro-icon"><ShieldCheck size={24}/></div>
      <div><h2>Head office controls. Branch-level execution.</h2><p>Move people between branches with an audit trail and provision branch management through restricted invitations.</p></div>
      <span className="studio-company">{pending} pending transfers</span>
    </div>
    <div className="studio-tabs">
      <button className={tab==="transfers"?"selected":""} onClick={()=>setTab("transfers")}><Users size={17}/> Staff transfers</button>
      {canInvite&&<button className={tab==="invitations"?"selected":""} onClick={()=>setTab("invitations")}><UserRoundPlus size={17}/> Manager invitations</button>}
      <button onClick={()=>refresh()} className="workflow-refresh"><RefreshCw size={16}/>{loading?"Loading…":"Refresh"}</button>
    </div>
    {error&&<div className="form-error workflow-note"><CircleAlert size={17}/>{error}</div>}
    {success&&<div className="studio-success workflow-note"><CheckCircle2 size={17}/>{success}</div>}
    {tab==="transfers"?<div className="workflow-columns">
      <section className="panel workflow-panel">
        <div className="workflow-panel-top"><h3><Users size={19}/> Request staff transfer</h3><span>STEP 01</span></div>
        {canRequest?<form className="workflow-form" onSubmit={createTransfer}>
          <p>Search an employee by name or staff number. HQ can search across branches; branch managers can request moves from their own branch only.</p>
          <label>Find employee
            <div className="workflow-search"><input value={staffSearch} onChange={e=>setStaffSearch(e.target.value)}
              placeholder="Staff name or employee number"/><button type="button" onClick={findEmployees}><Search size={17}/> Find</button></div>
          </label>
          <label>Employee
            <select required value={selectedEmployee} onChange={e=>setSelectedEmployee(e.target.value)}>
              <option value="">Choose employee from search results</option>
              {employees.map(e=><option key={e.id} value={e.id}>{e.full_name} · {e.employee_number} ({e.branch_name})</option>)}
            </select>
          </label>
          <label>Destination branch
            <select required value={destination} onChange={e=>setDestination(e.target.value)}>
              <option value="">Choose destination</option>
              {destinations.map(b=><option key={b.id} value={b.id}>{b.name} ({b.code})</option>)}
            </select>
          </label>
          <label>Reason for transfer
            <textarea required minLength={8} maxLength={1200} rows={4} value={reason}
              onChange={e=>setReason(e.target.value)} placeholder="Why is this staff member being moved?"/>
          </label>
          <button disabled={busy} className="primary" type="submit">Submit to head office <ArrowRight size={17}/></button>
          <div className="workflow-footnote"><Clock3 size={15}/> A request never moves the employee automatically. HQ approval and deployment clearance are required.</div>
        </form>:<p className="workflow-empty">Your role does not include transfer requests.</p>}
      </section>
      <section className="panel workflow-panel">
        <div className="workflow-panel-top"><h3><Building2 size={19}/> Approval queue</h3><span>{pending} PENDING</span></div>
        <div className="workflow-transfer-list">
        {transfers.length?transfers.map(t=><article className="workflow-transfer" key={t.id}>
          <div className="workflow-transfer-head"><strong>{t.employee_name}</strong><span className={`workflow-status ${t.status}`}>{t.status}</span></div>
          <div className="workflow-transfer-id">{t.employee_number} · Requested by {t.requested_by_name}</div>
          <div className="workflow-transfer-route"><span>{t.from_name}</span><ArrowRight size={16}/><span>{t.to_name}</span></div>
          <p>{t.reason}</p>
          <div className="workflow-transfer-bottom"><small>Submitted {niceDate(t.requested_at)}</small>
            {t.status==="pending"&&canApprove&&<button type="button" onClick={()=>{setDeciding(t);setDecisionNote("")}}>Review <ArrowRight size={14}/></button>}
            {t.status==="pending"&&!canApprove&&t.requested_by_name===currentUsername&&
              <button type="button" disabled={busy} onClick={()=>decide("cancel",t)}>Cancel request</button>}
          </div>
          {t.decided_at&&<div className="workflow-decision">Decision: {t.decided_by_name||"HQ"} · {niceDate(t.decided_at)} {t.decision_note?"— "+t.decision_note:""}</div>}
        </article>):<div className="section-empty"><Users size={25}/><strong>No transfer requests yet</strong><span>New requests will appear here for head-office review.</span></div>}
        </div>
      </section>
    </div>:<div className="workflow-columns">
      <section className="panel workflow-panel">
        <div className="workflow-panel-top"><h3><KeyRound size={19}/> Invite a branch manager</h3><span>HQ ONLY</span></div>
        <form className="workflow-form" onSubmit={invite}>
          <p>Send a time-limited, single-use invitation. An invitee chooses their own password. The system never emails a password.</p>
          <label>Branch<select value={inviteBranch} onChange={e=>setInviteBranch(e.target.value)} required>
            <option value="">Choose branch</option>{destinations.map(b=><option key={b.id} value={b.id}>{b.name}</option>)}
          </select></label>
          <label>Email<input required type="email" value={inviteEmail} onChange={e=>setInviteEmail(e.target.value)} placeholder="manager@company.com"/></label>
          <label>Permission profile<select value={inviteRole} onChange={e=>setInviteRole(e.target.value)}>
            <option value="admin">Branch administrator</option><option value="operations">Operations manager</option>
            <option value="hr">HR manager</option><option value="finance">Finance manager</option>
          </select></label>
          <button className="primary" disabled={busy} type="submit"><UserRoundPlus size={17}/> Send secure invitation</button>
          <div className="workflow-footnote"><ShieldCheck size={15}/> Invitation sending requires an HTTPS domain and configured SMTP. It is safely disabled until both are ready.</div>
        </form>
      </section>
      <section className="panel workflow-panel">
        <div className="workflow-panel-top"><h3><Clock3 size={19}/> Invitation register</h3><span>{invitations.length} RECORDS</span></div>
        <div className="workflow-transfer-list">
          {invitations.length?invitations.map(i=><article className="workflow-transfer" key={i.id}>
            <div className="workflow-transfer-head"><strong>{i.email}</strong><span className={`workflow-status ${i.status}`}>{i.status}</span></div>
            <div className="workflow-transfer-id">{i.branch_name} · {i.role.replaceAll("_"," ")}</div>
            <div className="workflow-transfer-bottom"><small>Expires {niceDate(i.expires_at)}</small>
              {i.status==="pending"&&<button type="button" disabled={busy} onClick={()=>revoke(i)}>Revoke</button>}
            </div>
          </article>):<div className="section-empty"><KeyRound size={25}/><strong>No invitations sent</strong><span>Each new manager's invitation will be recorded here.</span></div>}
        </div>
      </section>
    </div>}
    {deciding&&<div className="modal-backdrop" role="presentation" onMouseDown={e=>{if(e.target===e.currentTarget)setDeciding(null)}}>
      <section className="modal workflow-decision-modal" role="dialog" aria-modal="true" aria-label="Decide staff transfer">
        <header className="modal-head"><div><small>HEAD OFFICE DECISION</small><h2>{deciding.employee_name}</h2></div>
          <button className="icon-button" onClick={()=>setDeciding(null)} aria-label="Close"><X size={20}/></button></header>
        <div className="workflow-form">
          <div className="workflow-transfer-route"><span>{deciding.from_name}</span><ArrowRight size={19}/><span>{deciding.to_name}</span></div>
          <p>{deciding.reason}</p>
          <label>Decision note<textarea rows={3} maxLength={1200} value={decisionNote} onChange={e=>setDecisionNote(e.target.value)}
            placeholder="Justification or rejection reason"/></label>
          <div className="workflow-footnote"><CircleAlert size={16}/> Approval is blocked by active deployments, future shifts or existing supervision duties. Requests cannot be self-approved.</div>
          {error&&<div className="form-error"><CircleAlert size={16}/>{error}</div>}
          <div className="workflow-decision-actions">
            <button className="secondary" disabled={busy} onClick={()=>decide("reject",deciding)}>Reject</button>
            <button className="primary" disabled={busy} onClick={()=>decide("approve",deciding)}><Check size={17}/> Approve transfer</button>
          </div>
        </div>
      </section>
    </div>}
  </section>;
}
