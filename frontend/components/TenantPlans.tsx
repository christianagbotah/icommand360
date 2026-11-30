"use client";
import {useEffect,useRef,useState} from "react";
import {useConfirmAction} from "./ConfirmationProvider";
import {formatMoney} from "../lib/ghanaFormat";
type Plan={id:number;plan_code:string;mode:string;interval:string;amount:string;currency:string;duration_days:number;branch_limit:number;employee_limit:number;account_limit:number;state:string;effective_on:string|null;expires_on:string|null;reason?:string;review_note?:string;can_review:boolean};
type Usage={used:number;limit:number|null;remaining?:number;state:string};
type Onboarding={synthetic:boolean;production_approved:boolean;notice:string;items:{code:string;label:string;state:"configured"|"missing"|"external_review";detail:string}[]};
type Result={onboarding?:Onboarding;current:Plan|null;term_status:string;usage:Record<string,Usage>;results:Plan[];total:number;can_manage:boolean;provisioning_limits_enabled?:boolean;notice:string};
const root="/api/v1/tenant-plans/";
class ApiError extends Error{constructor(message:string,public status:number){super(message);}}
async function api<T>(url:string,body?:object):Promise<T>{
 const token=decodeURIComponent((document.cookie.match(/(?:^|; )csrftoken=([^;]*)/)||[])[1]||"");
 const r=await fetch(url,{cache:"no-store",credentials:"same-origin",...(body?{method:"POST",headers:{"Content-Type":"application/json","X-CSRFToken":token},body:JSON.stringify(body)}:{})});
 const data=await r.json();if(!r.ok)throw new ApiError(typeof data.detail==="string"?data.detail:Object.entries(data).map(([k,v])=>k+": "+String(v)).join(" · "),r.status);return data as T;
}
const initial={plan_code:"",mode:"trial",interval:"none",amount:"0.00",duration_days:"30",branch_limit:"",employee_limit:"",account_limit:"",reason:""};
export default function TenantPlans({orgId}:{orgId:number}){
 const confirm=useConfirmAction();
 const [data,setData]=useState<Result|null>(null),[page,setPage]=useState(1),[revision,setRevision]=useState(0),[draft,setDraft]=useState(initial),[selected,setSelected]=useState<number|null>(null),[note,setNote]=useState(""),[busy,setBusy]=useState(false),[error,setError]=useState(""),[notice,setNotice]=useState("");
 const generation=useRef(0),lock=useRef(false),retry=useRef<{key:string;body:string}|null>(null);
 useEffect(()=>{const v=++generation.current;setData(null);setError("");setSelected(null);
 api<Result>(root+"?"+new URLSearchParams({organisation:String(orgId),page:String(page)})).then(d=>{if(v===generation.current)setData(d);}).catch(e=>{if(v===generation.current)setError(e instanceof Error?e.message:"Unable to load plan.");});
 return()=>{generation.current++;};},[orgId,page,revision]);
 const set=(key:keyof typeof initial,value:string)=>setDraft(old=>({...old,[key]:value}));
 async function submit(action?:"approve"|"reject"){
   if(lock.current||!data)return;lock.current=true;setBusy(true);setError("");setNotice("");
   const v=generation.current;
   try{
     if(!(await confirm({title:action?"Record independent commercial terms decision":"Propose tenant plan terms",description:"This records internal commercial terms only. No charge, subscription invoice or existing-service suspension will occur. If provisioning controls are enabled, the approved terms affect new admission.",confirmLabel:"Record terms decision",tone:"caution"}))||v!==generation.current)return;
     if(action){if(selected===null||note.trim().length<10)return;await api(root+selected+"/decision/",{action,note});}
     else{
       const payload={...draft,organisation:orgId,expected_previous:data.current?.id??null,duration_days:Number(draft.duration_days),branch_limit:Number(draft.branch_limit),employee_limit:Number(draft.employee_limit),account_limit:Number(draft.account_limit)};
       const body=JSON.stringify(payload);if(retry.current&&retry.current.body!==body)throw new Error("Retry the unchanged proposal before editing.");
       const key=retry.current?.key??crypto.randomUUID();retry.current={key,body};
       await api(root,{...payload,submission_id:key});retry.current=null;
     }
     if(v!==generation.current)return;
     if(!action)setDraft(initial);setNote("");setNotice(action?"Terms decision recorded. No charge or existing-service suspension.":"Proposal sent for independent platform review.");setRevision(x=>x+1);
   }catch(e){if(!action&&e instanceof ApiError&&[400,401,403,404,409].includes(e.status))retry.current=null;if(v===generation.current)setError(e instanceof Error?e.message:"Request failed.");}
   finally{lock.current=false;setBusy(false);}
 }
 const locked=busy||!!retry.current;
 return <div className="handover-studio"><section className="handover-start panel"><div className="handover-section-head"><div><h3>Company plan & usage</h3><p>Approved commercial terms, independent review and company capacity</p></div><button type="button" className="secondary" disabled={busy} onClick={()=>setRevision(x=>x+1)}>Refresh terms</button></div>
 <p className="handover-empty">No payment is collected. {data?.provisioning_limits_enabled?"New provisioning limits apply to reviewed admission routes; existing operational access is not automatically suspended.":"Expiry and capacity are advisory; operational access is not automatically suspended."}</p>{error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}
 {!data&&!error&&<p role="status">Loading plan…</p>}
 {data&&<><div className="handover-briefing"><strong>{data.current?.plan_code??"No approved plan"} · {data.term_status.replaceAll("_"," ")}</strong><p>{data.notice}</p>{data.current&&<p>{data.current.mode} · {formatMoney(data.current.amount,data.current.currency)} {data.current.interval==="none"?"":"/ "+data.current.interval} · {data.current.effective_on} to {data.current.expires_on} (exclusive)</p>}</div>
 <div className="handover-filters">{Object.entries(data.usage).map(([key,u])=><div className="handover-review-note" key={key}><strong>{key.charAt(0).toUpperCase()+key.slice(1)}</strong><p>{u.used.toLocaleString("en-GH")} / {u.limit===null?"Not set":u.limit.toLocaleString("en-GH")}</p><small>{u.state.replaceAll("_"," ")}</small></div>)}</div>
 {data.onboarding&&<section aria-label="Customer onboarding checklist" className="handover-start"><h3>Customer onboarding checklist</h3><p>{data.onboarding.notice}</p>{data.onboarding.synthetic&&<p role="status">Synthetic demonstration company — not eligible for production onboarding.</p>}<p>{data.onboarding.items.filter(x=>x.state==="configured").length} of {data.onboarding.items.filter(x=>x.state!=="external_review").length} configuration checks recorded. External approvals remain separate.</p><div className="handover-form-grid">{data.onboarding.items.map(x=><article className="handover-review-note" key={x.code}><strong>{x.label}</strong><p>{x.state==="configured"?"Configured":x.state==="missing"?"Setup required":"Independent review required"}</p><small>{x.detail}</small></article>)}</div></section>}
 {data.can_manage&&<form className="handover-form-grid" onSubmit={e=>{e.preventDefault();void submit();}}><label>Plan code<input required pattern="[a-z0-9](?:[a-z0-9]|-){1,31}" maxLength={32} value={draft.plan_code} disabled={locked} onChange={e=>set("plan_code",e.target.value)}/></label><label>Term type<select value={draft.mode} disabled={locked} onChange={e=>setDraft(v=>({...v,mode:e.target.value,interval:e.target.value==="trial"?"none":"monthly",amount:e.target.value==="trial"?"0.00":"",duration_days:"30"}))}><option value="trial">Free trial</option><option value="subscription">Subscription proposal</option></select></label>
 <label>Billing interval<select disabled={locked||draft.mode==="trial"} value={draft.interval} onChange={e=>set("interval",e.target.value)}><option value="none">None</option><option value="monthly">Monthly</option><option value="annual">Annual</option></select></label><label>Term amount (₵)<input required inputMode="decimal" pattern="[0-9]+([.][0-9]{1,2})?" disabled={locked||draft.mode==="trial"} value={draft.amount} onChange={e=>set("amount",e.target.value)}/></label>
 {([["duration_days","Duration (days)",draft.mode==="trial"?90:366],["branch_limit","Branch limit",1000],["employee_limit","Employee limit",100000],["account_limit","Account limit",100000]] as const).map(([key,label,max])=><label key={key}>{label}<input type="number" required min={1} max={max} step={1} disabled={locked} value={draft[key]} onChange={e=>set(key,e.target.value)}/></label>)}
 <label>Commercial approval rationale<textarea required minLength={10} maxLength={700} disabled={locked} value={draft.reason} onChange={e=>set("reason",e.target.value)}/></label><button type="submit" className="primary" disabled={busy}>{retry.current?"Retry unchanged terms":"Submit for independent review"}</button></form>}</>}
 </section>{data&&<section className="handover-start panel"><h3>Terms history</h3><p>{data.total} records</p>{data.results.map(item=><article className="handover-case" key={item.id}><div className="handover-case-top"><strong>{item.plan_code} · {item.mode}</strong><span className="handover-state">{item.state}</span></div><p>{formatMoney(item.amount,item.currency)} · {item.interval} · {item.duration_days} days</p><p>Branches {item.branch_limit} · Employees {item.employee_limit} · Accounts {item.account_limit}</p>{item.reason&&<p>{item.reason}</p>}{item.review_note&&<p>Decision: {item.review_note}</p>}{item.can_review&&<button className="secondary" type="button" disabled={busy} onClick={()=>{setSelected(item.id);setNote("");}}>Review terms #{item.id}</button>}{selected===item.id&&<div className="handover-decision"><label>Independent rationale<textarea value={note} maxLength={700} disabled={busy} onChange={e=>setNote(e.target.value)}/></label><div><button type="button" className="secondary" disabled={busy||note.trim().length<10} onClick={()=>void submit("reject")}>Reject</button><button type="button" className="primary" disabled={busy||note.trim().length<10} onClick={()=>void submit("approve")}>Approve terms</button></div></div>}</article>)}
 <div className="handover-pagination"><span>Page {page}</span><div><button type="button" className="secondary" disabled={busy||page<=1} onClick={()=>setPage(x=>x-1)}>Previous</button><button type="button" className="secondary" disabled={busy||page*25>=data.total} onClick={()=>setPage(x=>x+1)}>Next</button></div></div></section>}</div>;
}
