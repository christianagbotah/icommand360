"use client";
import {useEffect,useRef,useState} from "react";
import {useConfirmAction} from "./ConfirmationProvider";
type StaffRow={id:number;site_name:string;kind:string;source_id:number;service_day:string;state:string;approval_reference:string;expires_on:string;review_note:string;can_review:boolean};
type ClientRow={site:string;day:string;category:string;status:string};
type Data={enabled:boolean;notice:string;results:StaffRow[]|ClientRow[];total?:number;has_next?:boolean;sites?:{id:number;name:string}[];contracts?:{id:number;number:string;ends_on:string}[];sources?:{kind:string;id:number;day:string}[]};
const base="/api/v1/client-service/";
const labels:Record<string,string>={handover_continuity:"Handover continuity",incident_status:"Incident status",internally_reviewed_handover:"Internally reviewed handover",internally_closed_incident:"Internally closed incident",internally_resolved_incident:"Internally resolved incident"};
async function api<T>(path:string,body?:object):Promise<T>{
 const csrf=decodeURIComponent((document.cookie.match(/(?:^|; )csrftoken=([^;]*)/)||[])[1]||"");
 const r=await fetch(base+path,{cache:"no-store",credentials:"same-origin",...(body?{method:"POST",headers:{"Content-Type":"application/json","X-CSRFToken":csrf},body:JSON.stringify(body)}:{})});
 const d=await r.json();if(!r.ok)throw new Error(typeof d.detail==="string"?d.detail:Object.entries(d).map(([k,v])=>k+": "+String(v)).join(" · "));return d;
}
export default function ClientServicePortal({orgId,branchId,clientMode}:{orgId:number;branchId:number|null;clientMode:boolean}){
 const confirm=useConfirmAction();
 const [data,setData]=useState<Data|null>(null),[page,setPage]=useState(1),[revision,setRevision]=useState(0),[busy,setBusy]=useState(false),[error,setError]=useState(""),[notice,setNotice]=useState("");
 const [site,setSite]=useState(""),[contract,setContract]=useState(""),[source,setSource]=useState(""),[reference,setReference]=useState(""),[expiry,setExpiry]=useState(""),[selected,setSelected]=useState<number|null>(null),[note,setNote]=useState("");
 const generation=useRef(0),lock=useRef(false);
 useEffect(()=>{const v=++generation.current;setData(null);setError("");setSelected(null);
 const q=new URLSearchParams({organisation:String(orgId),page:String(page)});if(!clientMode){if(branchId!==null)q.set("branch",String(branchId));if(site)q.set("site",site);}
 api<Data>((clientMode?"portal/":"releases/")+"?"+q).then(d=>{if(v===generation.current)setData(d);}).catch(e=>{if(v===generation.current)setError(String(e));});return()=>{generation.current++;};},[orgId,branchId,clientMode,site,page,revision]);
 async function act(action?:"approve"|"reject"|"revoke"){
  if(lock.current||clientMode||!data?.enabled)return;lock.current=true;setBusy(true);setError("");setNotice("");const v=generation.current;
  try{
   if(!(await confirm({title:action==="approve"?"Authorize minimal client status release":"Record client service release action",description:"Confirm that the external contract, consent and retention authorization have been independently checked. Only a site/date/category/status summary may be shared; no evidence, officer identity, schedule or incident narrative.",confirmLabel:action==="approve"?"Approve minimal release":"Record action",tone:"caution"}))||v!==generation.current)return;
   if(action){if(selected===null)return;await api("releases/"+selected+"/decision/",{action,note});setNote("");}
   else{const [kind,id]=source.split(":");await api("releases/",{site:Number(site),contract:Number(contract),kind,source:Number(id),approval_reference:reference,expires_on:expiry});setSource("");setReference("");setExpiry("");}
   if(v===generation.current){setNotice("Release action recorded.");setRevision(x=>x+1);}
  }catch(e){if(v===generation.current)setError(String(e));}finally{lock.current=false;setBusy(false);}
 }
 return <section className="handover-start panel"><div className="handover-section-head"><div><h3>{clientMode?"Approved client service status":"Client status release register"}</h3><p>{clientMode?"Your specifically authorized sites only":"Independent approval · signed contract · limited retention"}</p></div><button type="button" className="secondary" disabled={busy} onClick={()=>setRevision(x=>x+1)}>Refresh</button></div>
 {error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}{!data&&!error&&<p role="status">Loading service status…</p>}{data&&<p>{data.notice}</p>}
 {data?.enabled&&(clientMode?<>{(data.results as ClientRow[]).length===0&&<p className="handover-empty">No approved status summaries are available for your sites.</p>}{(data.results as ClientRow[]).map((r,i)=><article className="handover-review-note" key={r.site+":"+r.day+":"+i}><strong>{r.site} · {r.day}</strong><p>{labels[r.category]??"Service status"} · {labels[r.status]??"Reviewed internal status"}</p></article>)}</>:<>
 <label>Operating site<select value={site} disabled={busy} onChange={e=>{setSite(e.target.value);setContract("");setSource("");setPage(1);}}><option value="">Choose site to propose a release</option>{data.sites?.map(s=><option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
 {site&&<form className="handover-form-grid" onSubmit={e=>{e.preventDefault();void act();}}><label>Signed active contract<select required value={contract} disabled={busy} onChange={e=>setContract(e.target.value)}><option value="">Choose contract</option>{data.contracts?.map(c=><option key={c.id} value={c.id}>{c.number} · ends {c.ends_on}</option>)}</select></label><label>Eligible historical source<select required value={source} disabled={busy} onChange={e=>setSource(e.target.value)}><option value="">Choose source</option>{data.sources?.map(r=><option key={r.kind+":"+r.id} value={r.kind+":"+r.id}>{r.kind} #{r.id} · {r.day}</option>)}</select></label><label>Verified external consent/retention reference<input required minLength={6} maxLength={80} value={reference} disabled={busy} onChange={e=>setReference(e.target.value)}/></label><label>Exclusive expiry date (Ghana)<input type="date" required value={expiry} disabled={busy} onChange={e=>setExpiry(e.target.value)}/></label><button type="submit" className="primary" disabled={busy||!source||!contract}>Propose minimal status release</button></form>}
 {(data.results as StaffRow[]).map(r=><article className="handover-review-note" key={r.id}><strong>{r.site_name} · {r.kind} · {r.service_day}</strong><p>{r.state} · Internal source #{r.source_id} · Expires {r.expires_on}</p><p>Approval reference: {r.approval_reference}</p>{r.review_note&&<p>{r.review_note}</p>}{(r.can_review||r.state==="approved")&&<button type="button" className="secondary" disabled={busy} onClick={()=>{setSelected(r.id);setNote("");}}>Review release</button>}{selected===r.id&&<><label>Independent rationale<textarea value={note} maxLength={700} disabled={busy} onChange={e=>setNote(e.target.value)}/></label>{r.can_review&&<><button type="button" className="primary" disabled={busy||note.trim().length<10} onClick={()=>void act("approve")}>Approve minimal release</button><button type="button" className="secondary" disabled={busy||note.trim().length<10} onClick={()=>void act("reject")}>Reject</button></>}{r.state==="approved"&&<button type="button" className="secondary" disabled={busy||note.trim().length<10} onClick={()=>void act("revoke")}>Revoke release</button>}</>}</article>)}</>)}
 {data?.enabled&&<div className="handover-pagination"><span>Page {page}</span><div><button type="button" className="secondary" disabled={busy||page<=1} onClick={()=>setPage(p=>p-1)}>Previous</button><button type="button" className="secondary" disabled={busy||(clientMode?!data.has_next:page*25>=(data.total??0))} onClick={()=>setPage(p=>p+1)}>Next</button></div></div>}
 </section>;
}
