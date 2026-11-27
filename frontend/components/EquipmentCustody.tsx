"use client";

import {useCallback,useEffect,useState} from "react";
import {PackageCheck,RefreshCw} from "lucide-react";
import {useConfirmAction} from "./ConfirmationProvider";
type Condition="good"|"worn"|"faulty"|"missing";
const conditions:Condition[]=["good","worn","faulty","missing"];
type Item={id:number;tag:string;name:string;site_name:string;condition:Condition;custodian_name:string;revision:number;quarantined:boolean};
type Site={id:number;name:string;branch_id:number};
type Guard={id:number;name:string;branch_id:number};
type Register={results:Item[];sites:Site[];guards:Guard[];can_register:boolean;total:number};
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
  const confirm=useConfirmAction();
  const refresh=useCallback(async()=>{
    const q=new URLSearchParams();if(organisation!==null)q.set("organisation",String(organisation));if(branch!==null)q.set("branch",String(branch));
    try{setData(await api<Register>("equipment/register/?"+q));setError("");}
    catch(e){setData(null);setError(String(e));}
  },[organisation,branch]);
  useEffect(()=>{if(open)void refresh();},[open,refresh]);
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
    {open&&<><button type="button" className="secondary" onClick={()=>void refresh()}><RefreshCw size={15}/> Refresh</button>
      {error&&<p className="handover-alert" role="alert">{error}</p>}
      {!data&&!error&&<p role="status">Loading equipment…</p>}
      {data&&<><p>{data.total} registered items {data.total>200?"· first 200 shown":""}</p>
        <div className="command-inbox-list">{data.results.map(i=><article key={i.id}><div><strong>{i.tag} · {i.name}</strong><p>{i.site_name} · {i.custodian_name}</p><small>Recorded condition: {i.condition} · Revision {i.revision}</small></div><span>{i.quarantined?"Quarantined":"Registered"}</span></article>)}</div>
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
