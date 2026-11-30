type Equipment={name:string;quantity:number;condition:"good"|"worn"|"faulty"|"missing";note:string};
export type Draft={outgoing:number|null;incoming:number|null;summary:string;incidentNotes:string;equipment:Equipment[];submissionId:string|null};
const uuid4=/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const id=(v:unknown)=>v===null||(typeof v==="number"&&Number.isSafeInteger(v)&&v>0);
const bounded=(v:unknown,max:number)=>typeof v==="string"&&v.length<=max;
export function isDraft(value:unknown):value is Draft{
  if(!value||typeof value!=="object")return false;
  const d=value as Record<string,unknown>;
  return id(d.outgoing)&&id(d.incoming)&&bounded(d.summary,2000)&&bounded(d.incidentNotes,2000)
    &&(d.submissionId===null||(typeof d.submissionId==="string"&&uuid4.test(d.submissionId)))
    &&Array.isArray(d.equipment)&&d.equipment.length<=20&&d.equipment.every(v=>{
      if(!v||typeof v!=="object")return false;
      const e=v as Record<string,unknown>;
      return bounded(e.name,100)&&bounded(e.note,200)&&typeof e.quantity==="number"
        &&Number.isSafeInteger(e.quantity)&&e.quantity>=1&&e.quantity<=10000
        &&typeof e.condition==="string"&&["good","worn","faulty","missing"].includes(e.condition);
    });
}
export function isByteArray(value:unknown,min:number,max=min):value is number[]{
  return Array.isArray(value)&&value.length>=min&&value.length<=max
    &&value.every(v=>Number.isInteger(v)&&v>=0&&v<=255);
}
// Exclusive explicit-save token supersedes all queued/in-flight autosaves.
// Invalidating a token (scope change, expiry, discard) makes commit impossible.
export function createWriteGate(){
  let generation=0,exclusive:number|null=null;
  return {
    begin(explicit:boolean):number|null{
      if(exclusive!==null){if(explicit)throw new Error("Another draft write is running.");return null;}
      const token=++generation;
      if(explicit)exclusive=token;
      return token;
    },
    valid(token:number):boolean{return token===generation;},
    finish(token:number){if(exclusive===token)exclusive=null;},
    invalidate(){generation++;exclusive=null;},
  };
}
