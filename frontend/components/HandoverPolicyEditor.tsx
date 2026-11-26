"use client";

import {useEffect,useRef,useState} from "react";
import {AlertTriangle,Clock3,RefreshCw,ShieldCheck,SlidersHorizontal} from "lucide-react";
import {useConfirmAction} from "./ConfirmationProvider";

type Policy={
  organisation:number;branch:number|null;receiver_minutes:number;supervisor_minutes:number;
  source:"branch"|"company"|"built_in";custom:boolean;can_edit:boolean;notice:string;
};
const csrf=()=>typeof document==="undefined"?"":decodeURIComponent(
  (document.cookie.match(/(?:^|; )csrftoken=([^;]*)/)||[])[1]||""
);
const sources:Record<Policy["source"],string>={
  branch:"Branch-specific policy",company:"Company default",built_in:"Built-in example",
};
const errorText=(data:unknown,defaultMessage:string)=>{
  if(!data||typeof data!=="object")return defaultMessage;
  const obj=data as Record<string,unknown>;
  if(typeof obj.detail==="string")return obj.detail;
  return Object.entries(obj).map(([k,v])=>k+": "+String(v)).join(" · ")||defaultMessage;
};
export default function HandoverPolicyEditor({
  organisation,branch,
}:{organisation:number;branch:number|null}){
  const confirm=useConfirmAction();
  const requestVersion=useRef(0);
  const [policy,setPolicy]=useState<Policy|null>(null);
  const [receiver,setReceiver]=useState("30"),[supervisor,setSupervisor]=useState("120");
  const [reason,setReason]=useState("");
  const [loading,setLoading]=useState(true),[saving,setSaving]=useState(false);
  const [error,setError]=useState(""),[notice,setNotice]=useState("");

  useEffect(()=>{
    const version=++requestVersion.current;
    setPolicy(null);setLoading(true);setSaving(false);setError("");setNotice("");setReason("");
    const params=new URLSearchParams({organisation:String(organisation)});
    if(branch!==null)params.set("branch",String(branch));
    fetch("/api/v1/shift-handovers/followup-policy/?"+params,{
      credentials:"same-origin",cache:"no-store",
    }).then(async response=>{
      const data=await response.json() as Policy;
      if(!response.ok)throw new Error(errorText(data,"Unable to load policy."));
      return data;
    }).then(data=>{
      if(version!==requestVersion.current)return;
      setPolicy(data);setReceiver(String(data.receiver_minutes));
      setSupervisor(String(data.supervisor_minutes));
    }).catch(e=>{
      if(version===requestVersion.current)setError(
        e instanceof Error?e.message:"Unable to load follow-up policy.");
    }).finally(()=>{if(version===requestVersion.current)setLoading(false)});
    return ()=>{requestVersion.current+=1};
  },[organisation,branch]);

  async function save(e:React.FormEvent){
    e.preventDefault();
    const incoming=Number(receiver),review=Number(supervisor);
    if(!Number.isInteger(incoming)||incoming<1||incoming>2880||
       !Number.isInteger(review)||review<1||review>2880||reason.trim().length<10||saving)return;
    const version=requestVersion.current;
    if(!(await confirm({
      title:"Update handover follow-up targets",
      description:"These are illustrative internal follow-up windows only. The change applies to NEW handovers and cannot rewrite any existing deadline, payroll or attendance record.",
      confirmLabel:"Save for future handovers",tone:"caution",
    })))return;
    if(version!==requestVersion.current)return;
    setSaving(true);setError("");setNotice("");
    try{
      const response=await fetch("/api/v1/shift-handovers/followup-policy/",{
        method:"POST",credentials:"same-origin",cache:"no-store",
        headers:{"Content-Type":"application/json","X-CSRFToken":csrf()},
        body:JSON.stringify({
          organisation,branch,receiver_minutes:incoming,supervisor_minutes:review,
          reason:reason.trim(),
        }),
      });
      const data=await response.json() as Policy;
      if(!response.ok)throw new Error(errorText(data,"Policy could not be saved."));
      if(version!==requestVersion.current)return;
      setPolicy(data);setReason("");setNotice(data.notice);
    }catch(e){if(version===requestVersion.current)setError(e instanceof Error?e.message:"Policy update failed.");}
    finally{if(version===requestVersion.current)setSaving(false);}
  }
  return <section className="handover-policy panel" aria-label="Handover follow-up policy">
    <header className="handover-section-head">
      <div><h3><SlidersHorizontal size={18}/> Follow-up targets</h3>
        <p>{branch?"Selected branch override":"Company-wide default"} · New handovers only</p>
      </div>
      <span className="handover-meta"><Clock3 size={14}/>
        {loading?"Loading…":policy?sources[policy.source]:"Unavailable"}
      </span>
    </header>
    <p className="handover-disclaimer"><ShieldCheck size={16}/>
      Example internal reminders, not contractual response SLAs or proof of guard presence.
      Previously submitted handovers preserve their own recorded deadlines.
    </p>
    {error&&<p className="handover-alert" role="alert"><AlertTriangle size={16}/>{error}</p>}
    {notice&&<p className="handover-ok" role="status">{notice}</p>}
    {!loading&&policy&&<form className="handover-policy-form" onSubmit={e=>void save(e)}>
      <label>Incoming officer follow-up (minutes)
        <input type="number" required min={1} max={2880} step={1}
          value={receiver} disabled={saving} onChange={e=>setReceiver(e.target.value)}/>
      </label>
      <label>Independent supervisor follow-up (minutes)
        <input type="number" required min={1} max={2880} step={1}
          value={supervisor} disabled={saving} onChange={e=>setSupervisor(e.target.value)}/>
      </label>
      <label className="handover-policy-reason">Reason for change
        <input required minLength={10} maxLength={700} value={reason}
          disabled={saving} placeholder="Explain this operating target change"
          onChange={e=>setReason(e.target.value)}/>
      </label>
      <button type="submit" className="primary" disabled={saving||
        reason.trim().length<10||!receiver||!supervisor||
        !(Number(receiver)>=1&&Number(receiver)<=2880&&Number(supervisor)>=1&&Number(supervisor)<=2880)}>
        <RefreshCw size={15}/>{saving?"Saving…":"Save policy"}
      </button>
    </form>}
  </section>;
}
