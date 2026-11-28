import assert from "node:assert/strict";
import {test} from "node:test";
import {createWriteGate,isDraft,isByteArray} from "./handoverDraftSafety.ts";
test("explicit retry-id persistence supersedes an in-flight autosave and blocks new autosaves",()=>{
 const gate=createWriteGate();const auto=gate.begin(false);const explicit=gate.begin(true);
 assert.equal(gate.valid(auto),false);assert.equal(gate.valid(explicit),true);
 assert.equal(gate.begin(false),null);assert.throws(()=>gate.begin(true));
 gate.finish(auto);assert.equal(gate.begin(false),null);
 gate.finish(explicit);assert.notEqual(gate.begin(false),null);
});
test("discard/scope invalidation prevents late async encryption writes",()=>{
 const gate=createWriteGate();const old=gate.begin(true);gate.invalidate();
 const current=gate.begin(true);assert.equal(gate.valid(old),false);
 gate.finish(old);assert.equal(gate.begin(false),null);assert.equal(gate.valid(current),true);
});
test("recovery rejects malformed identifiers, oversized text, quantities and bytes",()=>{
 const valid={outgoing:1,incoming:2,summary:"Synthetic report",incidentNotes:"",equipment:[{name:"Radio",quantity:1,condition:"good",note:""}],submissionId:"12345678-1234-4234-8234-123456789abc"};
 assert.equal(isDraft(valid),true);
 for(const invalid of [{...valid,outgoing:-1},{...valid,submissionId:"fake"},{...valid,summary:"x".repeat(2001)},{...valid,equipment:[{...valid.equipment[0],quantity:10001}]},{...valid,equipment:[{...valid.equipment[0],condition:"other"}]}])assert.equal(isDraft(invalid),false);
 assert.equal(isByteArray([0,255],2),true);assert.equal(isByteArray([0,256],2),false);assert.equal(isByteArray([1.5],1),false);
});
