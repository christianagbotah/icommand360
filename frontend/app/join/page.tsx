"use client";
import { useEffect, useState } from "react";
import { ArrowRight, CheckCircle2, CircleAlert, KeyRound, LockKeyhole, ShieldCheck } from "lucide-react";

function csrfCookie(){
  const match=typeof document==="undefined"?null:document.cookie.match(/(?:^|; )csrftoken=([^;]*)/);
  return match?decodeURIComponent(match[1]):"";
}
export default function JoinPage(){
  const [token,setToken]=useState<string|null>(null);
  const [username,setUsername]=useState("");
  const [password,setPassword]=useState("");
  const [repeat,setRepeat]=useState("");
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [complete,setComplete]=useState(false);
  useEffect(()=>{
    const params=new URLSearchParams(
      window.location.hash.startsWith("#token=")?window.location.hash.slice(1):window.location.search.slice(1)
    );
    const value=params.get("token")||"";
    setToken(value);
    // Avoid retaining sensitive invitation tokens in browsing history and referrers.
    window.history.replaceState(null,"","/join");
  },[]);
  async function submit(event:React.FormEvent){
    event.preventDefault();
    setError("");
    if(!token){setError("The invitation link is missing or has expired.");return;}
    if(password!==repeat){setError("Passwords do not match.");return;}
    if(password.length<12){setError("Choose a password of at least 12 characters.");return;}
    setBusy(true);
    try{
      await fetch("/api/v1/auth/csrf/",{credentials:"same-origin"});
      const result=await fetch("/api/v1/branch-invitations/accept/",{
        method:"POST",credentials:"same-origin",
        headers:{"Content-Type":"application/json","X-CSRFToken":csrfCookie()},
        body:JSON.stringify({token,username,password}),
      });
      const data=await result.json();
      if(!result.ok){
        const msg=typeof data.detail==="string"?data.detail:
          Object.entries(data).map(([k,v])=>`${k}: ${Array.isArray(v)?v.join(", "):String(v)}`).join(" · ");
        throw new Error(msg||"Unable to accept the invitation.");
      }
      setToken(null);setPassword("");setRepeat("");setComplete(true);
    }catch(e){setError(e instanceof Error?e.message:"Unable to accept invitation.");}
    finally{setBusy(false);}
  }
  return <main className="join-page">
    <section className="join-panel"><div className="join-mark"><ShieldCheck size={27}/></div>
      <div className="join-eyebrow">iCOMMAND360 · BRANCH ACCESS</div>
      {complete?<><CheckCircle2 size={37} className="join-success-icon"/><h1>Your account is ready.</h1>
        <p>Your access has been assigned only to the branch and permission profile approved by head office.</p>
        <a href="/" className="primary join-signin">Go to secure sign-in <ArrowRight size={18}/></a>
      </>:<><h1>Set up your secure account.</h1><p>Create your own credentials to join your company's iCommand360 branch workspace.</p>
        {token===""&&<div className="form-error"><CircleAlert size={17}/> No invitation token was supplied.</div>}
        <form className="join-form" onSubmit={submit}>
          <label>Username<input required autoComplete="username" minLength={3} maxLength={40}
            pattern="[A-Za-z0-9._-]{3,40}" value={username} onChange={e=>setUsername(e.target.value)}
            placeholder="e.g. first.last"/></label>
          <label>Strong password<input required type="password" minLength={12} autoComplete="new-password"
            value={password} onChange={e=>setPassword(e.target.value)} placeholder="At least 12 characters"/></label>
          <label>Confirm password<input required type="password" minLength={12} autoComplete="new-password"
            value={repeat} onChange={e=>setRepeat(e.target.value)} placeholder="Repeat your password"/></label>
          {error&&<div className="form-error"><CircleAlert size={17}/>{error}</div>}
          <button className="primary" type="submit" disabled={!token||busy}>
            {busy?"Creating secure account…":"Accept invitation"}<ArrowRight size={18}/></button>
        </form>
        <div className="join-security"><LockKeyhole size={17}/><span>Links expire in 48 hours and can only be used once. No password is provided by email.</span></div>
      </>}
    </section>
    <footer className="join-footer">iCommand360 · Restricted business operations access</footer>
  </main>;
}
