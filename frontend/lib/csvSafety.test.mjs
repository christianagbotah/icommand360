import assert from "node:assert/strict";
import {test} from "node:test";
import {csvCell,csvRows} from "./csvSafety.ts";
test("spreadsheet formula prefixes and disguises are exported as text",()=>{
 for(const value of ['=1+1','+1+1','-1+1','@SUM(1,1)',' \t=1+1','\r\n=1+1','\uFEFF=1+1','\u200B=1+1','＝1+1','＋1+1','\tPlain text','\u0001text']){
   assert.equal(csvCell(value),'"'+"'"+value.replaceAll('"','""')+'"',JSON.stringify(value));
 }
});
test("record text, cedi values and quoted fields are preserved",()=>{
 assert.equal(csvCell('Accra, "Main"'),'"Accra, ""Main"""');
 assert.equal(csvCell('₵1,250.00'),'"₵1,250.00"');
 assert.equal(csvCell('−₵1,250.00'),'"−₵1,250.00"');
 assert.equal(csvCell('line one\nline two'),'"line one\nline two"');
 assert.equal(csvCell(null),'""');
 assert.equal(csvCell(1234.5),'"1234.5"');
});
test("each field is independently quoted and neutralized",()=>{
 assert.equal(csvRows([["Name","Total"],['=1+1","@SUM(1,1)','₵1,000.00']]),
   '"Name","Total"\r\n"'+"'"+'=1+1"",""@SUM(1,1)","₵1,000.00"');
});
