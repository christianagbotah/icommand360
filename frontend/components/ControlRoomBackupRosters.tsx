"use client";

import {useCallback,useEffect,useMemo,useState} from "react";
import {CheckCircle2,RefreshCw,ShieldCheck,UsersRound,AlertTriangle} from "lucide-react";

type Branch={id:number;name:string;code:string};
type Site={id:number;name:string;branch_id:number};
type Person={id:number;name:string;role:string};
type Entry={
  id:number;organisation:number;branch:number;site:number|null;site_name:string|null;
  employee:number;employee_name:string;priority:number;active:boolean;
  eligible_now:boolean;updated_at:string;
};
function csrf(){
  if(typeof document==="undefined")return "";
  const m=document.cookie.match(/(?:^|; )csrftoken=([^;]*)/);
  return m?decodeURIComponent(m[1]):"";
}
async function request<T>(path:string,init:RequestInit={}):Promise<T>{
  const r=await fetch("/api/v1/control-room/"+path,{
    cache:"no-store",credentials:"same-origin",...init,
    headers:{
      ...(init.body?{"Content-Type":"application/json","X-CSRFToken":csrf()}:{}),
      ...init.headers,
    },
  });
  let data:Record<string,unknown>={};
  try{data=await r.json() as Record<string,unknown>}catch{}
  if(!r.ok)throw new Error(typeof data.detail==="string"?data.detail:
    Object.entries(data).map(([k,v])=>`${k}: ${String(v)}`).join(" · ")||
    `Request failed (${r.status})`);
  return data as T;
}

export default function ControlRoomBackupRosters({orgId,branchId,onRosterChange}:{
  orgId:number;branchId:number|null;onRosterChange:()=>void;
}){
  const [branches,setBranches]=useState<Branch[]>([]);
  const [sites,setSites]=useState<Site[]>([]);
  const [selectedBranch,setSelectedBranch]=useState<string>(branchId?String(branchId):"");
  const [selectedSite,setSelectedSite]=useState("");
  const [responders,setResponders]=useState<Person[]>([]);
  const [roster,setRoster]=useState<Entry[]>([]);
  const [employee,setEmployee]=useState("");
  const [priority,setPriority]=useState("1");
  const [note,setNote]=useState("");
  const [disabledEntry,setDisabledEntry]=useState<number|null>(null);
  const [disableNote,setDisableNote]=useState("");
  const [editing,setEditing]=useState(false);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [notice,setNotice]=useState("");
  const [loading,setLoading]=useState(false);

  useEffect(()=>{setSelectedBranch(branchId?String(branchId):"");setSelectedSite("")},[branchId,orgId]);
  useEffect(()=>{
    let cancelled=false;
    void request<{branches:Branch[];sites:Site[]}>(`backup-options/?organisation=${orgId}`).then(data=>{
      if(cancelled)return;
      setBranches(data.branches);setSites(data.sites);
      setSelectedBranch(previous=>{
        if(previous&&data.branches.some(b=>String(b.id)===previous))return previous;
        return branchId&&data.branches.some(b=>b.id===branchId)?String(branchId):
          data.branches.length?String(data.branches[0].id):"";
      });
    }).catch(e=>{if(!cancelled)setError(e instanceof Error?e.message:"Cannot load backup branches.")});
    return ()=>{cancelled=true};
  },[orgId,branchId]);

  const scope=useMemo(()=>sites.filter(s=>String(s.branch_id)===selectedBranch),[sites,selectedBranch]);
  const load=useCallback(async(quiet=false)=>{
    if(!selectedBranch){setResponders([]);setRoster([]);return}
    if(!quiet)setLoading(true);
    try{
      const base=`organisation=${orgId}&branch=${selectedBranch}`;
      const rosterUrl=`backups/?${base}${selectedSite?"&site="+selectedSite:""}`;
      const [staff,result]=await Promise.all([
        request<{results:Person[]}>(`responders/?${base}`),
        request<{results:Entry[]}>(rosterUrl),
      ]);
      setResponders(staff.results);setRoster(result.results);
      if(!quiet)setError("");
    }catch(e){setError(e instanceof Error?e.message:"Cannot load backup roster.")}
    finally{if(!quiet)setLoading(false)}
  },[orgId,selectedBranch,selectedSite]);
  useEffect(()=>{void load()},[load]);
  const eligible=responders.filter(p=>p.id===Number(employee)||!roster.some(r=>r.employee===p.id));

  async function add(event:React.FormEvent){
    event.preventDefault();
    if(busy||!selectedBranch||!employee||note.trim().length<10)return;
    setBusy(true);setError("");setNotice("");
    try{
      await request("backups/",{
        method:"POST",
        body:JSON.stringify({
          organisation:orgId,branch:Number(selectedBranch),
          site:selectedSite?Number(selectedSite):null,
          employee:Number(employee),priority:Number(priority),
          note:note.trim(),
        }),
      });
      setNotice("Backup roster saved and audited; no assignment or dispatch was initiated.");
      setEmployee("");setPriority("1");setNote("");
      onRosterChange();
      await load(true);
    }catch(e){setError(e instanceof Error?e.message:"Could not save this backup responder.")}
    finally{setBusy(false)}
  }
  async function disable(entry:Entry){
    if(busy||disableNote.trim().length<10)return;
    setBusy(true);setError("");setNotice("");
    try{
      await request(`backups/${entry.id}/disable/`,{
        method:"POST",body:JSON.stringify({note:disableNote.trim()}),
      });
      setNotice("Backup removed from active recommendations. Prior audit records remain intact.");
      setDisabledEntry(null);setDisableNote("");
      onRosterChange();
      await load(true);
    }catch(e){setError(e instanceof Error?e.message:"Cannot deactivate backup.")}
    finally{setBusy(false)}
  }
  return <section className="cr-backups">
    <header>
      <div><h3><UsersRound size={18}/> Backup responder coverage</h3>
        <p>Prioritize authorized responders for each security site or the whole branch.</p></div>
      <div><button onClick={()=>setEditing(!editing)}>{editing?"Close roster editor":"Manage roster"}</button>
        <button aria-label="Refresh backup roster" onClick={()=>void load()} disabled={loading||busy}><RefreshCw size={16}/></button></div>
    </header>
    <p className="cr-backup-disclaimer"><ShieldCheck size={14}/>
      Roster membership is a recommended contact order, not proof that someone is on duty or available. Managers must still initiate assignments and receive explicit acceptance.
    </p>
    {error&&<p className="command-room-error"><AlertTriangle size={15}/>{error}</p>}
    {notice&&<p className="command-room-notice"><CheckCircle2 size={15}/>{notice}</p>}
    <div className="cr-backup-filters">
      <label>Operating branch
        <select value={selectedBranch} onChange={e=>{setSelectedBranch(e.target.value);setSelectedSite("");setEmployee("");}}>
          {!branches.length&&<option value="">No authorized branches</option>}
          {branches.map(b=><option key={b.id} value={b.id}>{b.name} ({b.code})</option>)}
        </select>
      </label>
      <label>Coverage area
        <select value={selectedSite} onChange={e=>{setSelectedSite(e.target.value);setEmployee("");}}>
          <option value="">All sites in this branch (fallback)</option>
          {scope.map(s=><option value={s.id} key={s.id}>{s.name}</option>)}
        </select>
      </label>
    </div>
    {loading?<p className="cr-backup-empty">Loading approved backup responders…</p>:
      !roster.length?<p className="cr-backup-empty">No backups defined for this {selectedSite?"site":"branch"} yet. Eligible responders are still selectable manually.</p>:
      <div className="cr-backup-list">{roster.map(item=><article key={item.id}>
        <div><span>Backup #{item.priority}</span>
          <strong>{item.employee_name}</strong>
          <small>{item.site_name||"Branch-wide fallback"} · {item.eligible_now?"Currently account-eligible":"Currently ineligible — review access"}</small></div>
        {editing&&<div className="cr-backup-item-actions">
          <button disabled={busy||!item.eligible_now} onClick={()=>{
            setEmployee(String(item.employee));setPriority(String(item.priority));
            setDisabledEntry(null);setNote("");setError("");
          }}>Change rank</button>
          <button disabled={busy} onClick={()=>{setDisabledEntry(item.id);setDisableNote("");}}>Deactivate</button>
        </div>}
        {disabledEntry===item.id&&editing&&<div className="cr-backup-remove">
          <label>Reason for removal<textarea rows={2} minLength={10} maxLength={700}
            value={disableNote} onChange={e=>setDisableNote(e.target.value)}
            placeholder="Document why this backup is being removed"/></label>
          <button onClick={()=>setDisabledEntry(null)} disabled={busy}>Cancel</button>
          <button disabled={busy||disableNote.trim().length<10} onClick={()=>void disable(item)}>
            Confirm deactivation
          </button>
        </div>}
      </article>)}</div>}
    {editing&&<form className="cr-backup-form" onSubmit={e=>void add(e)}>
      <h4>{employee&&roster.some(x=>x.employee===Number(employee))?"Update backup priority":"Add prioritized backup"}</h4>
      <div>
        <label>Eligible responder
          <select value={employee} required onChange={e=>setEmployee(e.target.value)}>
            <option value="">Choose a responder</option>
            {eligible.map(p=><option key={p.id} value={p.id}>{p.name} · {p.role.replaceAll("_"," ")}</option>)}
          </select>
        </label>
        <label>Priority (1 is first)
          <select value={priority} onChange={e=>setPriority(e.target.value)}>
            {Array.from({length:10},(_,i)=><option key={i} value={i+1}>{i+1}</option>)}
          </select>
        </label>
      </div>
      <label>Audit note
        <textarea rows={2} required minLength={10} maxLength={700} value={note}
          placeholder="Reason for prioritizing this responder"
          onChange={e=>setNote(e.target.value)}/>
      </label>
      <button type="submit" disabled={busy||!employee||!selectedBranch||note.trim().length<10}>
        {busy?"Saving…":"Save backup responder"}
      </button>
      <small>Each active roster can contain one person per priority. To adjust an existing responder, choose Change rank; to free an occupied rank, first move or deactivate its current holder.</small>
    </form>}
    <small className="cr-backup-foot">Ranks only apply to suggestions for future manual assignment actions. All changes are audited; external messages and automatic dispatch remain disabled.</small>
  </section>;
}
