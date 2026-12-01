"use client";
import {useEffect,useRef,useState} from "react";
import {useConfirmAction} from "./ConfirmationProvider";
type Staff={id:number;name:string;number:string;branch:string};
type Result={results:Staff[];total:number};
type Detail={employee:number;name:string;branch:string;state:string;notice:string;can_request:boolean;can_review:boolean;can_approve:boolean;pending_id:number|null;snapshot:{day:string;problems:string[]};history:{id:number;requested_at:string;note:string;state:string;review_note:string;reviewed_at:string|null}[]};
async function api<T>(path:string,body?:object):Promise<T>{
 const csrf=decodeURIComponent((document.cookie.match(/(?:^|; )csrftoken=([^;]*)/)||[])[1]||"");
 const r=await fetch("/api/v1/workforce/"+path,{credentials:"same-origin",cache:"no-store",...(body?{method:"POST",headers:{"Content-Type":"application/json","X-CSRFToken":csrf},body:JSON.stringify(body)}:{})});
 const d=await r.json();if(!r.ok)throw new Error(typeof d.detail==="string"?d.detail:"Unable to complete exit readiness review.");return d;
}
export default function StaffExitReadiness({orgId,branchId}:{orgId:number;branchId:number|null}){
 const [open,setOpen]=useState(false),[search,setSearch]=useState(""),[term,setTerm]=useState(""),[page,setPage]=useState(1),[list,setList]=useState<Result|null>(null),[selected,setSelected]=useState<number|null>(null),[data,setData]=useState<Detail|null>(null),[note,setNote]=useState(""),[error,setError]=useState(""),[busy,setBusy]=useState(false),[reload,setReload]=useState(0);
 const generation=useRef(0),listGeneration=useRef(0),lock=useRef(false),retry=useRef<{employee:number;note:string;key:string}|null>(null),confirm=useConfirmAction();
 const scope=new URLSearchParams({organisation:String(orgId),...(branchId===null?{}:{branch:String(branchId)})}).toString();
 useEffect(()=>{const n=++listGeneration.current;setList(null);if(!open)return;
 api<Result>("exit-staff/?"+scope+"&"+new URLSearchParams({search:term,page:String(page)})).then(v=>{if(n===listGeneration.current)setList(v);}).catch(e=>{if(n===listGeneration.current)setError(String(e));});
 return()=>{listGeneration.current++;};},[open,scope,term,page]);
 useEffect(()=>{const n=++generation.current;setData(null);setError("");if(!open||selected===null)return;
 api<Detail>("exit-readiness/"+selected+"/?"+scope).then(v=>{if(n===generation.current)setData(v);}).catch(e=>{if(n===generation.current)setError(String(e));});
 return()=>{generation.current++;};},[open,scope,selected,reload]);
 async function submit(action:"request"|"approve"|"reject"){
   if(lock.current||!data||selected===null||note.trim().length<10)return;
   lock.current=true;const n=generation.current;setError("");
   try{
     if(!(await confirm({title:"Record exit readiness "+action,description:data.notice,confirmLabel:"Record",tone:"caution"}))||n!==generation.current)return;
     setBusy(true);
     const prior=retry.current;
     if(action==="request"&&prior&&(prior.employee!==selected||prior.note!==note))throw new Error("Refresh to reconcile the previous request before editing.");
     const key=prior?.key??crypto.randomUUID();
     if(action==="request")retry.current={employee:selected,note,key};
     const next=await api<Detail>("exit-readiness/"+selected+"/",{action,note,...(action==="request"?{submission_id:key}:{request_id:data.pending_id})});
     if(action==="request")retry.current=null;
     if(n===generation.current){setData(next);setNote("");}
   }catch(e){if(n===generation.current)setError(String(e));}
   finally{lock.current=false;setBusy(false);}
 }
 return <section className="handover-start panel" aria-label="Staff exit readiness"><h4>Staff exit readiness</h4><p>Review unresolved operational obligations before a separate authorized employment decision.</p><button type="button" className="secondary" disabled={busy} onClick={()=>{setOpen(v=>!v);setSelected(null);setNote("");retry.current=null;}}> {open?"Close exit register":"Open exit register"}</button>
 {open&&<><form className="handover-form-grid" onSubmit={e=>{e.preventDefault();setTerm(search.trim());setPage(1);setSelected(null);setNote("");retry.current=null;}}><label>Search staff<input maxLength={100} value={search} disabled={busy} onChange={e=>setSearch(e.target.value)}/></label><button className="secondary" disabled={busy}>Search</button></form>
 {list&&<><p>{list.total} staff records</p><div className="handover-form-grid">{list.results.map(x=><button type="button" className="secondary" key={x.id} disabled={busy} aria-pressed={selected===x.id} onClick={()=>{setSelected(x.id);setNote("");retry.current=null;}}>{x.name} · {x.number} · {x.branch}</button>)}</div><div className="handover-pagination"><button type="button" disabled={busy||page<=1} onClick={()=>setPage(p=>p-1)}>Previous staff page</button><button type="button" disabled={busy||page*25>=list.total} onClick={()=>setPage(p=>p+1)}>Next staff page</button></div></>}
 {error&&<p role="alert">{error}</p>}
 {data&&<div className="handover-review-note"><h4>{data.name} · {data.branch}</h4><p>{data.notice}</p><p>Assessment date: {data.snapshot.day} · {data.state.replaceAll("_"," ")}</p><button type="button" className="secondary" disabled={busy} onClick={()=>{retry.current=null;setReload(x=>x+1);}}>Refresh assessment</button>
 {data.snapshot.problems.length?<ul>{data.snapshot.problems.map(x=><li key={x}>{x}</li>)}</ul>:<p>No listed operational blockers found in this assessment. This is not an employment authorization.</p>}
 {(data.can_request||data.can_review)&&<><label>Operational rationale<textarea maxLength={700} value={note} disabled={busy} onChange={e=>setNote(e.target.value)}/></label>{data.can_request&&<button type="button" className="primary" disabled={busy||note.trim().length<10} onClick={()=>void submit("request")}>Request independent exit review</button>}{data.can_review&&<><button type="button" className="secondary" disabled={busy||note.trim().length<10} onClick={()=>void submit("reject")}>Reject assessment</button><button type="button" className="primary" disabled={busy||!data.can_approve||note.trim().length<10} onClick={()=>void submit("approve")}>Record reviewed readiness</button></>}</>}
 <h4>Review history</h4>{data.history.length?data.history.map(x=><article className="handover-review-note" key={x.id}><strong>{x.state.replaceAll("_"," ")} · #{x.id}</strong><p>{x.note}</p>{x.review_note&&<p>{x.review_note}</p>}</article>):<p>No recorded assessments.</p>}</div>}</>}</section>;
}
