"use client";
import {useEffect,useRef,useState} from "react";
import {useConfirmAction} from "./ConfirmationProvider";
type Row={id:number;branch:number;branch_name:string;reference:string;employee_number:string;first_name:string;last_name:string;role:string;starts_on:string;reason:string;state:string;review_note:string;completion_note:string;employee:number|null;onboarding_reference:string;can_review:boolean;can_withdraw:boolean;can_convert:boolean};
type Result={results:Row[];total:number;branches:{id:number;name:string}[];roles:{value:string;label:string}[];notice:string;conversion_enabled:boolean};
const endpoint="/api/v1/workforce/recruitment/";
const empty={branch:"",reference:"",employee_number:"",first_name:"",last_name:"",role:"guard",starts_on:"",reason:""};
class ApiError extends Error{constructor(message:string,public status:number){super(message);}}
async function api<T>(url:string,body?:object):Promise<T>{
 const csrf=decodeURIComponent((document.cookie.match(/(?:^|; )csrftoken=([^;]*)/)||[])[1]||"");
 const r=await fetch(url,{credentials:"same-origin",cache:"no-store",...(body?{method:"POST",headers:{"Content-Type":"application/json","X-CSRFToken":csrf},body:JSON.stringify(body)}:{})});
 const d=await r.json();if(!r.ok)throw new ApiError(typeof d.detail==="string"?d.detail:Object.entries(d).map(([k,v])=>k+": "+String(v)).join(" · "),r.status);return d;
}
export default function RecruitmentStudio({orgId,branchId}:{orgId:number;branchId:number|null}){
 const [open,setOpen]=useState(false),[data,setData]=useState<Result|null>(null),[draft,setDraft]=useState(empty),[filter,setFilter]=useState("all"),[search,setSearch]=useState(""),[term,setTerm]=useState(""),[page,setPage]=useState(1),[selected,setSelected]=useState<number|null>(null),[note,setNote]=useState(""),[reference,setReference]=useState(""),[error,setError]=useState(""),[busy,setBusy]=useState(false),[reload,setReload]=useState(0);
 const version=useRef(0),lock=useRef(false),retry=useRef<{key:string;payload:string}|null>(null),confirm=useConfirmAction();
 const scope=new URLSearchParams({organisation:String(orgId),...(branchId===null?{}:{branch:String(branchId)})}).toString();
 useEffect(()=>{const n=++version.current;setData(null);setError("");setSelected(null);if(!open)return;
 api<Result>(endpoint+"?"+scope+"&"+new URLSearchParams({state:filter,page:String(page),search:term})).then(x=>{if(n===version.current)setData(x);}).catch(e=>{if(n===version.current)setError(String(e));});return()=>{version.current++;};},[open,scope,filter,page,term,reload]);
 async function submit(action?:"approve"|"reject"|"convert"|"withdraw"){
   if(lock.current||!data)return;lock.current=true;const n=version.current;setError("");
   try{
     if(!(await confirm({title:action==="convert"?"Create the reviewed employee profile":"Record recruitment "+(action??"request"),description:data.notice,confirmLabel:"Record",tone:"caution"}))||n!==version.current)return;
     setBusy(true);
     if(action){if(selected===null||note.trim().length<10)return;await api(endpoint+selected+"/decision/",{action,note,...(action==="convert"?{onboarding_reference:reference}:{})});}
     else{const body={...draft,branch:Number(draft.branch)};const payload=JSON.stringify(body);
       if(retry.current&&retry.current.payload!==payload)throw new Error("Retry the unchanged application or refresh to reconcile.");
       const key=retry.current?.key??crypto.randomUUID();retry.current={key,payload};
       await api(endpoint,{...body,submission_id:key});retry.current=null;setDraft(empty);}
     if(n===version.current){setSelected(null);setNote("");setReference("");setReload(x=>x+1);}
   }catch(e){if(!action&&e instanceof ApiError&&[400,401,403,404,409].includes(e.status))retry.current=null;if(n===version.current)setError(String(e));}
   finally{lock.current=false;setBusy(false);}
 }
 const field=(key:keyof typeof empty,value:string)=>setDraft(old=>({...old,[key]:value}));
 return <section className="handover-start panel" aria-label="Recruitment and onboarding"><h4>Recruitment and onboarding</h4><p>Internal applications, independent head-office decisions and controlled employee profile creation.</p><button type="button" className="secondary" disabled={busy} onClick={()=>setOpen(v=>!v)}>{open?"Close recruitment register":"Open recruitment register"}</button>
 {open&&<>{error&&<p role="alert">{error}</p>}{data&&<><p>{data.notice}</p><p>{data.conversion_enabled?"Reviewed employee profile conversion enabled.":"Employee conversion awaits organizational HR approval."}</p><button type="button" className="secondary" disabled={busy} onClick={()=>{retry.current=null;setReload(x=>x+1);}}>Refresh recruitment register</button>
 <form className="handover-form-grid" onSubmit={e=>{e.preventDefault();setTerm(search.trim());setPage(1);}}><label>Find applicant<input maxLength={100} value={search} onChange={e=>setSearch(e.target.value)}/></label><label>Status<select value={filter} onChange={e=>{setFilter(e.target.value);setPage(1);}}>{["all","pending","approved","rejected","converted","withdrawn"].map(x=><option key={x}>{x}</option>)}</select></label><button className="secondary">Search register</button></form>
 <p>{data.total} application records</p>{data.results.map(x=><article key={x.id} className="handover-review-note"><strong>{x.first_name} {x.last_name} · {x.reference}</strong><p>{x.branch_name} · {x.role.replaceAll("_"," ")} · {x.employee_number} · {x.starts_on}</p><p>{x.state} · {x.reason}</p>{x.review_note&&<p>Decision: {x.review_note}</p>}{x.completion_note&&<p>Completion: {x.completion_note}</p>}{x.employee&&<p>Employee profile #{x.employee}</p>}
 {(x.can_review||x.can_convert||x.can_withdraw)&&<button type="button" className="secondary" disabled={busy} onClick={()=>{setSelected(x.id);setNote("");setReference("");}}>Review application</button>}
 {selected===x.id&&<><label>Independent operational rationale<textarea value={note} maxLength={700} disabled={busy} onChange={e=>setNote(e.target.value)}/></label>{x.can_review&&<><button className="secondary" type="button" disabled={busy||note.trim().length<10} onClick={()=>void submit("reject")}>Reject application</button><button className="primary" type="button" disabled={busy||note.trim().length<10} onClick={()=>void submit("approve")}>Approve application</button></>}{x.can_withdraw&&<button type="button" className="secondary" disabled={busy||note.trim().length<10} onClick={()=>void submit("withdraw")}>Withdraw approved application</button>}{x.can_convert&&<><label>Approved onboarding reference (opaque)<input value={reference} maxLength={64} disabled={busy} onChange={e=>setReference(e.target.value)}/></label><button className="primary" type="button" disabled={busy||note.trim().length<10||reference.trim().length<4} onClick={()=>void submit("convert")}>Create reviewed employee profile</button></>}</>}
 </article>)}<div className="handover-pagination"><button type="button" disabled={busy||page<=1} onClick={()=>setPage(x=>x-1)}>Previous applications</button><button type="button" disabled={busy||page*25>=data.total} onClick={()=>setPage(x=>x+1)}>Next applications</button></div>
 {data.branches.length===0&&<p role="status">No active recruitment branch is available in this scope.</p>}{data.branches.length>0&&<form className="handover-form-grid" onSubmit={e=>{e.preventDefault();void submit();}}><h4>New recruitment application</h4><label>Branch<select aria-label="Recruitment operating branch" required value={draft.branch} disabled={busy||!!retry.current} onChange={e=>field("branch",e.target.value)}><option value="">Choose branch</option>{data.branches.map(b=><option key={b.id} value={b.id}>{b.name}</option>)}</select></label>
 {([["reference","Internal applicant reference",64],["employee_number","Proposed employee number",40],["first_name","First name",100],["last_name","Last name",100]] as const).map(([k,label,max])=><label key={k}>{label}<input required maxLength={max} disabled={busy||!!retry.current} value={draft[k]} onChange={e=>field(k,e.target.value)}/></label>)}
 <label>Proposed role<select value={draft.role} disabled={busy||!!retry.current} onChange={e=>field("role",e.target.value)}>{data.roles.map(r=><option key={r.value} value={r.value}>{r.label}</option>)}</select></label><label>Proposed start date<input required type="date" value={draft.starts_on} disabled={busy||!!retry.current} onChange={e=>field("starts_on",e.target.value)}/></label><label>Recruitment rationale (no confidential details)<textarea required minLength={10} maxLength={700} value={draft.reason} disabled={busy||!!retry.current} onChange={e=>field("reason",e.target.value)}/></label><button className="primary" disabled={busy}>{retry.current?"Retry unchanged application":"Submit recruitment application"}</button></form>}</>}</>}</section>;
}
