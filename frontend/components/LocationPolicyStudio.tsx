"use client";
import {useEffect,useRef,useState} from "react";
import {useConfirmAction} from "./ConfirmationProvider";
import {assessFence,type Fence,type Assessment} from "../lib/localGeofence";
const root="/api/v1/location-policies/";
async function api<T>(path:string,body?:object):Promise<T>{
 const csrf=decodeURIComponent((document.cookie.match(/(?:^|; )csrftoken=([^;]*)/)||[])[1]||"");
 const r=await fetch(root+path,{cache:"no-store",credentials:"same-origin",...(body?{method:"POST",headers:{"Content-Type":"application/json","X-CSRFToken":csrf},body:JSON.stringify(body)}:{})});
 const d=await r.json();if(!r.ok)throw new Error(typeof d.detail==="string"?d.detail:Object.entries(d).map(([k,v])=>k+": "+String(v)).join(" · "));return d;
}
type Policy={id:number;site_name:string;latitude:string;longitude:string;radius_m:number;max_accuracy_m:number;effective_on:string;expires_on:string;approval_reference:string;state:string;review_note:string;can_review:boolean};
type Data={enabled:boolean;notice:string;results:Policy[];total?:number;sites?:{id:number;name:string}[]};
const empty={site:"",latitude:"",longitude:"",radius_m:"100",max_accuracy_m:"30",effective_on:"",expires_on:"",approval_reference:""};
export default function LocationPolicyStudio({orgId,branchId}:{orgId:number;branchId:number|null}){
 const confirm=useConfirmAction();
 const [open,setOpen]=useState(false),[data,setData]=useState<Data|null>(null),[page,setPage]=useState(1),[revision,setRevision]=useState(0),[draft,setDraft]=useState(empty),[selected,setSelected]=useState<number|null>(null),[note,setNote]=useState(""),[busy,setBusy]=useState(false),[error,setError]=useState("");
 const generation=useRef(0),lock=useRef(false);
 useEffect(()=>{const v=++generation.current;setData(null);setError("");setSelected(null);if(!open)return;
 const q=new URLSearchParams({organisation:String(orgId),page:String(page)});if(branchId!==null)q.set("branch",String(branchId));
 api<Data>("?"+q).then(d=>{if(v===generation.current)setData(d);}).catch(e=>{if(v===generation.current)setError(String(e));});return()=>{generation.current++;};},[orgId,branchId,open,page,revision]);
 const set=(key:keyof typeof empty,value:string)=>setDraft(v=>({...v,[key]:value}));
 async function act(action?:"approve"|"reject"|"revoke"){
  if(lock.current||!data?.enabled)return;lock.current=true;setBusy(true);setError("");const v=generation.current;
  try{
   if(!(await confirm({title:"Record site location policy action",description:"Confirm the separately approved purpose, site configuration, informed voluntary permission and zero officer position retention. No attendance or payroll decision will be made from this preview.",confirmLabel:"Record policy action",tone:"caution"}))||v!==generation.current)return;
   if(action){if(selected===null)return;await api(selected+"/decision/",{action,note});setNote("");}
   else{await api("",{...draft,site:Number(draft.site),radius_m:Number(draft.radius_m),max_accuracy_m:Number(draft.max_accuracy_m)});setDraft(empty);}
   if(v===generation.current)setRevision(x=>x+1);
  }catch(e){if(v===generation.current)setError(String(e));}finally{lock.current=false;setBusy(false);}
 }
 return <section className="handover-start panel"><h3>Site location preview policy</h3><p>Optional local-only assessment; no stored officer positions or verification claim.</p><button type="button" className="secondary" aria-expanded={open} disabled={busy} onClick={()=>setOpen(v=>!v)}>{open?"Hide location policies":"Open location policies"}</button>
 {open&&<>{error&&<p role="alert">{error}</p>}{data&&<p>{data.notice}</p>}{!data&&!error&&<p role="status">Loading…</p>}
 {data?.enabled&&<><form className="handover-form-grid" onSubmit={e=>{e.preventDefault();void act();}}><label>Site<select required disabled={busy} value={draft.site} onChange={e=>set("site",e.target.value)}><option value="">Choose site</option>{data.sites?.map(s=><option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
 <label>Approved site latitude<input required inputMode="decimal" disabled={busy} value={draft.latitude} onChange={e=>set("latitude",e.target.value)}/></label><label>Approved site longitude<input required inputMode="decimal" disabled={busy} value={draft.longitude} onChange={e=>set("longitude",e.target.value)}/></label>
 <label>Radius (metres)<input type="number" min={25} max={5000} step={1} required disabled={busy} value={draft.radius_m} onChange={e=>set("radius_m",e.target.value)}/></label><label>Maximum reported accuracy radius (metres)<input type="number" min={1} max={Math.min(1000,Number(draft.radius_m)||1000)} step={1} required disabled={busy} value={draft.max_accuracy_m} onChange={e=>set("max_accuracy_m",e.target.value)}/></label>
 <label>Effective date (Ghana)<input type="date" required disabled={busy} value={draft.effective_on} onChange={e=>set("effective_on",e.target.value)}/></label><label>Exclusive expiry (Ghana)<input type="date" required disabled={busy} value={draft.expires_on} onChange={e=>set("expires_on",e.target.value)}/></label><label>External approved policy reference<input required minLength={6} maxLength={80} disabled={busy} value={draft.approval_reference} onChange={e=>set("approval_reference",e.target.value)}/></label><button type="submit" className="primary" disabled={busy}>Propose site policy</button></form>
 {data.results.map(item=><article className="handover-review-note" key={item.id}><strong>{item.site_name} · {item.state}</strong><p>Configured site centre: {item.latitude}, {item.longitude}</p><p>Radius {item.radius_m}m · Accuracy ≤ {item.max_accuracy_m}m · {item.effective_on} to {item.expires_on} (exclusive)</p><p>Policy reference: {item.approval_reference} · Officer position retention: zero</p>{item.review_note&&<p>{item.review_note}</p>}{(item.can_review||item.state==="approved")&&<button type="button" className="secondary" disabled={busy} onClick={()=>{setSelected(item.id);setNote("");}}>Review policy</button>}{selected===item.id&&<><label>Decision rationale<textarea maxLength={700} value={note} disabled={busy} onChange={e=>setNote(e.target.value)}/></label>{item.can_review&&<><button type="button" className="primary" disabled={busy||note.trim().length<10} onClick={()=>void act("approve")}>Approve policy</button><button type="button" className="secondary" disabled={busy||note.trim().length<10} onClick={()=>void act("reject")}>Reject</button></>}{item.state==="approved"&&<button type="button" className="secondary" disabled={busy||note.trim().length<10} onClick={()=>void act("revoke")}>Revoke</button>}</>}</article>)}
 <div className="handover-pagination"><button type="button" className="secondary" disabled={busy||page<=1} onClick={()=>setPage(p=>p-1)}>Previous</button><button type="button" className="secondary" disabled={busy||page*25>=(data.total??0)} onClick={()=>setPage(p=>p+1)}>Next</button></div></>}</>}
 </section>;
}

type LocalPolicy={enabled:boolean;notice:string;policy?:Fence&{valid_until:string}};
type Duty={id:number;site_name:string;starts_at:string;ends_at:string};
const resultLabels:Record<Assessment,string>={inside_estimate:"Reported position estimate is inside the configured area.",outside_estimate:"Reported position estimate is outside the configured area.",uncertain:"The available reading is uncertain. Do not infer presence or absence."};
export function LocalDutyLocationPreview({duties}:{duties:Duty[]}){
 const confirm=useConfirmAction();
 const [selected,setSelected]=useState(""),[busy,setBusy]=useState(false),[result,setResult]=useState(""),[error,setError]=useState("");
 const generation=useRef(0),lock=useRef(false);
 useEffect(()=>()=>{generation.current++;},[]);
 useEffect(()=>{if(!result)return;const timer=window.setTimeout(()=>setResult(""),60000);return()=>window.clearTimeout(timer);},[result]);
 async function preview(){
  if(lock.current||!selected)return;lock.current=true;setBusy(true);setResult("");setError("");const v=generation.current;
  try{
   const response=await api<LocalPolicy>("duty/"+Number(selected)+"/");
   if(v!==generation.current)return;
   if(!response.enabled||!response.policy){setError(response.notice);return;}
   if(!(await confirm({title:"Allow one-time local location preview",description:"Your browser will ask for permission to read your position once. The position, accuracy and result stay in this page, are not uploaded or stored, and do not affect attendance or pay. You may decline without changing your duty record.",confirmLabel:"Request browser location",tone:"standard"}))||v!==generation.current)return;
   // Recheck authorization after the voluntary confirmation, before requesting a position.
   const fresh=await api<LocalPolicy>("duty/"+Number(selected)+"/");
   if(v!==generation.current)return;
   if(!fresh.enabled||!fresh.policy||Date.parse(fresh.policy.valid_until)<=Date.now()){setError("Location policy is no longer available.");return;}
   if(!window.isSecureContext||!navigator.geolocation){setError("This browser does not support secure location permission.");return;}
   const position=await new Promise<GeolocationPosition>((resolve,reject)=>navigator.geolocation.getCurrentPosition(resolve,reject,{enableHighAccuracy:true,timeout:15000,maximumAge:0}));
   if(v!==generation.current)return;
   if(Date.parse(fresh.policy.valid_until)<=Date.now()){setError("Policy preview expired. No result recorded.");return;}
   // No coordinates in state, logs, storage, network requests or audit records.
   const status=assessFence(fresh.policy,{latitude:position.coords.latitude,longitude:position.coords.longitude,accuracy:position.coords.accuracy,timestamp:position.timestamp},Date.now());
   setResult(resultLabels[status]+" This is not verified physical presence.");
  }catch{if(v===generation.current)setError("Preview unavailable, declined or timed out. Your attendance is unchanged.");}finally{lock.current=false;if(v===generation.current)setBusy(false);}
 }
 return <div className="handover-review-note"><strong>Optional local location preview</strong><p>One-time advisory estimate only. No automatic check-in, no background tracking, and no position upload.</p><label>Duty<select value={selected} disabled={busy} onChange={e=>{setSelected(e.target.value);setResult("");setError("");}}><option value="">Choose current duty</option>{duties.filter(d=>Date.parse(d.starts_at)<=Date.now()+3600000&&Date.parse(d.ends_at)>=Date.now()-3600000).map(d=><option key={d.id} value={d.id}>{d.site_name}</option>)}</select></label><button type="button" className="secondary" disabled={!selected||busy} onClick={()=>void preview()}>{busy?"Checking availability…":"Check optional preview"}</button>{result&&<p role="status">{result}</p>}{error&&<p role="alert">{error}</p>}</div>;
}
