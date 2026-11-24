"use client";

import {
  createContext,useCallback,useContext,useEffect,
  useRef,useState,type ReactNode,
} from "react";
import ActionConfirmDialog from "./ActionConfirmDialog";

export type ConfirmOptions={
  title:string;
  description:string;
  confirmLabel:string;
  tone?:"standard"|"caution"|"danger";
  details?:ReactNode;
};
type AskConfirmation=(options:ConfirmOptions)=>Promise<boolean>;

const ConfirmationContext=createContext<AskConfirmation|null>(null);

/**
 * One accessible confirmation surface across the app. A repeated prompt
 * cancels the older request; leaving the workspace cancels pending prompts.
 * The Promise resolves only after an explicit user interaction.
 */
export function ConfirmationProvider({children}:{children:ReactNode}){
  const [current,setCurrent]=useState<ConfirmOptions|null>(null);
  const resolvePending=useRef<((result:boolean)=>void)|null>(null);
  const ask=useCallback<AskConfirmation>(options=>new Promise(resolve=>{
    resolvePending.current?.(false);
    resolvePending.current=resolve;
    setCurrent(options);
  }),[]);
  const settle=useCallback((confirmed:boolean)=>{
    const done=resolvePending.current;
    resolvePending.current=null;
    setCurrent(null);
    done?.(confirmed);
  },[]);
  useEffect(()=>()=>{
    resolvePending.current?.(false);
    resolvePending.current=null;
  },[]);

  return <ConfirmationContext.Provider value={ask}>
    {children}
    {current&&<ActionConfirmDialog
      title={current.title}
      description={current.description}
      confirmLabel={current.confirmLabel}
      tone={current.tone}
      details={current.details}
      onCancel={()=>settle(false)}
      onConfirm={()=>settle(true)}
    />}
  </ConfirmationContext.Provider>;
}

export function useConfirmAction():AskConfirmation{
  const confirm=useContext(ConfirmationContext);
  if(!confirm){
    throw new Error("ConfirmationProvider is required around this workspace.");
  }
  return confirm;
}
