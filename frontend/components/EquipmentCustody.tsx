"use client";

import {useCallback,useEffect,useRef,useState} from "react";
import {PackageCheck,RefreshCw} from "lucide-react";
import {useConfirmAction} from "./ConfirmationProvider";
type Condition="good"|"worn"|"faulty"|"missing";
const conditions:Condition[]=["good","worn","faulty","missing"];
type Item={id:number;tag:string;name:string;site_name:string;condition:Condition;custodian_name:string;revision:number;quarantined:boolean;retired:boolean};
type Site={id:number;name:string;branch_id:number};
type Guard={id:number;name:string;branch_id:number};
type Register={results:Item[];sites:Site[];guards:Guard[];can_register:boolean;total:number;page:number;page_size:number};
type RecordRow={id:number;tag:string;name:string;state:string;expected_condition:Condition;declared_condition:Condition;observed_condition:string;request_note:string;receiver_note:string;review_note:string;can_receive:boolean;can_review:boolean};
type Reconciliations={results:RecordRow[];candidates:Item[]};
async function api<T>(path:string,body?:object):Promise<T>{
  const csrf=decodeURIComponent((document.cookie.match(/(?:^|; )csrftoken=([^;]*)/)||[])[1]||"");
  const r=await fetch("/api/v1/"+path,{credentials:"same-origin",cache:"no-store",...(body?{method:"POST",headers:{"Content-Type":"application/json","X-CSRFToken":csrf},body:JSON.stringify(body)}:{})});
  const data=await r.json();
  if(!r.ok)throw new Error(typeof data.detail==="string"?data.detail:Object.entries(data).map(([k,v])=>k+": "+String(v)).join(" · ")||"Request failed.");
  return data as T;
}
const status=(v:string)=>v.replaceAll("_"," ");
function ConditionInput({value,onChange}:{value:Condition;onChange:(v:Condition)=>void}){
  return <select value={value} onChange={e=>onChange(e.target.value as Condition)}>{conditions.map(x=><option value={x} key={x}>{x}</option>)}</select>;
}
export default function EquipmentRegister({organisation,branch}:{organisation:number|null;branch:number|null}){
  const [open,setOpen]=useState(false),[data,setData]=useState<Register|null>(null),[error,setError]=useState(""),[busy,setBusy]=useState(false);
  const [site,setSite]=useState(""),[guard,setGuard]=useState(""),[tag,setTag]=useState(""),[name,setName]=useState(""),[condition,setCondition]=useState<Condition>("good"),[note,setNote]=useState("");
  const [search,setSearch]=useState(""),[state,setState]=useState("all"),[page,setPage]=useState(1),[expanded,setExpanded]=useState<number|null>(null);
  const version=useRef(0);
  const confirm=useConfirmAction();
  const refresh=useCallback(async()=>{
    const token=++version.current;
    const q=new URLSearchParams();if(organisation!==null)q.set("organisation",String(organisation));if(branch!==null)q.set("branch",String(branch));
    q.set("q",search);q.set("state",state);q.set("page",String(page));
    try{const result=await api<Register>("equipment/register/?"+q);if(token===version.current){setData(result);setError("");}}
    catch(e){if(token===version.current){setData(null);setError(String(e));}}
  },[organisation,branch,search,state,page]);
  useEffect(()=>{if(open)void refresh();return()=>{version.current++;};},[open,refresh]);
  async function register(e:React.FormEvent){
    e.preventDefault();if(busy||!site||!guard||note.trim().length<10)return;
    if(!(await confirm({title:"Register equipment baseline",description:"Record this item and initial custodian against the existing physical register. This is a manual baseline, not verified physical transfer.",confirmLabel:"Register item",tone:"caution"})))return;
    setBusy(true);try{
      await api("equipment/register/",{site:Number(site),custodian:Number(guard),tag,name,condition,note});
      setTag("");setName("");setNote("");await refresh();
    }catch(e){setError(String(e));}finally{setBusy(false);}
  }
  const selected=data?.sites.find(x=>String(x.id)===site);
  return <section className="handover-start panel" aria-label="Tagged equipment register">
    <div className="handover-section-head"><div><h3><PackageCheck size={18}/> Tagged equipment register</h3><p>Recorded site inventory and custodians.</p></div>
      <button type="button" className="secondary" aria-expanded={open} onClick={()=>setOpen(!open)}>{open?"Hide register":"Open register"}</button></div>
    {open&&<><div className="handover-form-grid"><label>Search equipment<input value={search} maxLength={100} placeholder="Tag, item, site or officer" onChange={e=>{setSearch(e.target.value);setPage(1);setExpanded(null);}}/></label><label>Inventory status<select value={state} onChange={e=>{setState(e.target.value);setPage(1);setExpanded(null);}}><option value="all">All equipment</option><option value="active">Available</option><option value="quarantined">Quarantined</option><option value="retired">Retired</option></select></label></div><button type="button" className="secondary" onClick={()=>void refresh()}><RefreshCw size={15}/> Refresh</button>
      {error&&<p className="handover-alert" role="alert">{error}</p>}
      {!data&&!error&&<p role="status">Loading equipment…</p>}
      {data&&<><p>{data.total} matching items · Page {data.page}</p>
        <div className="command-inbox-list">{data.results.map(i=><article key={i.id}><div><strong>{i.tag} · {i.name}</strong><p>{i.site_name} · {i.custodian_name}</p><small>Recorded condition: {i.condition} · Revision {i.revision}</small></div><div><span>{i.retired?"Retired":i.quarantined?"Quarantined":"Registered"}</span><button type="button" className="secondary" aria-expanded={expanded===i.id} onClick={()=>setExpanded(expanded===i.id?null:i.id)}>{expanded===i.id?"Close details":"History & recovery"}</button></div></article>)}</div>
        {expanded!==null&&data.results.some(i=>i.id===expanded)&&<RecoveryPanel key={expanded} itemId={expanded} onChanged={()=>void refresh()}/>}
        <div className="handover-pagination"><button type="button" className="secondary" disabled={page<=1} onClick={()=>{setPage(x=>x-1);setExpanded(null);}}>Previous</button><button type="button" className="secondary" disabled={data.page*data.page_size>=data.total} onClick={()=>{setPage(x=>x+1);setExpanded(null);}}>Next</button></div>
        {data.can_register&&<form className="handover-form" onSubmit={e=>void register(e)}>
          <div className="handover-form-grid">
            <label>Security site<select required value={site} onChange={e=>{setSite(e.target.value);setGuard("");}}><option value="">Choose site</option>{data.sites.map(s=><option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
            <label>Initial recorded custodian<select required value={guard} onChange={e=>setGuard(e.target.value)}><option value="">Choose officer</option>{data.guards.filter(g=>selected&&g.branch_id===selected.branch_id).map(g=><option key={g.id} value={g.id}>{g.name}</option>)}</select></label>
            <label>Unique equipment tag<input required minLength={2} maxLength={60} value={tag} onChange={e=>setTag(e.target.value)}/></label>
            <label>Equipment name<input required minLength={2} maxLength={100} value={name} onChange={e=>setName(e.target.value)}/></label>
            <label>Recorded condition<ConditionInput value={condition} onChange={setCondition}/></label>
            <label>Baseline explanation<input required minLength={10} maxLength={700} value={note} onChange={e=>setNote(e.target.value)}/></label>
          </div><button className="primary" disabled={busy||!site||!guard||note.trim().length<10} type="submit">Register tagged equipment</button>
        </form>}
      </>}
    </>}
  </section>;
}
export function EquipmentReconciliationPanel({handoverId}:{handoverId:number}){
  const [open,setOpen]=useState(false),[data,setData]=useState<Reconciliations|null>(null),[error,setError]=useState(""),[busy,setBusy]=useState(false);
  const [item,setItem]=useState(""),[condition,setCondition]=useState<Condition>("good"),[note,setNote]=useState("");
  const [selected,setSelected]=useState<{id:number;action:"receive"|"approve"|"reject"}|null>(null);
  const confirm=useConfirmAction();
  const path="shift-handovers/"+handoverId+"/equipment/";
  async function refresh(){try{setData(await api<Reconciliations>(path));setError("");}catch(e){setData(null);setError(String(e));}}
  async function submit(e:React.FormEvent){
    e.preventDefault();if(busy||note.trim().length<10||(!selected&&!item))return;
    if(!(await confirm({title:selected?"Record equipment decision":"Propose tagged equipment transfer",description:"This is a manual report. Only independent approval of matching usable equipment on an approved handover transfers recorded custody. Discrepancies are quarantined.",confirmLabel:"Record",tone:"caution"})))return;
    setBusy(true);try{
      if(selected)await api("equipment/reconciliations/"+selected.id+"/action/",{action:selected.action,condition,note});
      else await api(path,{equipment:Number(item),condition,note});
      setSelected(null);setItem("");setNote("");await refresh();
    }catch(e){setError(String(e));}finally{setBusy(false);}
  }
  return <div className="handover-audit">
    <button type="button" className="secondary" aria-expanded={open} onClick={()=>{setOpen(!open);if(!open)void refresh();}}>Tagged equipment reconciliation</button>
    {open&&<div className="handover-escalation-content">
      {error&&<p className="handover-alert" role="alert">{error}</p>}
      {!data&&!error&&<p role="status">Loading equipment records…</p>}
      {data&&<><p>Independent reconciliation does not change attendance or prove physical transfer.</p>
        {data.results.map(r=><article className="handover-review-note" key={r.id}><strong>{r.tag} · {r.name} · {status(r.state)}</strong>
          <p>Inventory: {r.expected_condition} · Outgoing: {r.declared_condition} · Incoming: {r.observed_condition||"awaiting report"}</p>
          <p>{r.request_note}{r.receiver_note?" · "+r.receiver_note:""}{r.review_note?" · "+r.review_note:""}</p>
          {r.can_receive&&<button type="button" className="secondary" disabled={busy} onClick={()=>{setSelected({id:r.id,action:"receive"});setNote("");}}>Report received condition</button>}
          {r.can_review&&<><button type="button" className="secondary" disabled={busy||r.state!=="pending_review"} onClick={()=>{setSelected({id:r.id,action:"approve"});setNote("");}}>Approve reconciliation</button><button type="button" className="secondary" disabled={busy} onClick={()=>{setSelected({id:r.id,action:"reject"});setNote("");}}>Reject</button></>}
        </article>)}
        {!data.results.length&&!data.candidates.length&&<p>No tagged equipment records or eligible items.</p>}
        {(selected||data.candidates.length>0)&&<form className="handover-decision" onSubmit={e=>void submit(e)}>
          {selected?<strong>{status(selected.action)} reconciliation #{selected.id}</strong>:<label>Registered equipment<select required value={item} onChange={e=>setItem(e.target.value)}><option value="">Choose item</option>{data.candidates.map(i=><option key={i.id} value={i.id}>{i.tag} — {i.name}</option>)}</select></label>}
          {(!selected||selected.action==="receive")&&<label>Reported condition<ConditionInput value={condition} onChange={setCondition}/></label>}
          <label>Written explanation<textarea required minLength={10} maxLength={700} value={note} onChange={e=>setNote(e.target.value)}/></label>
          <button type="submit" className="primary" disabled={busy||note.trim().length<10||(!selected&&!item)}>Record {selected?selected.action:"request"}</button>
          {selected&&<button type="button" className="secondary" onClick={()=>{setSelected(null);setNote("");}}>Cancel</button>}
        </form>}
      </>}
    </div>}
  </div>;
}

type Recovery={id:number;kind:string;state:string;note:string;expected_condition:string;resulting_condition:string;replacement_tag:string;replacement_id:number|null;requested_at:string;requested_by:string;reviewed_by:string|null;reviewed_at:string|null;review_note:string;can_review:boolean};
type History={item:Item;page:number;page_size:number;transfer_total:number;recovery_total:number;baseline:{occurred_at:string;action:string;changes:{note?:string;previous_equipment_id?:number}}[];transfers:{id:number;handover:number;state:string;from_holder:string;to_holder:string;expected_condition:string;declared_condition:string;observed_condition:string;requested_at:string;request_note:string;receiver_note:string;review_note:string}[];recoveries:Recovery[]};
const date=(s:string)=>new Date(s).toLocaleString("en-GH",{timeZone:"Africa/Accra"});
function RecoveryPanel({itemId,onChanged}:{itemId:number;onChanged:()=>void}){
  const [history,setHistory]=useState<History|null>(null),[canRequest,setCanRequest]=useState(false),[pending,setPending]=useState<Recovery[]>([]),[error,setError]=useState(""),[busy,setBusy]=useState(false),[page,setPage]=useState(1);
  const [kind,setKind]=useState("repaired"),[condition,setCondition]=useState<"good"|"worn">("good"),[tag,setTag]=useState(""),[name,setName]=useState(""),[note,setNote]=useState(""),[selected,setSelected]=useState<number|null>(null);
  const confirm=useConfirmAction();const version=useRef(0),lock=useRef(false);
  const refresh=useCallback(async()=>{
    const token=++version.current;
    try{const [h,r]=await Promise.all([api<History>("equipment/"+itemId+"/history/?page="+page),api<{can_request:boolean;results:Recovery[]}>("equipment/"+itemId+"/recoveries/")]);
      if(token===version.current){setHistory(h);setCanRequest(r.can_request);setPending(r.results.filter(x=>x.state==="pending"));setError("");}}
    catch(e){if(token===version.current){setHistory(null);setCanRequest(false);setPending([]);setError(String(e));}}
  },[itemId,page]);
  useEffect(()=>{void refresh();return()=>{version.current++;};},[refresh]);
  async function save(action?:"approve"|"reject"){
    if(lock.current||busy||note.trim().length<10||(action&&selected===null))return;
    lock.current=true;
    try{
      if(!(await confirm({title:action?"Review equipment recovery":"Request equipment recovery",description:"Record the inspection or replacement report. Approval must come from a different authorized manager; original custody and audit records are retained.",confirmLabel:action?"Record "+action:"Submit request",tone:"caution"})))return;
      setBusy(true);
      if(action)await api("equipment/recoveries/"+selected+"/review/",{action,note});
      else await api("equipment/"+itemId+"/recoveries/",{kind,condition,note,replacement_tag:tag,replacement_name:name});
      setNote("");setSelected(null);setTag("");setName("");await refresh();onChanged();
    }catch(e){setError(String(e));}finally{setBusy(false);lock.current=false;}
  }
  return <section className="handover-review-note" aria-label="Equipment custody history and recovery">
    <h4>Custody history & recovery {history?"· "+history.item.tag:""}</h4>
    {error&&<p className="handover-alert" role="alert">{error}</p>}
    {!history&&!error&&<p role="status">Loading history…</p>}
    {history&&<>
      <p>{history.item.retired?"Retired":history.item.quarantined?"Quarantined":"Registered"} · {history.item.custodian_name} · Revision {history.item.revision}</p>
      {history.baseline.map((b,i)=><p key={i}><strong>{date(b.occurred_at)} · {status(b.action)}</strong> {b.changes.note}{b.changes.previous_equipment_id?" · Replaces equipment #"+b.changes.previous_equipment_id:""}</p>)}
      <h5>Transfer reports ({history.transfer_total})</h5>
      {history.transfers.map(x=><article key={x.id} className="handover-review-note"><strong>{status(x.state)} · Handover #{x.handover}</strong><p>{date(x.requested_at)} · {x.from_holder} → {x.to_holder}</p><p>Inventory {x.expected_condition} · Declared {x.declared_condition} · Received {x.observed_condition||"pending"}</p><p>{x.request_note} {x.receiver_note} {x.review_note}</p></article>)}
      <h5>Recovery decisions ({history.recovery_total})</h5>
      {history.recoveries.map(x=><article key={x.id} className="handover-review-note"><strong>{status(x.kind)} · {status(x.state)}</strong><p>{date(x.requested_at)} · {x.requested_by} · {x.expected_condition} → {x.resulting_condition}</p><p>{x.note} {x.review_note}</p>{x.reviewed_by&&<p>Reviewed by {x.reviewed_by}{x.reviewed_at?" · "+date(x.reviewed_at):""}</p>}{x.replacement_id&&<p>New tag {x.replacement_tag} · Equipment #{x.replacement_id}</p>}</article>)}
      <div className="handover-pagination"><button type="button" className="secondary" disabled={page<=1} onClick={()=>setPage(x=>x-1)}>Previous history</button><button type="button" className="secondary" disabled={page*history.page_size>=Math.max(history.transfer_total,history.recovery_total)} onClick={()=>setPage(x=>x+1)}>Next history</button></div>
      {pending.map(x=><div key={x.id}><p>Pending {status(x.kind)} · {x.note}</p>{x.can_review&&<button type="button" className="secondary" onClick={()=>{setSelected(x.id);setNote("");}}>Review request</button>}</div>)}
      {(canRequest||selected!==null)&&<form className="handover-decision" onSubmit={e=>{e.preventDefault();if(selected===null)void save();}}>
        {selected===null?<><label>Recovery type<select value={kind} onChange={e=>setKind(e.target.value)}><option value="repaired">Repair completed</option><option value="found">Recovered after loss/dispute</option><option value="replaced">Replacement item</option></select></label><label>Reported usable condition<select value={condition} onChange={e=>setCondition(e.target.value as "good"|"worn")}><option value="good">Good</option><option value="worn">Worn</option></select></label>{kind==="replaced"&&<div className="handover-form-grid"><label>New unique tag<input required minLength={2} maxLength={60} value={tag} onChange={e=>setTag(e.target.value)}/></label><label>Replacement name<input required minLength={2} maxLength={100} value={name} onChange={e=>setName(e.target.value)}/></label></div>}</>:<strong>Independent review of request #{selected}</strong>}
        <label>Inspection or decision explanation<textarea required minLength={10} maxLength={700} value={note} onChange={e=>setNote(e.target.value)}/></label>
        {selected===null?<button type="submit" className="primary" disabled={busy||note.trim().length<10||(kind==="replaced"&&(tag.trim().length<2||name.trim().length<2))}>Request recovery</button>:<div><button type="button" className="secondary" disabled={busy} onClick={()=>{setSelected(null);setNote("");}}>Cancel</button><button type="button" className="secondary" disabled={busy||note.trim().length<10} onClick={()=>void save("reject")}>Reject</button><button type="button" className="primary" disabled={busy||note.trim().length<10} onClick={()=>void save("approve")}>Approve recovery</button></div>}
      </form>}
      <small>Records document reported checks only. No proof of physical custody, repair certification or automatic purchase.</small>
    </>}
  </section>;
}
