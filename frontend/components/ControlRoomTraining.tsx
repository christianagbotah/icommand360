"use client";
import {useEffect,useRef,useState} from "react";
import {useConfirmAction} from "./ConfirmationProvider";
type Attempt={id:number;branch:string;own:boolean;score:number|null;maximum:number;review_state:string;can_review:boolean;feedback:{title:string;correct:boolean;explanation:string}[]};
type Data={eligible:boolean;notice:string;version:number;branches:{id:number;name:string}[];scenarios:{title:string;severity:string;description:string;choices:string[]}[];total:number;results:Attempt[]};
const endpoint="/api/v1/control-room/drills/";
class ApiError extends Error{constructor(message:string,public status:number){super(message);}}
async function api<T>(url:string,body?:object):Promise<T>{
 const csrf=decodeURIComponent((document.cookie.match(/(?:^|; )csrftoken=([^;]*)/)||[])[1]||"");
 const r=await fetch(url,{cache:"no-store",credentials:"same-origin",...(body?{method:"POST",headers:{"Content-Type":"application/json","X-CSRFToken":csrf},body:JSON.stringify(body)}:{})});
 const d=await r.json();if(!r.ok)throw new ApiError(typeof d.detail==="string"?d.detail:"Training request could not be completed.",r.status);return d;
}
export default function ControlRoomTraining({orgId,branchId}:{orgId:number;branchId:number|null}){
 const [data,setData]=useState<Data|null>(null),[open,setOpen]=useState(false),[answers,setAnswers]=useState<Record<number,number>>({}),[branch,setBranch]=useState(""),[page,setPage]=useState(1),[busy,setBusy]=useState(false),[error,setError]=useState(""),[result,setResult]=useState<Attempt|null>(null),[reload,setReload]=useState(0);
 const seq=useRef(0),lock=useRef(false),retry=useRef<{key:string;body:string}|null>(null),confirm=useConfirmAction();
 const scope=new URLSearchParams({organisation:String(orgId),...(branchId===null?{}:{branch:String(branchId)}),page:String(page)}).toString();
 useEffect(()=>{const n=++seq.current;api<Data>(endpoint+"?"+scope).then(d=>{if(n===seq.current){setData(d);if(d.eligible&&d.branches.length===1)setBranch(String(d.branches[0].id));}}).catch(e=>{if(n===seq.current)setError(String(e));});return()=>{seq.current++;};},[scope,reload]);
 async function submit(){
   if(!data?.eligible||lock.current||!branch||data.scenarios.some((_,i)=>answers[i]===undefined))return;
   lock.current=true;setBusy(true);setError("");const n=seq.current;
   try{
     if(!(await confirm({title:"Record synthetic practice result",description:data.notice,confirmLabel:"Record",tone:"caution"}))||n!==seq.current)return;
     const body={organisation:orgId,branch:Number(branch),version:data.version,answers:data.scenarios.map((_,i)=>answers[i])};
     const serialized=JSON.stringify(body);if(retry.current&&retry.current.body!==serialized)throw new Error("Retry unchanged answers or refresh before starting another attempt.");
     const key=retry.current?.key??crypto.randomUUID();retry.current={body:serialized,key};
     const r=await api<Attempt>(endpoint,{...body,submission_id:key});retry.current=null;
     if(n===seq.current){setResult(r);setAnswers({});setReload(x=>x+1);}
   }catch(e){if(e instanceof ApiError&&[400,401,403,404,409].includes(e.status))retry.current=null;if(n===seq.current)setError(String(e));}finally{lock.current=false;setBusy(false);}
 }
 async function review(id:number,decision:"acknowledged"|"repeat_recommended"){
   if(lock.current||!data?.eligible)return;lock.current=true;setBusy(true);setError("");const n=seq.current;
   try{if(!(await confirm({title:"Review synthetic drill",description:data.notice,confirmLabel:"Record",tone:"caution"}))||n!==seq.current)return;
     await api(endpoint+id+"/review/",{organisation:orgId,decision});if(n===seq.current)setReload(x=>x+1);
   }catch(e){if(n===seq.current)setError(String(e));}finally{lock.current=false;setBusy(false);}
 }
 if(!data?.eligible)return null;
 const frozen=busy||!!retry.current;
 return <section className="handover-start panel" aria-label="Synthetic operator training"><h4>Demo-only operator training</h4><p>{data.notice}</p><button type="button" className="secondary" disabled={busy} aria-expanded={open} onClick={()=>setOpen(!open)}>{open?"Hide training":"Open training drills"}</button>
 {open&&<>{error&&<p role="alert">{error}</p>}{result&&<article className="handover-review-note"><h5>Practice result</h5><p role="status">{result.score} of {result.maximum} decisions correct. Not professional certification.</p>{result.feedback.map(x=><div key={x.title}><strong>{x.title} — {x.correct?"Correct":"Review required"}</strong><p>{x.explanation}</p></div>)}<button type="button" className="primary" disabled={busy} onClick={()=>setResult(null)}>Start another practice attempt</button></article>}
 {!result&&<form className="handover-form-grid" onSubmit={e=>{e.preventDefault();void submit();}}><label>Demo operating branch<select required disabled={frozen} value={branch} onChange={e=>setBranch(e.target.value)}><option value="">Choose demo branch</option>{data.branches.map(b=><option key={b.id} value={b.id}>{b.name}</option>)}</select></label>
 {data.scenarios.map((s,i)=><fieldset key={s.title} className="handover-review-note" disabled={frozen}><legend>Exercise {i+1}: {s.title} · {s.severity}</legend><p>{s.description}</p>{s.choices.map((choice,j)=><label key={j}><input type="radio" name={"drill-"+i} required checked={answers[i]===j} onChange={()=>setAnswers(old=>({...old,[i]:j}))}/> {choice}</label>)}</fieldset>)}<button className="primary" disabled={busy||!branch||data.scenarios.some((_,i)=>answers[i]===undefined)}>{retry.current?"Retry unchanged answers":"Submit synthetic practice result"}</button>{retry.current&&<button type="button" className="secondary" disabled={busy} onClick={()=>{retry.current=null;setReload(x=>x+1);}}>Refresh history before editing</button>}</form>}
 <h5>Synthetic training history</h5><p>{data.total} attempts in this scope</p>{data.results.map(x=><article className="handover-review-note" key={x.id}><strong>Attempt #{x.id} · {x.own?"My practice":"Demo participant"} · {x.branch}</strong><p>{x.score===null?"Reconciliation required":x.score+" / "+x.maximum} · {x.review_state.replaceAll("_"," ")}</p>{x.can_review&&<><button type="button" className="secondary" disabled={busy} onClick={()=>void review(x.id,"repeat_recommended")}>Recommend repeat practice</button><button type="button" className="primary" disabled={busy} onClick={()=>void review(x.id,"acknowledged")}>Acknowledge practice</button></>}</article>)}<div className="handover-pagination"><button type="button" disabled={busy||page<=1} onClick={()=>setPage(x=>x-1)}>Previous attempts</button><button type="button" disabled={busy||page*25>=data.total} onClick={()=>setPage(x=>x+1)}>Next attempts</button></div></>}</section>;
}
