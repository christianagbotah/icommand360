"use client";

import {useCallback,useEffect,useRef,useState} from "react";
import {BellRing,CheckCheck,RefreshCw} from "lucide-react";

type Reminder={id:number;handover:number;stage:"pending_receiver"|"pending_supervisor";due_at:string;created_at:string;read_at:string|null};
type Result={results:Reminder[];unread:number;limit:number};
const root="/api/v1/shift-handovers/my-reminders/";
function csrf(){return decodeURIComponent((document.cookie.match(/(?:^|; )csrftoken=([^;]*)/)||[])[1]||"");}

export default function HandoverReminderInbox(){
  const [data,setData]=useState<Result|null>(null),[error,setError]=useState("");
  const [busy,setBusy]=useState<number|null>(null);
  const version=useRef(0);
  const refresh=useCallback(async()=>{
    const id=++version.current;
    try{
      const res=await fetch(root,{credentials:"same-origin",cache:"no-store"});
      if(!res.ok)throw new Error("Unable to load handover reminders.");
      const next=await res.json() as Result;
      if(id===version.current){setData(next);setError("");}
    }catch(e){if(id===version.current){setData(null);setError(e instanceof Error?e.message:"Reminder request failed.");}}
  },[]);
  useEffect(()=>{
    void refresh();
    const timer=setInterval(()=>{if(document.visibilityState==="visible")void refresh();},60000);
    return ()=>{clearInterval(timer);version.current++;};
  },[refresh]);
  async function mark(item:Reminder){
    if(busy!==null||item.read_at)return;
    setBusy(item.id);setError("");
    try{
      const res=await fetch(root+item.id+"/read/",{method:"POST",credentials:"same-origin",cache:"no-store",
        headers:{"Content-Type":"application/json","X-CSRFToken":csrf()},body:"{}"});
      if(!res.ok)throw new Error("Unable to mark reminder as read. Refresh to check current access.");
      await refresh();
    }catch(e){await refresh();setError(e instanceof Error?e.message:"Reminder request failed.");}
    finally{setBusy(null);}
  }
  return <section className="command-inbox panel" aria-label="My handover reminders">
    <div className="command-inbox-heading">
      <div><h3><BellRing size={19}/> My handover reminders</h3>
        <p>Outstanding reminders across your currently authorized branches.</p></div>
      <div><span className="command-inbox-unread">{data?data.unread+" unread":"—"}</span>
        <button type="button" aria-label="Refresh handover reminders" onClick={()=>void refresh()}><RefreshCw size={16}/></button></div>
    </div>
    {error&&<p className="handover-alert" role="alert">{error}</p>}
    {!data&&!error&&<p className="command-inbox-empty">Loading reminders…</p>}
    {data&&data.results.length===0&&<p className="command-inbox-empty">No outstanding handover reminders.</p>}
    {data&&<div className="command-inbox-list">
      {data.results.map(item=><article key={item.id} className={item.read_at?"read":"unread"}>
        <div><strong>Handover #{item.handover}</strong>
          <p>{item.stage==="pending_receiver"?"Incoming acknowledgment overdue":"Independent supervisor review overdue"}</p>
          <small>Due {new Date(item.due_at).toLocaleString("en-GH",{dateStyle:"medium",timeStyle:"short",timeZone:"Africa/Accra"})}</small></div>
        {item.read_at?<span>Read</span>:<button type="button" disabled={busy!==null} onClick={()=>void mark(item)}><CheckCheck size={15}/> Mark read</button>}
      </article>)}
    </div>}
    {data&&data.results.length===data.limit&&<p>Showing up to {data.limit} reminders. Check the overdue handover register for all cases.</p>}
    <p className="command-alert-disclaimer">Reading a reminder does not acknowledge, approve or verify a handover. In-app only.</p>
  </section>;
}
