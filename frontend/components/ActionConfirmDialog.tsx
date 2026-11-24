"use client";

import {useEffect,useId,useRef,type KeyboardEvent,type ReactNode} from "react";
import {createPortal} from "react-dom";
import {AlertTriangle,CheckCircle2,ShieldCheck,X} from "lucide-react";

type ConfirmTone="standard"|"caution"|"danger";
type Props={
  title:string;
  description:string;
  confirmLabel:string;
  onConfirm:()=>void;
  onCancel:()=>void;
  busy?:boolean;
  tone?:ConfirmTone;
  details?:ReactNode;
  error?:string;
};

export default function ActionConfirmDialog({
  title,description,confirmLabel,onConfirm,onCancel,
  busy=false,tone="standard",details,error,
}:Props){
  const titleId=useId();
  const descriptionId=useId();
  const cancelRef=useRef<HTMLButtonElement>(null);
  const dialogRef=useRef<HTMLElement>(null);
  const previousFocus=useRef<HTMLElement|null>(null);
  useEffect(()=>{
    previousFocus.current=document.activeElement instanceof HTMLElement?
      document.activeElement:null;
    const originalOverflow=document.body.style.overflow;
    document.body.style.overflow="hidden";
    cancelRef.current?.focus();
    return ()=>{
      document.body.style.overflow=originalOverflow;
      previousFocus.current?.focus({preventScroll:true});
    };
  },[]);

  function onKeyDown(event:KeyboardEvent<HTMLDivElement>){
    if(event.key==="Escape"){
      event.preventDefault();
      event.stopPropagation();
      if(!busy)onCancel();
      return;
    }
    if(event.key!=="Tab"||!dialogRef.current)return;
    const elements=Array.from(dialogRef.current.querySelectorAll<HTMLElement>(
      'button:not(:disabled),a[href],input:not(:disabled),select:not(:disabled),textarea:not(:disabled),[tabindex]:not([tabindex="-1"])'
    )).filter(el=>el.getClientRects().length>0);
    if(!elements.length){event.preventDefault();return;}
    const first=elements[0],last=elements[elements.length-1];
    if(event.shiftKey&&(document.activeElement===first||!dialogRef.current.contains(document.activeElement))){
      event.preventDefault();last.focus();
    }else if(!event.shiftKey&&(document.activeElement===last||!dialogRef.current.contains(document.activeElement))){
      event.preventDefault();first.focus();
    }
  }

  if(typeof document==="undefined")return null;
  return createPortal(
    <div className="ic-confirm-backdrop" role="presentation"
      onMouseDown={event=>{
        if(event.target===event.currentTarget&&!busy)onCancel();
      }}
      onKeyDown={onKeyDown}>
      <section ref={dialogRef} className={`ic-confirm-dialog ic-confirm-${tone}`}
        role="alertdialog" aria-modal="true"
        aria-labelledby={titleId} aria-describedby={descriptionId}
        aria-busy={busy}>
        <header className="ic-confirm-header">
          <span className="ic-confirm-symbol">
            {tone==="danger"?<AlertTriangle size={23}/>:
              tone==="caution"?<ShieldCheck size={23}/>:<CheckCircle2 size={23}/>}
          </span>
          <button type="button" className="ic-confirm-dismiss"
            aria-label="Cancel and close confirmation" onClick={onCancel}
            disabled={busy}><X size={19}/></button>
        </header>
        <div className="ic-confirm-body">
          <h2 id={titleId}>{title}</h2>
          <p id={descriptionId}>{description}</p>
          {details&&<div className="ic-confirm-details">{details}</div>}
          {error&&<p className="ic-confirm-error" role="alert">
            <AlertTriangle size={16}/>{error}
          </p>}
        </div>
        <footer className="ic-confirm-footer">
          <button ref={cancelRef} type="button" className="ic-confirm-cancel"
            onClick={onCancel} disabled={busy}>Cancel</button>
          <button type="button" className="ic-confirm-approve"
            onClick={onConfirm} disabled={busy}
            aria-label={confirmLabel}>
            {busy?"Saving…":confirmLabel}
          </button>
        </footer>
        <span className="ic-confirm-footnote">
          <ShieldCheck size={14}/> The application records actions only after server validation.
        </span>
      </section>
    </div>,document.body
  );
}
