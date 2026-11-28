"use client";
import {ghanaInputToUtc} from "../lib/ghanaFormat";
import {useConfirmAction} from "./ConfirmationProvider";

import { useCallback, useEffect, useMemo, useState } from "react";
import PatrolExceptions from "./PatrolExceptions";
import OfflineDutyQueue from "./OfflineDutyQueue";
import PostProofStudio from "./PostProofStudio";
import { AlertCircle, ArrowRight, Check, CheckCircle2, ClipboardCheck, Clock3,
  Copy, Flag, MapPin, Plus, RefreshCw, Route as RouteIcon, ShieldCheck } from "lucide-react";

type Checkpoint = { id:number; sequence:number; name:string; instructions:string; active:boolean;
  recorded_at?:string|null; needs_attention?:boolean; note?:string };
type PatrolRoute = { id:number; organisation:number; branch:number; branch_name:string; site:number;
  site_name:string; code:string; name:string; active:boolean; checkpoints:Checkpoint[] };
type PatrolRound = { id:number; route:number; route_name:string; site_name:string; branch:number;
  officer:number; officer_name:string; status:"scheduled"|"in_progress"|"completed";
  scheduled_start:string; scheduled_end:string; started_at:string|null; finished_at:string|null;
  completed_count:number; total_count:number; has_exception:boolean; checkpoints:Checkpoint[] };
type Site = {id:number;name:string;branch:number;branch_name?:string};
type Employee = {id:number;full_name:string;branch:number;role:string;status:string;has_login:boolean};

const base="/api/v1/patrol";
function csrf() {
  if(typeof document==="undefined")return "";
  const match=document.cookie.match(/(?:^|; )csrftoken=([^;]*)/);
  return match?decodeURIComponent(match[1]):"";
}
async function request<T>(path:string,init:RequestInit={}):Promise<T>{
  const response=await fetch(path,{credentials:"same-origin",cache:"no-store",...init,
    headers:{"Content-Type":"application/json",...(init.body?{"X-CSRFToken":csrf()}:{}),...init.headers}});
  let data:Record<string,unknown>={};
  try{data=await response.json() as Record<string,unknown>}catch{}
  if(!response.ok)throw new Error(
    typeof data.detail==="string"?data.detail:
    Object.entries(data).map(([k,v])=>k+": "+String(v)).join(" • ")||"Request failed ("+response.status+")"
  );
  return data as T;
}
function moment(value:string|null|undefined){
  if(!value)return "—";
  return new Date(value).toLocaleString("en-GH",{timeZone:"Africa/Accra",dateStyle:"medium",timeStyle:"short"});
}
function label(status:string){
  return status==="in_progress"?"In progress":status==="completed"?"Completed":"Scheduled";
}
function validStart(item:PatrolRound){
  return item.status==="scheduled"&&Date.now()>=Date.parse(item.scheduled_start)-1800000
    &&Date.now()<=Date.parse(item.scheduled_end);
}

export default function PatrolStudio({orgId,branchId,canManage}:{
  orgId:number;branchId:number|null;canManage:boolean
}){
  const confirmAction=useConfirmAction();
  const [view,setView]=useState<"my"|"monitor"|"routes"|"exceptions">(canManage?"monitor":"my");
  const [routes,setRoutes]=useState<PatrolRoute[]>([]);
  const [allRounds,setAllRounds]=useState<PatrolRound[]>([]);
  const [ownRounds,setOwnRounds]=useState<PatrolRound[]>([]);
  const [sites,setSites]=useState<Site[]>([]);
  const [officers,setOfficers]=useState<Employee[]>([]);
  const [busy,setBusy]=useState(false);
  const [loading,setLoading]=useState(true);
  const [error,setError]=useState("");
  const [notice,setNotice]=useState("");
  const [oneTimeCode,setOneTimeCode]=useState("");
  const [routeName,setRouteName]=useState("");
  const [routeCode,setRouteCode]=useState("");
  const [siteId,setSiteId]=useState("");
  const [selectedRoute,setSelectedRoute]=useState("");
  const [checkpointName,setCheckpointName]=useState("");
  const [checkpointInstructions,setCheckpointInstructions]=useState("");
  const [assignRoute,setAssignRoute]=useState("");
  const [officerId,setOfficerId]=useState("");
  const [starts,setStarts]=useState("");
  const [ends,setEnds]=useState("");
  const [expanded,setExpanded]=useState<number|null>(null);
  const [checkpointCode,setCheckpointCode]=useState("");
  const [observation,setObservation]=useState("");
  const [attention,setAttention]=useState(false);

  const load=useCallback(async()=>{
    setLoading(true);setError("");
    const filter=`?organisation=${orgId}${branchId?"&branch="+branchId:""}`;
    try{
      const own=await request<{results:PatrolRound[]}>(base+"/my-rounds/");
      setOwnRounds(own.results);
      if(canManage){
        const [routeResponse,roundResponse,siteResponse,employeeResponse]=await Promise.all([
          request<{results:PatrolRoute[]}>(base+"/routes/"+filter),
          request<{results:PatrolRound[]}>(base+"/rounds/"+filter),
          request<{results:Site[]} >("/api/v1/sites/"+filter),
          request<{results:Employee[]}>("/api/v1/employees/"+filter),
        ]);
        setRoutes(routeResponse.results);setAllRounds(roundResponse.results);
        setSites(siteResponse.results);setOfficers(employeeResponse.results);
      }else{setRoutes([]);setAllRounds([]);setSites([]);setOfficers([])}
    }catch(e){setError(e instanceof Error?e.message:"Patrol records could not be loaded")}
    finally{setLoading(false)}
  },[orgId,branchId,canManage]);
  useEffect(()=>{void load()},[load]);

  const siteRoutes=useMemo(()=>routes.filter(r=>r.active),[routes]);
  const routeOfficers=useMemo(()=>{
    const route=siteRoutes.find(r=>String(r.id)===assignRoute);
    return route?officers.filter(o=>o.branch===route.branch && o.status==="active"
      && (o.role==="guard"||o.role==="supervisor") && o.has_login):[];
  },[siteRoutes,officers,assignRoute]);

  async function perform(work:()=>Promise<void>,success:string){
    setBusy(true);setError("");setNotice("");
    try{await work();setNotice(success);await load()}
    catch(e){setError(e instanceof Error?e.message:"Action failed")}
    finally{setBusy(false)}
  }
  function post<T>(endpoint:string,payload:object={}):Promise<T>{
    return request<T>(endpoint,{method:"POST",body:JSON.stringify(payload)});
  }
  async function createRoute(event:React.FormEvent){
    event.preventDefault();
    const site=sites.find(s=>String(s.id)===siteId);
    if(!site)return;
    await perform(async()=>{
      const result=await post<PatrolRoute>(base+"/routes/",{
        organisation:orgId,branch:site.branch,site:site.id,code:routeCode.trim().toUpperCase(),
        name:routeName.trim()
      });
      setSelectedRoute(String(result.id));setRouteName("");setRouteCode("");
    },"Route saved. Add checkpoints before scheduling a patrol.");
  }
  async function createCheckpoint(event:React.FormEvent){
    event.preventDefault();
    if(!selectedRoute)return;
    await perform(async()=>{
      const result=await post<{checkpoint_code_once:string}>(
        base+"/routes/"+selectedRoute+"/checkpoints/",{
          name:checkpointName.trim(),instructions:checkpointInstructions.trim()
        });
      setOneTimeCode(result.checkpoint_code_once);
      setCheckpointName("");setCheckpointInstructions("");
    },"Checkpoint added. Copy its code and securely place it at the physical post.");
  }
  async function rotateCode(routeId:number,checkpointId:number){
    if(!(await confirmAction({
      title:"Rotate checkpoint code",
      description:"The previous code stops working immediately. Replace the old physical site label with the new code after it is issued, and share it only with authorized personnel.",
      confirmLabel:"Rotate code",tone:"caution",
    })))return;
    await perform(async()=>{
      const result=await post<{checkpoint_code_once:string}>(
        base+`/routes/${routeId}/checkpoints/${checkpointId}/rotate/`);
      setOneTimeCode(result.checkpoint_code_once);
    },"New checkpoint code issued. Replace any old site label.");
  }
  async function assign(event:React.FormEvent){
    event.preventDefault();
    const start=ghanaInputToUtc(starts),end=ghanaInputToUtc(ends);
    if(!start||!end)return;
    await perform(async()=>{
      await post(base+"/rounds/",{
        route:Number(assignRoute),officer:Number(officerId),
        scheduled_start:start,scheduled_end:end
      });
      setStarts("");setEnds("");setOfficerId("");
    },"Patrol assigned. The officer can find it under My patrols.");
  }
  async function runAction(item:PatrolRound,action:"start"|"finish"){
    if(!(await confirmAction({
      title:action==="start"?"Start scheduled patrol":"Finish patrol round",
      description:action==="start"?
        `Record the start of the internal patrol for ${item.site_name}. This timestamp does not independently verify your location or physical presence.`:
        `Finish the patrol for ${item.site_name}. The existing checkpoint timestamps and exceptions remain part of the audit trail.`,
      confirmLabel:action==="start"?"Record patrol start":"Complete patrol round",
      tone:action==="start"?"standard":"caution",
    })))return;
    await perform(async()=>{await post(base+`/rounds/${item.id}/${action}/`)},
      action==="start"?"Patrol started. Visit checkpoints in order.":"Patrol completed and audited.");
  }
  async function verify(event:React.FormEvent,item:PatrolRound,checkpoint:Checkpoint){
    event.preventDefault();
    await perform(async()=>{
      await post(base+`/rounds/${item.id}/checkpoints/${checkpoint.id}/verify/`,{
        code:checkpointCode.trim(),note:observation.trim(),needs_attention:attention
      });
      setCheckpointCode("");setObservation("");setAttention(false);
    },attention?"Checkpoint recorded with a supervisor attention flag.":"Checkpoint visit timestamp recorded.");
  }
  const visible=view==="my"?ownRounds:allRounds;
  return <div className="patrol-studio">
    <div className="patrol-banner">
      <span className="patrol-banner-icon"><RouteIcon size={23}/></span>
      <div><strong>Patrol command</strong>
        <p>Structured site rounds, ordered checkpoints and accountable officer timestamps.</p></div>
      <span className="patrol-banner-badge">CODE KNOWLEDGE ONLY</span>
    </div>
    <div className="patrol-disclaimer"><ShieldCheck size={17}/>
      A checkpoint code confirms knowledge of a posted label, not GPS location or physical presence.
      Optional paired-device signatures are separate confirmations, not physical proof. No automatic CCTV, QR camera scan or biometrics.
    </div>
    <div className="patrol-tabs">
      <button className={view==="my"?"selected":""} onClick={()=>setView("my")}>My patrols <span>{ownRounds.length}</span></button>
      {canManage&&<button className={view==="monitor"?"selected":""} onClick={()=>setView("monitor")}>Branch patrols <span>{allRounds.length}</span></button>}
      {canManage&&<button className={view==="routes"?"selected":""} onClick={()=>setView("routes")}>Routes & checkpoints <span>{routes.length}</span></button>}
      {canManage&&<button className={view==="exceptions"?"selected":""} onClick={()=>setView("exceptions")}>Supervisor alerts</button>}
      <button className="patrol-refresh" onClick={()=>void load()} aria-label="Refresh patrols" disabled={loading}><RefreshCw size={16}/></button>
    </div>
    {(view==="my"||view==="routes")&&<PostProofStudio key={orgId+":"+String(branchId)+":"+view} orgId={orgId} branchId={branchId} manager={view==="routes"&&canManage}/>}
    {view==="my"&&<OfflineDutyQueue key={orgId+":"+String(branchId)} kind="patrol" operatingScope={orgId+":"+String(branchId)} targets={ownRounds.map(r=>({id:r.id,label:r.site_name+" · "+r.route_name+" · "+moment(r.scheduled_start)}))}/>}
    {error&&<div className="patrol-error"><AlertCircle size={16}/>{error}</div>}
    {notice&&<div className="patrol-notice"><Check size={16}/>{notice}</div>}
    {loading?<div className="patrol-empty"><RefreshCw size={22}/>Refreshing patrol records…</div>:
      view==="exceptions"&&canManage?<PatrolExceptions orgId={orgId} branchId={branchId}/>:
      view==="routes"&&canManage?<div className="patrol-main-grid">
        <div className="patrol-management-forms">
          <form className="patrol-form" onSubmit={createRoute}>
            <h3><Plus size={17}/> New patrol route</h3>
            <label>Security site<select required value={siteId} onChange={e=>setSiteId(e.target.value)}>
              <option value="">Select site</option>
              {sites.map(s=><option key={s.id} value={s.id}>{s.name} {s.branch_name?"· "+s.branch_name:""}</option>)}
            </select></label>
            <label>Route name<input required maxLength={160} minLength={3} value={routeName} onChange={e=>setRouteName(e.target.value)} placeholder="Evening perimeter sweep"/></label>
            <label>Unique route code<input required maxLength={35} value={routeCode} onChange={e=>setRouteCode(e.target.value)} placeholder="PERIMETER-EVENING"/></label>
            <button className="patrol-primary" type="submit" disabled={busy||!sites.length}>Create route <ArrowRight size={16}/></button>
          </form>
          <form className="patrol-form" onSubmit={createCheckpoint}>
            <h3><MapPin size={17}/> Add checkpoint</h3>
            <label>Route<select required value={selectedRoute} onChange={e=>{setSelectedRoute(e.target.value);setOneTimeCode("")}}>
              <option value="">Select route</option>{siteRoutes.map(r=><option key={r.id} value={r.id}>{r.name} · {r.site_name}</option>)}
            </select></label>
            <label>Checkpoint label<input required value={checkpointName} maxLength={120} onChange={e=>setCheckpointName(e.target.value)} placeholder="North gate / Entry B"/></label>
            <label>Inspection instructions<input maxLength={300} value={checkpointInstructions} onChange={e=>setCheckpointInstructions(e.target.value)} placeholder="Check access log and report defects"/></label>
            <button className="patrol-primary" disabled={busy||!selectedRoute} type="submit">Issue checkpoint code <ArrowRight size={16}/></button>
            {oneTimeCode&&<div className="patrol-code-once"><small>ONE-TIME SITE LABEL CODE · KEEP SECURE</small>
              <div><strong>{oneTimeCode}</strong><button type="button" onClick={()=>void navigator.clipboard.writeText(oneTimeCode)}><Copy size={16}/> Copy</button></div>
              <p>This code will not be retrievable later. Place it only at the intended post. Supervisors may rotate it when no patrol is pending.</p>
            </div>}
          </form>
        </div>
        <div className="patrol-route-list">
          <h3>Configured patrol routes</h3>
          {!routes.length&&<div className="patrol-empty">No patrol routes yet. Add one for a security site.</div>}
          {routes.map(r=><article className="patrol-card" key={r.id}>
            <div className="patrol-card-head"><div><strong>{r.name}</strong><span>{r.code} · {r.site_name} · {r.branch_name}</span></div><span className="patrol-count">{r.checkpoints.length} points</span></div>
            {!r.checkpoints.length?<p className="patrol-subdued">Add checkpoints to activate this patrol route.</p>:
              <ol className="patrol-steps">{r.checkpoints.map(point=><li key={point.id}>
                <span className="patrol-step-no">{point.sequence}</span>
                <div><strong>{point.name}</strong><small>{point.instructions||"No additional instructions"}</small></div>
                <button type="button" disabled={busy} onClick={()=>void rotateCode(r.id,point.id)}>Rotate code</button>
              </li>)}</ol>}
          </article>)}
        </div>
      </div>:
      view==="monitor"&&canManage?<div className="patrol-main-grid">
        <form className="patrol-form" onSubmit={assign}>
          <h3><ClipboardCheck size={17}/> Schedule a patrol</h3>
          <label>Patrol route<select required value={assignRoute} onChange={e=>{setAssignRoute(e.target.value);setOfficerId("")}}>
            <option value="">Select route</option>{siteRoutes.filter(r=>r.checkpoints.length>0).map(r=><option key={r.id} value={r.id}>{r.name} · {r.site_name}</option>)}
          </select></label>
          <label>Assigned officer<select required value={officerId} onChange={e=>setOfficerId(e.target.value)}>
            <option value="">Select deployed officer</option>{routeOfficers.map(o=><option key={o.id} value={o.id}>{o.full_name}</option>)}
          </select></label>
          <p className="patrol-subdued">Officers need an active deployment at this route’s security site.</p>
          <label>Start date and time (Ghana)<input type="datetime-local" required value={starts} onChange={e=>setStarts(e.target.value)}/></label>
          <label>End date and time (Ghana)<input type="datetime-local" required value={ends} onChange={e=>setEnds(e.target.value)}/></label>
          <button type="submit" disabled={busy||!officerId} className="patrol-primary">Schedule patrol <ArrowRight size={16}/></button>
        </form>
        <div className="patrol-route-list">
          <h3>Branch patrol progress</h3>
          {!allRounds.length&&<div className="patrol-empty">No rounds are scheduled yet.</div>}
          {allRounds.map(round=><PatrolCard key={round.id} item={round} management/>)}
        </div>
      </div>:
      <div className="patrol-own-grid">
        {!ownRounds.length&&<div className="patrol-empty">No patrol rounds assigned to your account. Ask your branch supervisor to schedule a route.</div>}
        {visible.map(round=><div key={round.id}>
          <PatrolCard item={round}/>
          {round.status==="scheduled"&&<div className="patrol-actions">
            <button className="patrol-primary" type="button" disabled={busy||!validStart(round)} onClick={()=>void runAction(round,"start")}>
              Start patrol <ArrowRight size={16}/></button>
            {!validStart(round)&&<small>Available from 30 minutes before the scheduled start, until the scheduled end.</small>}
          </div>}
          {round.status==="in_progress"&&<div className="patrol-actions">
            {round.completed_count===round.total_count?<button className="patrol-primary" disabled={busy||round.total_count===0} onClick={()=>void runAction(round,"finish")}>
              Finish patrol <CheckCircle2 size={17}/></button>:
            <div className="patrol-verification">
              <button className="patrol-checkpoint-toggle" onClick={()=>{setExpanded(expanded===round.id?null:round.id);setCheckpointCode("");setObservation("");setAttention(false)}}>
                {expanded===round.id?"Close checkpoint entry":"Record next checkpoint"} <ArrowRight size={16}/></button>
              {expanded===round.id&&(()=>{
                const cp=round.checkpoints.find(c=>!c.recorded_at);
                if(!cp)return null;
                return <form onSubmit={e=>void verify(e,round,cp)} className="patrol-verify-form">
                  <strong><MapPin size={17}/> Point {cp.sequence}: {cp.name}</strong>
                  <p>{cp.instructions||"Inspect this checkpoint and enter its posted code."}</p>
                  <label>Code printed at site<input required minLength={12} maxLength={12} autoComplete="off" spellCheck={false}
                    value={checkpointCode} onChange={e=>setCheckpointCode(e.target.value.toUpperCase())} placeholder="12-character site code"/></label>
                  <label>Observation (optional)<textarea maxLength={500} value={observation} onChange={e=>setObservation(e.target.value)} rows={2} placeholder="Note a condition requiring follow-up"/></label>
                  <label className="patrol-attention-label"><input type="checkbox" checked={attention} onChange={e=>setAttention(e.target.checked)}/> <Flag size={16}/> Supervisor attention required</label>
                  <button type="submit" className="patrol-primary" disabled={busy||checkpointCode.length!==12}>
                    Verify code and record visit <Check size={17}/></button>
                </form>
              })()}
            </div>}
          </div>}
          {round.status==="completed"&&<div className="patrol-finished"><CheckCircle2 size={16}/> Completed {moment(round.finished_at)} — {round.has_exception?"Exceptions flagged for review":"No exceptions recorded"}</div>}
        </div>)}
      </div>}
  </div>;
}

function PatrolCard({item,management=false}:{item:PatrolRound;management?:boolean}){
  return <article className="patrol-card">
    <div className="patrol-card-head"><div><strong>{item.route_name}</strong><span>{item.site_name}{management?" · "+item.officer_name:""}</span></div>
      <span className={`patrol-status ${item.status}`}>{label(item.status)}</span></div>
    <div className="patrol-date-row"><span><Clock3 size={14}/>{moment(item.scheduled_start)}</span><span>to {moment(item.scheduled_end)}</span></div>
    <div className="patrol-progress"><div style={{width:`${item.total_count?Math.round(item.completed_count/item.total_count*100):0}%`}}/></div>
    <div className="patrol-progress-label"><span>{item.completed_count} of {item.total_count} checkpoints recorded</span>
      {item.has_exception&&<span className="patrol-exception"><Flag size={13}/> Attention needed</span>}</div>
    {item.checkpoints.length>0&&<ol className="patrol-check-list">
      {item.checkpoints.map(point=><li key={point.id}>
        {point.recorded_at?<CheckCircle2 size={15} className="patrol-visited"/>:<span className="patrol-unvisited"/>}
        <span>{point.sequence}. {point.name}</span>
        <small>{point.recorded_at?moment(point.recorded_at):"Pending"}</small>
        {point.needs_attention&&<Flag size={14} className="patrol-flag"/>}
        {point.needs_attention&&point.note&&<small className="patrol-exception-note">Reported: {point.note}</small>}
      </li>)}
    </ol>}
  </article>;
}
