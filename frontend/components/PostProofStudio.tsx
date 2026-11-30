"use client";
import {useEffect,useRef,useState} from "react";
import {useConfirmAction} from "./ConfirmationProvider";
import PostProofTransfer from "./PostProofTransfer";
type Device={id:number;site_name:string;label:string;state:string;verifier:string;approval_reference:string;can_review:boolean};
type Visit={id:number;site:string;checkpoint:string;confirmed:boolean;devices:{id:number;label:string}[]};
type Result={enabled:boolean;notice:string;results?:Device[];total?:number;sites?:{id:number;name:string}[];visits?:Visit[]};
type Challenge={challenge:string;message:string;expires_at:string};
const root="/api/v1/patrol/";
async function api<T>(path:string,body?:object):Promise<T>{
 const csrf=decodeURIComponent((document.cookie.match(/(?:^|; )csrftoken=([^;]*)/)||[])[1]||"");
 const r=await fetch(root+path,{cache:"no-store",credentials:"same-origin",...(body?{method:"POST",headers:{"Content-Type":"application/json","X-CSRFToken":csrf},body:JSON.stringify(body)}:{})});
 const d=await r.json();if(!r.ok)throw new Error(typeof d.detail==="string"?d.detail:Object.entries(d).map(([k,v])=>k+": "+String(v)).join(" · "));return d;
}
export default function PostProofStudio({orgId,branchId,manager}:{orgId:number;branchId:number|null;manager:boolean}){
 const confirm=useConfirmAction();
 const [open,setOpen]=useState(false),[data,setData]=useState<Result|null>(null),[page,setPage]=useState(1),[revision,setRevision]=useState(0),[busy,setBusy]=useState(false),[error,setError]=useState(""),[notice,setNotice]=useState("");
 const [site,setSite]=useState(""),[label,setLabel]=useState(""),[verifier,setVerifier]=useState(""),[key,setKey]=useState(""),[reference,setReference]=useState(""),[selected,setSelected]=useState<number|null>(null),[note,setNote]=useState("");
 const [visit,setVisit]=useState(""),[device,setDevice]=useState(""),[challenge,setChallenge]=useState<Challenge|null>(null),[challengeId,setChallengeId]=useState(""),[signature,setSignature]=useState("");
 const generation=useRef(0),lock=useRef(false);
 useEffect(()=>{setChallenge(null);setChallengeId("");setSignature("");setVisit("");setDevice("");},[orgId,branchId,manager,open]);
 useEffect(()=>{const v=++generation.current;setData(null);setError("");setSelected(null);if(!open)return;
 const q=new URLSearchParams({organisation:String(orgId),page:String(page)});if(branchId!==null)q.set("branch",String(branchId));
 api<Result>((manager?"post-verifiers/":"post-proofs/")+"?"+q).then(d=>{if(v===generation.current)setData(d);}).catch(e=>{if(v===generation.current)setError(String(e));});
 return()=>{generation.current++;};},[orgId,branchId,manager,open,page,revision]);
 useEffect(()=>{if(!challenge)return;const ms=Math.max(0,Date.parse(challenge.expires_at)-Date.now());const timer=window.setTimeout(()=>{setChallenge(null);setNotice("Challenge expired. Request a fresh one if still eligible.");},ms);return()=>window.clearTimeout(timer);},[challenge]);
 async function act(kind:"pair"|"approve"|"reject"|"revoke"|"issue"|"confirm"){
  if(lock.current||!data?.enabled)return;lock.current=true;setBusy(true);setError("");setNotice("");const v=generation.current;
  try{
   if(kind!=="issue"&&!(await confirm({title:"Record independent post proof action",description:"Only authorized paired devices and independent named supervisors are eligible. A device signature does not certify physical presence. No private key should be entered here.",confirmLabel:"Record action",tone:"caution"})))return;
   if(v!==generation.current)return;
   if(kind==="pair"){
    await api("post-verifiers/",{site:Number(site),label,verifier,public_key:key,approval_reference:reference});setKey("");setLabel("");setReference("");setVerifier("");setSite("");
   }else if(kind==="approve"||kind==="reject"||kind==="revoke"){
    if(selected===null)return;await api("post-verifiers/"+selected+"/decision/",{action:kind,note});setNote("");
   }else if(kind==="issue"){
    const result=await api<Challenge>("post-proofs/",{visit:Number(visit),device:Number(device)});if(v===generation.current)setChallenge(result);return;
   }else{
    await api("post-proofs/"+encodeURIComponent(challengeId.trim())+"/confirm/",{signature:signature.trim()});setSignature("");setChallengeId("");
   }
   if(v===generation.current){setNotice("Action recorded. Physical presence is not certified.");setRevision(x=>x+1);}
  }catch(e){if(v===generation.current)setError(String(e));}finally{lock.current=false;setBusy(false);}
 }
 const selectedVisit=data?.visits?.find(x=>String(x.id)===visit);
 return <section className="patrol-form" aria-label="Independent post proof"><h3>Independent paired-device proof</h3><p>Optional signature confirmation. Requires approved site policy and a paired external signing device.</p><button type="button" className="secondary" aria-expanded={open} disabled={busy} onClick={()=>{setOpen(v=>!v);setChallenge(null);setSignature("");setChallengeId("");}}>{open?"Hide independent proof":"Open independent proof"}</button>
 {open&&<>{error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}{!data&&!error&&<p role="status">Loading availability…</p>}{data&&<p>{data.notice}</p>}
 {data?.enabled&&(manager?<><form className="handover-form-grid" onSubmit={e=>{e.preventDefault();void act("pair");}}><label>Site<select required value={site} disabled={busy} onChange={e=>setSite(e.target.value)}><option value="">Choose site</option>{data.sites?.map(s=><option key={s.id} value={s.id}>{s.name}</option>)}</select></label><label>Device label<input required minLength={2} maxLength={80} value={label} disabled={busy} onChange={e=>setLabel(e.target.value)}/></label><label>Named site supervisor username<input required maxLength={150} value={verifier} disabled={busy} onChange={e=>setVerifier(e.target.value)}/></label><label>Ed25519 public key (base64url)<input required maxLength={43} minLength={43} autoComplete="off" value={key} disabled={busy} onChange={e=>setKey(e.target.value)}/></label><label>External approval reference<input required minLength={6} maxLength={80} value={reference} disabled={busy} onChange={e=>setReference(e.target.value)}/></label><button className="primary" type="submit" disabled={busy}>Propose device pairing</button></form>
 {data.results?.map(d=><article key={d.id} className="handover-review-note"><strong>{d.site_name} · {d.label}</strong><p>{d.state} · {d.verifier} · {d.approval_reference}</p>{(d.can_review||d.state==="active")&&<button type="button" className="secondary" disabled={busy} onClick={()=>{setSelected(d.id);setNote("");}}>Review device</button>}{selected===d.id&&<><label>Decision rationale<textarea value={note} maxLength={700} disabled={busy} onChange={e=>setNote(e.target.value)}/></label>{d.can_review&&<><button type="button" className="primary" disabled={busy||note.trim().length<10} onClick={()=>void act("approve")}>Approve pairing</button><button type="button" className="secondary" disabled={busy||note.trim().length<10} onClick={()=>void act("reject")}>Reject</button></>}{d.state==="active"&&<button type="button" className="secondary" disabled={busy||note.trim().length<10} onClick={()=>void act("revoke")}>Revoke device</button>}</>}</article>)}
 <div className="handover-pagination"><button type="button" disabled={busy||page<=1} onClick={()=>setPage(p=>p-1)}>Previous</button><button type="button" disabled={busy||page*25>=(data.total??0)} onClick={()=>setPage(p=>p+1)}>Next</button></div></>:<>
 <form className="handover-form-grid" onSubmit={e=>{e.preventDefault();void act("issue");}}><label>Recently recorded checkpoint<select required value={visit} disabled={busy} onChange={e=>{setVisit(e.target.value);setDevice("");setChallenge(null);}}><option value="">Choose checkpoint</option>{data.visits?.map(x=><option key={x.id} value={x.id} disabled={x.confirmed||!x.devices.length}>{x.site} · {x.checkpoint}{x.confirmed?" · confirmed":""}</option>)}</select></label><label>Paired verifier<select required value={device} disabled={busy} onChange={e=>{setDevice(e.target.value);setChallenge(null);}}><option value="">Choose device</option>{selectedVisit?.devices.map(d=><option key={d.id} value={d.id}>{d.label}</option>)}</select></label><button type="submit" className="primary" disabled={busy||!visit||!device}>Issue two-minute challenge</button></form>
 {challenge&&<div className="handover-review-note"><strong>Challenge expires {new Date(challenge.expires_at).toLocaleTimeString("en-GH",{timeZone:"Africa/Accra"})}</strong><p>Send the exact message to the approved external signing device. Never share account credentials or private keys.</p><textarea readOnly rows={4} aria-label="Canonical challenge message" value={challenge.message}/><button type="button" className="secondary" onClick={()=>void navigator.clipboard.writeText(challenge.message).then(()=>setNotice("Challenge copied."),()=>setError("Clipboard unavailable; select the message manually."))}>Copy challenge</button></div>}
 <PostProofTransfer key={String(orgId)+":"+String(branchId)+":"+String(manager)} challenge={challenge} disabled={busy} onResponse={response=>{setChallengeId(response.challenge);setSignature(response.signature);}}/>
 <form className="handover-form-grid" onSubmit={e=>{e.preventDefault();void act("confirm");}}><h4>Independent supervisor confirmation</h4><label>Challenge UUID<input required value={challengeId} maxLength={36} minLength={36} disabled={busy} onChange={e=>setChallengeId(e.target.value)}/></label><label>Device signature (base64url)<textarea required minLength={86} maxLength={86} value={signature} disabled={busy} onChange={e=>setSignature(e.target.value)}/></label><button type="submit" className="primary" disabled={busy}>Confirm signed challenge</button></form><button type="button" className="secondary" disabled={busy} onClick={()=>setRevision(x=>x+1)}>Refresh eligible visits</button></>)}</>}
 </section>;
}
