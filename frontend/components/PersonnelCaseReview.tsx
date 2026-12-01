"use client";
import {useEffect,useRef,useState} from "react";
import {useConfirmAction} from "./ConfirmationProvider";
type Row={id:number;employee_name:string;branch:string;reference:string;category:string;referred_on:string;state:string;disposition:string;can_review:boolean;can_acknowledge:boolean};
type Data={results:Row[];total:number;staff:{id:number;name:string;branch:string}[];notice:string};
const url="/api/v1/workforce/personnel-cases/";
const blank={employee:"",reference:"",category:"other",referred_on:""};
class ApiError extends Error{constructor(message:string,public status:number){super(message);}}
async function api<T>(path:string,body?:object):Promise<T>{
 const csrf=decodeURIComponent((document.cookie.match(/(?:^|; )csrftoken=([^;]*)/)||[])[1]||"");
 const r=await fetch(path,{credentials:"same-origin",cache:"no-store",...(body?{method:"POST",headers:{"Content-Type":"application/json","X-CSRFToken":csrf},body:JSON.stringify(body)}:{})});
 const d=await r.json();if(!r.ok)throw new ApiError(typeof d.detail==="string"?d.detail:Object.entries(d).map(([k,v])=>k+": "+String(v)).join(" · "),r.status);return d;
}
export default function PersonnelCaseReview({orgId,branchId}:{orgId:number;branchId:number|null}){
 const [open,setOpen]=useState(false),[data,setData]=useState<Data|null>(null),[draft,setDraft]=useState(blank),[page,setPage]=useState(1),[filter,setFilter]=useState("all"),[search,setSearch]=useState(""),[staffSearch,setStaffSearch]=useState(""),[selected,setSelected]=useState<number|null>(null),[reason,setReason]=useState("incomplete"),[busy,setBusy]=useState(false),[error,setError]=useState(""),[reload,setReload]=useState(0);
 const seq=useRef(0),lock=useRef(false),retry=useRef<{payload:string;key:string}|null>(null),confirm=useConfirmAction();
 const scope=new URLSearchParams({organisation:String(orgId),...(branchId===null?{}:{branch:String(branchId)})}).toString();
 useEffect(()=>{const n=++seq.current;setData(null);setSelected(null);setError("");if(!open)return;
 api<Data>(url+"?"+scope+"&"+new URLSearchParams({page:String(page),state:filter,search,staff_search:staffSearch})).then(x=>{if(n===seq.current)setData(x);}).catch(e=>{if(n===seq.current)setError(String(e));});return()=>{seq.current++;};},[open,scope,page,filter,search,staffSearch,reload]);
 async function submit(action?:"acknowledge"|"return"){
   if(lock.current||!data)return;lock.current=true;const n=seq.current;setError("");
   try{
     if(!(await confirm({title:action?"Record referral review":"Record restricted personnel referral",description:data.notice,confirmLabel:"Record",tone:"caution"}))||n!==seq.current)return;
     setBusy(true);
     if(action){if(selected===null)return;await api(url+selected+"/review/",{action,disposition:action==="acknowledge"?"independent_process_required":reason});}
     else{const body={...draft,employee:Number(draft.employee)},payload=JSON.stringify(body);
       if(retry.current&&retry.current.payload!==payload)throw new Error("Retry unchanged referral or refresh the register.");
       const key=retry.current?.key??crypto.randomUUID();retry.current={payload,key};
       await api(url,{...body,submission_id:key});retry.current=null;setDraft(blank);}
     if(n===seq.current){setSelected(null);setReload(x=>x+1);}
   }catch(e){if(!action&&e instanceof ApiError&&[400,401,403,404,409].includes(e.status))retry.current=null;if(n===seq.current)setError(String(e));}finally{lock.current=false;setBusy(false);}
 }
 const field=(key:keyof typeof blank,value:string)=>setDraft(old=>({...old,[key]:value}));
 const frozen=busy||!!retry.current;
 return <section className="handover-start panel" aria-label="Restricted personnel case register"><h4>Personnel referrals and review</h4><p>Internal HR case routing only. No finding of misconduct or employment action.</p><button type="button" className="secondary" disabled={busy} onClick={()=>setOpen(v=>!v)}>{open?"Close personnel register":"Open personnel register"}</button>
 {open&&<><div className="handover-form-grid"><label>Search referral reference<input maxLength={100} disabled={frozen} value={search} onChange={e=>{setSearch(e.target.value);setPage(1);}}/></label><label>Referral status<select value={filter} disabled={busy} onChange={e=>{setFilter(e.target.value);setPage(1);}}>{["all","pending","acknowledged","returned"].map(x=><option key={x}>{x}</option>)}</select></label><label>Find employee for referral<input maxLength={100} disabled={frozen} value={staffSearch} onChange={e=>{setStaffSearch(e.target.value);field("employee","");}}/></label><button type="button" className="secondary" disabled={busy} onClick={()=>{retry.current=null;setReload(x=>x+1);}}>Refresh personnel register</button></div>
 {error&&<p role="alert">{error}</p>}{data&&<><p>{data.notice}</p><p>{data.total} referral records</p>{data.results.map(x=><article key={x.id} className="handover-review-note"><strong>{x.reference} · {x.employee_name}</strong><p>{x.branch} · {x.category} · {x.referred_on}</p><p>{x.state} {x.disposition.replaceAll("_"," ")}</p>{x.can_review&&<button type="button" className="secondary" disabled={busy} onClick={()=>{setSelected(x.id);setReason("incomplete");}}>Review referral</button>}
 {selected===x.id&&<><label>Return reason<select disabled={busy} value={reason} onChange={e=>setReason(e.target.value)}>{["incomplete","duplicate","withdrawn","scope_changed"].map(x=><option key={x} value={x}>{x.replaceAll("_"," ")}</option>)}</select></label><button type="button" className="secondary" disabled={busy} onClick={()=>void submit("return")}>Return for reconciliation</button><button type="button" className="primary" disabled={busy||!x.can_acknowledge} onClick={()=>void submit("acknowledge")}>Acknowledge independent process required</button></>}</article>)}
 <div className="handover-pagination"><button type="button" disabled={busy||page<=1} onClick={()=>setPage(p=>p-1)}>Previous referrals</button><button type="button" disabled={busy||page*25>=data.total} onClick={()=>setPage(p=>p+1)}>Next referrals</button></div>
 {data.staff.length>0&&<form className="handover-form-grid" onSubmit={e=>{e.preventDefault();void submit();}}><h4>New restricted referral</h4><label>Employee<select aria-label="Personnel referral employee" required disabled={frozen} value={draft.employee} onChange={e=>field("employee",e.target.value)}><option value="">Choose employee</option>{data.staff.map(s=><option key={s.id} value={s.id}>{s.name} · {s.branch}</option>)}</select></label><label>Opaque HR reference<input required maxLength={64} placeholder="HR-REF-001" disabled={frozen} value={draft.reference} onChange={e=>field("reference",e.target.value)}/></label><label>Referral category<select disabled={frozen} value={draft.category} onChange={e=>field("category",e.target.value)}>{["conduct","attendance","grievance","other"].map(x=><option key={x}>{x}</option>)}</select></label><label>Referral date<input type="date" required disabled={frozen} value={draft.referred_on} onChange={e=>field("referred_on",e.target.value)}/></label><button className="primary" disabled={busy}>{retry.current?"Retry unchanged referral":"Submit restricted referral"}</button></form>}</>}</>}</section>;
}
