"use client";
import {useConfirmAction} from "./ConfirmationProvider";
import { useCallback, useEffect, useState } from "react";
import { CheckCircle2, CircleAlert, KeyRound, LockKeyhole, RefreshCw, ShieldCheck, UserRoundCog, Users, X } from "lucide-react";

type Branch={id:number;name:string;code:string;status:string;is_head_office:boolean};
type Grant={id:number;role:string;branch:number|null;branch_name:string};
type ExistingUser={id:number;username:string;name:string;email:string;employee_number:string|null;grants:Grant[]};
type Props={organisationId:number;branches:Branch[];currentUsername:string};
const roles=[["admin","Branch administrator"],["operations","Operations manager"],["hr","HR manager"],["finance","Finance manager"],["supervisor","Field supervisor"],["guard","Security officer"]];
function cookie(){const m=typeof document==="undefined"?null:document.cookie.match(/(?:^|; )csrftoken=([^;]*)/);return m?decodeURIComponent(m[1]):""}
async function api<T>(path:string,init?:RequestInit):Promise<T>{
  const res=await fetch("/api/v1"+path,{credentials:"same-origin",cache:"no-store",...init,
    headers:{...(init?.body?{"Content-Type":"application/json"}:{}),
      ...(init?.method&&init.method!=="GET"&&init.method!=="HEAD"?{"X-CSRFToken":cookie()}:{}),
      ...(init?.headers||{})}});
  let body:unknown=null;try{body=await res.json()}catch{}
  if(!res.ok){if(body&&typeof body==="object"){
    const details=body as Record<string,unknown>;
    throw new Error(Object.entries(details).map(([key,v])=>`${key}: ${Array.isArray(v)?v.join("; "):String(v)}`).join(" · "));
  }throw new Error(`Request failed (${res.status})`)}
  return body as T;
}
export default function BranchAccessStudio({organisationId,branches,currentUsername}:Props){
  const confirmAction=useConfirmAction();
  const [users,setUsers]=useState<ExistingUser[]>([]);const [selected,setSelected]=useState("");
  const [branch,setBranch]=useState("");const [role,setRole]=useState("operations");
  const [search,setSearch]=useState("");const [busy,setBusy]=useState(false);
  const [loading,setLoading]=useState(false);const [error,setError]=useState("");const [success,setSuccess]=useState("");
  const refresh=useCallback(async()=>{
    setLoading(true);setError("");
    try{setUsers(await api<ExistingUser[]>(`/branch-users/?organisation=${organisationId}`))}
    catch(e){setError(e instanceof Error?e.message:"Accounts could not be loaded")}
    finally{setLoading(false)}
  },[organisationId]);
  useEffect(()=>{void refresh()},[refresh]);
  useEffect(()=>{setBranch(String(branches.find(b=>b.status==="active")?.id||""))},[branches]);
  const chosen=users.find(u=>String(u.id)===selected);
  const visible=users.filter(u=>[u.username,u.name,u.email,u.employee_number||""]
    .some(value=>value.toLowerCase().includes(search.toLowerCase())));
  const isSelf=(username:string)=>username===currentUsername;
  async function grant(e:React.FormEvent){
    e.preventDefault();setError("");setSuccess("");setBusy(true);
    try{
      await api("/branch-user-access/",{method:"POST",body:JSON.stringify({
        organisation:organisationId,user:Number(selected),branch:Number(branch),role,
      })});
      setSuccess("Branch-specific access granted and recorded in the audit log.");await refresh();
    }catch(e){setError(e instanceof Error?e.message:"Permission change failed")}
    finally{setBusy(false)}
  }
  async function revoke(item:Grant,user:ExistingUser){
    if(!(await confirmAction({
      title:"Remove branch access",
      description:`Revoke ${item.role} access to ${item.branch_name} for @${user.username}. Existing audit history remains, and this account loses the affected branch permissions.`,
      confirmLabel:"Revoke branch permission",tone:"danger",
    })))return;
    setError("");setSuccess("");setBusy(true);
    try{
      await api(`/branch-user-access/${item.id}/`,{method:"DELETE"});
      setSuccess("Branch permission revoked and audited.");await refresh();
    }catch(e){setError(e instanceof Error?e.message:"Permission revoke failed")}
    finally{setBusy(false)}
  }
  return <div className="workflow-root">
    <div className="studio-intro"><div className="studio-intro-icon"><UserRoundCog size={25}/></div>
      <div><h2>Control branch access without sharing credentials.</h2><p>Head office can assign or revoke branch-specific roles for accounts already associated with your company. Every change is recorded.</p></div>
      <span className="studio-company">HEAD OFFICE ONLY</span></div>
    {error&&<div className="form-error workflow-note"><CircleAlert size={17}/>{error}</div>}
    {success&&<div className="studio-success workflow-note"><CheckCircle2 size={17}/>{success}</div>}
    <div className="workflow-columns">
      <section className="panel workflow-panel">
        <div className="workflow-panel-top"><h3><KeyRound size={19}/> Assign existing-account access</h3><span>ROLE-BASED</span></div>
        <form className="workflow-form" onSubmit={grant}>
          <p>This screen does not create new login credentials. For first-time employees, use the invitation workflow. Company-wide roles cannot be created here.</p>
          <label>Company account<select required value={selected} onChange={e=>setSelected(e.target.value)}>
            <option value="">Choose an existing account</option>
            {users.filter(u=>!isSelf(u.username)).map(u=><option key={u.id} value={u.id}>{u.name} · @{u.username}{u.employee_number?" · "+u.employee_number:""}</option>)}
          </select></label>
          <label>Operating branch<select required value={branch} onChange={e=>setBranch(e.target.value)}>
            <option value="">Choose branch</option>
            {branches.filter(b=>b.status==="active").map(b=><option key={b.id} value={b.id}>{b.name}{b.is_head_office?" · HQ":""}</option>)}
          </select></label>
          <label>Access role<select value={role} onChange={e=>setRole(e.target.value)}>
            {roles.map(([code,name])=><option key={code} value={code}>{name}</option>)}</select></label>
          {chosen&&<div className="access-user-summary"><Users size={18}/><div>
            <strong>{chosen.name}</strong><small>@{chosen.username} · {chosen.grants.length} existing grant{chosen.grants.length===1?"":"s"}</small></div></div>}
          <button type="submit" disabled={busy||!selected} className="primary"><ShieldCheck size={17}/> Grant branch role</button>
          <div className="workflow-footnote"><LockKeyhole size={16}/> Accounts linked to employees cannot be assigned to a different branch until the employee's transfer has been approved. You cannot edit your own access.</div>
        </form>
      </section>
      <section className="panel workflow-panel">
        <div className="workflow-panel-top"><h3><Users size={19}/> Company access directory</h3><span>{users.length} ACCOUNTS</span></div>
        <div className="access-directory-head"><label className="search-field"><input placeholder="Search users, emails and staff IDs…" value={search} onChange={e=>setSearch(e.target.value)}/></label>
          <button className="secondary" onClick={()=>refresh()} title="Refresh"><RefreshCw size={15}/></button></div>
        <div className="access-directory">
          {visible.map(user=><article key={user.id} className="access-user-card">
            <div className="access-person"><span className="access-avatar">{user.username.slice(0,2).toUpperCase()}</span>
              <div><strong>{user.name}</strong><small>@{user.username}{user.employee_number?" · "+user.employee_number:""}</small>
                {user.email&&<small>{user.email}</small>}</div>{isSelf(user.username)&&<span className="access-you">You</span>}
            </div>
            <div className="access-grants">{user.grants.length?user.grants.map(g=><div className="access-grant" key={g.id}>
              <div><strong>{g.role.toUpperCase()}</strong><span>{g.branch_name}</span></div>
              {g.branch&&!isSelf(user.username)&&<button type="button" disabled={busy} title="Revoke branch role" onClick={()=>revoke(g,user)}><X size={15}/></button>}
              </div>):<span className="access-nogrants">Employee account, no broad management grants</span>}</div>
          </article>)}
          {!loading&&!visible.length&&<div className="section-empty"><Users size={26}/><strong>No accounts found</strong><span>Only users attached to this company are shown. Account directory results are never global.</span></div>}
        </div>
      </section>
    </div>
  </div>;
}
