"use client";
import { useEffect, useRef, useState } from "react";
import { ArrowUpRight, Check, CheckCircle2, CircleAlert, Eye, Globe2, LockKeyhole, Palette, Plus, Save, Shield, SwatchBook, Trash2 } from "lucide-react";
import WebsiteCanvas, { type Branding, type WebsiteTemplate, siteTemplates } from "./WebsiteCanvas";

import {themeTokens} from "../lib/brandTheme";
import {useConfirmAction} from "./ConfirmationProvider";

const palettes = [
  { name:"Evergreen & Navy",accent:"#0E827D",sidebar:"#15263A",highlight:"#EAC280"},
  { name:"Royal Navy",accent:"#2459AC",sidebar:"#15274B",highlight:"#E8BC61"},
  { name:"Graphite & Gold",accent:"#AF8745",sidebar:"#20232B",highlight:"#F0D8A4"},
  { name:"Burgundy Command",accent:"#9E3848",sidebar:"#2C1F30",highlight:"#E5B889"},
  { name:"Slate & Sky",accent:"#3282AF",sidebar:"#1F3342",highlight:"#95DAE8"},
];
const hex=(str:string)=>/^#[0-9a-fA-F]{6}$/.test(str);
function getCookie(name:string):string {
  if(typeof document==="undefined")return "";
  const match=document.cookie.match(new RegExp("(?:^|; )"+name+"=([^;]*)"));
  return match?decodeURIComponent(match[1]):"";
}
type Props = { orgId:number; initial:Branding|null; editable:boolean; onSaved:(next:Branding)=>void };
type Tab = "portal" | "website";
export default function AppearanceStudio({orgId,initial,editable,onSaved}:Props) {
  const confirm=useConfirmAction();
  const saveLock=useRef(false);
  const [draft,setDraft]=useState<Branding|null>(initial);
  const [tab,setTab]=useState<Tab>("portal");
  const [saving,setSaving]=useState(false);
  const [error,setError]=useState("");
  const [success,setSuccess]=useState("");
  useEffect(()=>{setDraft(initial);setError("");setSuccess("");},[initial,orgId]);
  const set=(k:keyof Branding,v:string|boolean)=>{
    setDraft(prev=>prev?{...prev,[k]:v}:prev);
    setSuccess("");
  };
  const addService=()=>{
    setDraft(prev=>prev&&prev.website_services.length<6?{...prev,website_services:[
      ...prev.website_services,{title:"",description:""}
    ]}:prev);
    setSuccess("");
  };
  const updateService=(index:number,key:"title"|"description",value:string)=>{
    setDraft(prev=>prev?{...prev,website_services:prev.website_services.map((svc,i)=>
      i===index?{...svc,[key]:value}:svc
    )}:prev);
    setSuccess("");
  };
  const removeService=(index:number)=>{
    setDraft(prev=>prev?{...prev,website_services:prev.website_services.filter((_,i)=>i!==index)}:prev);
    setSuccess("");
  };
  if(!draft)return <div className="panel appearance-loading">Loading organization branding…</div>;
  const changed = initial ? JSON.stringify({...draft,updated_at:""})!==JSON.stringify({...initial,updated_at:""}) : false;
  async function save() {
    if(!editable||!draft||saveLock.current)return;
    saveLock.current=true;
    setError("");setSaving(true);setSuccess("");
    const keys = [
      "display_name","short_name","logo_url","portal_accent","portal_sidebar",
      "portal_highlight","website_template","website_primary","website_secondary",
      "website_hero_title","website_tagline","website_services","website_email","website_phone","website_published"
    ] as const;
    for(const key of ["portal_accent","portal_sidebar","portal_highlight","website_primary","website_secondary"] as const){
      if(!hex(draft[key])){setError("Please use a valid six-digit hex color such as #0E827D.");setSaving(false);saveLock.current=false;return;}
    }
    if(draft.website_services.some(service=>!service.title.trim()||service.title.length>65||service.description.length>180)){
      setError("Every website service needs a short title (max 65 characters) and a description of at most 180 characters.");
      setSaving(false);return;
    }
    const payload={...Object.fromEntries(keys.map(key=>[key,draft[key]])),expected_updated_at:initial?.updated_at??null};
    try{
      if(draft.website_published&&!initial?.website_published&&!(await confirm({title:"Publish company website",description:"The entered marketing content, contact details and logo will become public. Confirm that you are authorized to publish them.",confirmLabel:"Publish website",tone:"caution"})))return;
      const response=await fetch(`/api/v1/branding/?organisation_id=${orgId}`,{
        method:"PATCH",credentials:"same-origin",
        headers:{"Content-Type":"application/json","X-CSRFToken":getCookie("csrftoken")},
        body:JSON.stringify(payload),
      });
      const result:Branding|Record<string,unknown>=await response.json();
      if(!response.ok){
        const err=result as Record<string,unknown>;
        throw new Error(Object.entries(err).map(([k,v])=>`${k}: ${Array.isArray(v)?v.join(", "):String(v)}`).join(" · ")||"Unable to save");
      }
      onSaved(result as Branding);
      setSuccess("Organization branding has been saved.");
    }catch(e){setError(e instanceof Error?e.message:"Update failed");}
    finally{setSaving(false);saveLock.current=false;}
  }
  const portalPreview=themeTokens(draft) as React.CSSProperties;

  return <div className="studio-root">
    <div className="studio-intro"><div className="studio-intro-icon"><SwatchBook size={25}/></div><div>
      <h2>A workspace as distinctive as your company.</h2>
      <p>iCommand360's shared ERP remains the same while each organization controls its colors, identity and public website presentation.</p>
    </div><span className="studio-company">{draft.organisation_name}</span></div>
    <div className="studio-tabs"><button onClick={()=>setTab("portal")} className={tab==="portal"?"selected":""}><Palette size={17}/> Portal branding</button>
      <button onClick={()=>setTab("website")} className={tab==="website"?"selected":""}><Globe2 size={17}/> Website studio</button></div>
    {!editable&&<div className="studio-readonly"><LockKeyhole size={17}/> Your account can preview the identity, but only an organization administrator or executive may change it.</div>}
    {tab==="portal"?<div className="studio-grid">
      <section className="panel studio-editor"><h3>Organization identity</h3><p className="studio-sub">Customize how your company appears in the management portal.</p>
        <div className="studio-fields two">
          <label>Display name<input value={draft.display_name} disabled={!editable||saving} maxLength={120} onChange={e=>set("display_name",e.target.value)} placeholder={draft.organisation_name}/></label>
          <label>Short name<input value={draft.short_name} disabled={!editable||saving} maxLength={40} onChange={e=>set("short_name",e.target.value)} placeholder="e.g. Your Security Co"/></label>
          <label className="wide">Company logo — HTTPS image URL<input value={draft.logo_url} disabled={!editable||saving} onChange={e=>set("logo_url",e.target.value)} placeholder="https://company.example/assets/logo.png"/></label>
        </div>
        <h3 className="studio-section-title">Portal color schemes</h3>
        <p className="studio-sub">Apply a palette then fine-tune each color.</p>
        <div className="palette-grid">{palettes.map(p=><button key={p.name} disabled={!editable||saving} type="button"
          aria-pressed={draft.portal_accent===p.accent&&draft.portal_sidebar===p.sidebar&&draft.portal_highlight===p.highlight} className="palette-preset" onClick={()=>setDraft(v=>v?{...v,portal_accent:p.accent,portal_sidebar:p.sidebar,portal_highlight:p.highlight}:v)}>
          <span className="palette-chips"><i style={{background:p.sidebar}}/><i style={{background:p.accent}}/><i style={{background:p.highlight}}/></span><small>{p.name}</small></button>)}</div>
        <div className="studio-fields triple">
          {([
            ["portal_accent","Accent color"],["portal_sidebar","Sidebar color"],["portal_highlight","Highlight color"]
          ] as const).map(([key,label])=><label key={key}>{label}
            <div className="color-field"><input type="color" disabled={!editable||saving} value={hex(draft[key])?draft[key]:"#000000"} onChange={e=>set(key,e.target.value)}/>
              <input value={draft[key]} disabled={!editable||saving} maxLength={7} onChange={e=>set(key,e.target.value)}/></div>
          </label>)}
        </div>
      </section>
      <section className="panel studio-preview"><h3>Live portal preview</h3><p className="studio-sub">Your company's colors update here before saving.</p>
        <div className="portal-preview-canvas" style={portalPreview}><aside><div className="mock-logo">
          {draft.logo_url.startsWith("https://")?<img src={draft.logo_url} alt="Preview logo" referrerPolicy="no-referrer"/>:<Shield size={23}/>}
          <strong>{draft.short_name||draft.display_name||draft.organisation_name}</strong></div>
          <div className="mock-subtitle">SECURITY MANAGEMENT</div><div className="mock-active"><Shield size={17}/> Command overview</div><div className="mock-link">Workforce</div><div className="mock-link">Client sites</div><div className="mock-link">Contracts</div></aside>
          <div className="mock-main"><div className="mock-top">iCommand360 <span>SECURE WORKSPACE</span></div>
            <h4>Command overview</h4><p>Every person, every site, one command.</p>
            <div className="mock-metrics"><div><span>Active personnel</span><strong>—</strong></div><div><span>Active sites</span><strong>—</strong></div></div>
            <div className="mock-chart"><span>WORKFORCE BY REGION</span><div><i style={{width:"67%"}}/></div><div><i style={{width:"43%"}}/></div></div>
          </div></div>
        <div className="studio-footnote"><Eye size={15}/> Preview only — no real workforce figures shown.</div>
      </section>
    </div>:<div className="studio-grid website-studio-grid">
      <section className="panel studio-editor"><h3>Choose a website template</h3><p className="studio-sub">Switch layouts without changing any of your ERP data.</p>
        <div className="template-grid">{siteTemplates.map(t=><button key={t.id} type="button" disabled={!editable||saving}
          aria-pressed={draft.website_template===t.id} className={`template-choice ${draft.website_template===t.id?"chosen":""}`} onClick={()=>set("website_template",t.id)}>
            <span className={`template-mini mini-${t.id}`}><span/><i/><b/></span><strong>{t.title}</strong><small>{t.subtitle}</small>
            {draft.website_template===t.id&&<CheckCircle2 size={18} className="template-check"/>}</button>)}</div>
        <h3 className="studio-section-title">Website colors</h3>
        <div className="studio-fields two">{([
          ["website_primary","Primary color"],["website_secondary","Secondary color"]
        ] as const).map(([key,label])=><label key={key}>{label}<div className="color-field">
          <input type="color" disabled={!editable||saving} value={hex(draft[key])?draft[key]:"#000000"} onChange={e=>set(key,e.target.value)}/>
          <input maxLength={7} disabled={!editable||saving} value={draft[key]} onChange={e=>set(key,e.target.value)}/></div></label>)}</div>
        <h3 className="studio-section-title">Public website content</h3>
        <div className="studio-fields">
          <label>Hero headline<input disabled={!editable||saving} value={draft.website_hero_title} maxLength={160} placeholder="Protecting what matters most." onChange={e=>set("website_hero_title",e.target.value)}/></label>
          <label>Tagline / introduction<textarea disabled={!editable||saving} rows={3} maxLength={240} value={draft.website_tagline} onChange={e=>set("website_tagline",e.target.value)}/></label>
          <div className="website-service-editor"><div className="service-editor-title"><strong>Company services</strong>
            <button className="secondary" disabled={!editable||saving||draft.website_services.length>=6} onClick={addService} type="button"><Plus size={14}/> Add service</button>
          </div><p>Enter up to six services. Only services entered here will appear on the published website.</p>
            {(draft.website_services||[]).length===0&&<div className="empty-services-msg">No company services added yet.</div>}
            {(draft.website_services||[]).map((service,index)=><div className="service-edit-item" key={index}>
              <div><strong>Service {index+1}</strong><button type="button" disabled={!editable||saving} onClick={()=>removeService(index)} aria-label="Remove service"><Trash2 size={16}/></button></div>
              <label>Service title<input disabled={!editable||saving} maxLength={65} placeholder="e.g. Professional guarding" value={service.title} onChange={e=>updateService(index,"title",e.target.value)}/></label>
              <label>Short description<textarea disabled={!editable||saving} maxLength={180} rows={2} placeholder="Briefly describe this service..." value={service.description} onChange={e=>updateService(index,"description",e.target.value)}/></label>
            </div>)}
          </div>
          <label>Public contact email<input type="email" disabled={!editable||saving} value={draft.website_email} onChange={e=>set("website_email",e.target.value)}/></label>
          <label>Public phone number<input disabled={!editable||saving} maxLength={55} value={draft.website_phone} onChange={e=>set("website_phone",e.target.value)}/></label>
        </div>
        <div className="publish-toggle"><div><strong>Publish company website</strong><span>Off by default. Publishing makes only these marketing fields accessible; internal ERP records remain private.</span></div>
          <label className="switch"><input type="checkbox" disabled={!editable||saving} aria-label="Publish company website" checked={draft.website_published} onChange={e=>set("website_published",e.target.checked)}/><span/></label></div>
        <div className="studio-footnote"><LockKeyhole size={15}/> Domain mapping, full CMS editing, legal pages and public SEO require later setup.</div>
      </section>
      <section className="panel studio-preview"><div className="web-preview-header"><div><h3>Website live preview</h3><p className="studio-sub">Appearance and content update instantly.</p></div>
        <span className="preview-state">{draft.website_published?"PUBLISH SWITCH ON":"NOT PUBLISHED"}</span></div>
        <div className="studio-web-preview"><WebsiteCanvas branding={draft} compact/></div>
        <div className="studio-footnote"><Globe2 size={15}/> This preview does not publish anything until you save.</div>
      </section>
    </div>}
    {error&&<div className="form-error studio-response"><CircleAlert size={18}/>{error}</div>}
    {success&&<div className="studio-success"><CheckCircle2 size={18}/>{success}</div>}
    <div className="studio-actions"><div><Shield size={17}/> The database and security rules remain independent of company appearance.</div>
      <button className="primary" disabled={!editable||saving||!changed} onClick={save}><Save size={18}/>{saving?"Saving…":"Save company appearance"}</button></div>
  </div>;
}
