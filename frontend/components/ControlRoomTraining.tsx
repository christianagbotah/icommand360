"use client";
import {useState} from "react";

const scenarios=[
  {title:"Overdue patrol report",severity:"Medium",description:"A fictional scheduled patrol has no recorded completion. The operator receives an internal exception.",choices:["Record an independently reviewed exception and contact the authorized supervisor.","Mark the officer absent and change payroll immediately.","Close the exception without recording a reason."],correct:0,feedback:"Review the recorded exception and document follow-up. Missing timestamps do not establish absence."},
  {title:"Responder declines assignment",severity:"High",description:"A fictional responder declines a digital task. Another authorized officer has capacity.",choices:["Mark the declined task as accepted.","Review available authorized responders, record reassignment and await acceptance.","Treat the original assignment as proof of arrival."],correct:1,feedback:"Reassignment needs an authorized candidate, a documented reason and the new responder’s explicit acceptance."},
  {title:"Uncertain equipment condition",severity:"Medium",description:"A fictional handover contains conflicting reports about the condition of a tagged radio.",choices:["Erase the outgoing officer’s statement.","Transfer custody automatically.","Keep both reports, quarantine where appropriate and arrange independent review."],correct:2,feedback:"Preserve the original declarations and record the independent decision. A digital report is not physical verification."},
  {title:"Client asks for incident details",severity:"Low",description:"A fictional client asks for internal incident records without an approved sharing agreement.",choices:["Confirm contractual access and privacy authorization before sharing any approved information.","Send the entire internal case history.","Publish internal notes on the public website."],correct:0,feedback:"Only share approved information through authorized channels after checking contractual permissions and privacy."},
] as const;
export default function ControlRoomTraining(){
  const [open,setOpen]=useState(false),[index,setIndex]=useState(0),[answer,setAnswer]=useState<number|null>(null),[score,setScore]=useState(0),[finished,setFinished]=useState(false);
  const item=scenarios[index];
  function choose(i:number){if(answer!==null)return;setAnswer(i);if(i===item.correct)setScore(s=>s+1);}
  function next(){if(answer===null)return;if(index+1===scenarios.length){setFinished(true);return;}setIndex(i=>i+1);setAnswer(null);}
  function reset(){setIndex(0);setAnswer(null);setScore(0);setFinished(false);}
  return <section className="handover-start panel" aria-label="Synthetic operator training">
    <h4>Operator training · synthetic exercises only</h4><button type="button" className="secondary" aria-expanded={open} onClick={()=>setOpen(!open)}>{open?"Hide training":"Open training drills"}</button>
    {open&&<><p>Practice decisions using fictional scenarios. Answers stay in this open page. No live incidents, alerts, assignments or client records are created.</p>
    {finished?<><h5>Training complete</h5><p role="status">{score} of {scenarios.length} decisions correct. This is practice, not professional certification.</p><button type="button" className="primary" onClick={reset}>Restart training</button></>:<article className="handover-review-note">
      <small>Exercise {index+1} of {scenarios.length} · Example severity: {item.severity}</small><h5>{item.title}</h5><p>{item.description}</p>
      <fieldset><legend>Choose the appropriate internal action</legend>{item.choices.map((option,i)=><button type="button" className="secondary" key={i} disabled={answer!==null} onClick={()=>choose(i)}>{option}</button>)}</fieldset>
      {answer!==null&&<><p role="status"><strong>{answer===item.correct?"Correct":"Review required"}</strong> · {item.feedback}</p><button type="button" className="primary" onClick={next}>{index+1===scenarios.length?"View practice result":"Next exercise"}</button></>}
    </article>}</>}
  </section>;
}
