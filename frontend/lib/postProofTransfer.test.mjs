import assert from "node:assert/strict";
import {test} from "node:test";
import {parseSignedResponse} from "./postProofTransfer.ts";
const challenge="12345678-1234-4234-9234-123456789012";
const valid={challenge,domain:"icommand360.post-proof.response.v1",signature:"A".repeat(86)};
const text=JSON.stringify(valid);
test("canonical response imports exact challenge and signature",()=>{
 assert.deepEqual(parseSignedResponse(text),valid);
 assert.deepEqual(parseSignedResponse(text+"\n"),valid);
});
test("malformed, oversized, foreign and duplicate-field input refused",()=>{
 for(const raw of ["", "{}", "[]", " ".repeat(513), text.replace(".response.",".request."),
  text.replace("4234","1234"), text.replace("9234","7234"), text.replace("A".repeat(86),"A".repeat(85)+"B"),
  text.replace('"domain":','"extra":0,"domain":'),text.replace('"challenge":','"challenge":"other","challenge":'),JSON.stringify(valid,null,2)]){
   assert.throws(()=>parseSignedResponse(raw),undefined,raw);
 }
});
