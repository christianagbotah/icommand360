import assert from "node:assert/strict";
import {test} from "node:test";
import {contrast,readableInk,themeTokens,safeColor} from "./brandTheme.ts";
test("tokens are isolated and reject malformed CSS values",()=>{
 const one=themeTokens({portal_accent:"#FFD700",portal_sidebar:"#FFFFFF"});
 const two=themeTokens({portal_accent:"#132139",portal_sidebar:"url(invalid)"});
 assert.equal(one["--brand-accent"],"#FFD700");assert.equal(two["--brand-sidebar"],"#15263A");
 assert.equal(themeTokens(null)["--brand-accent"],"#0E827D");
 assert.equal(safeColor("red;display:none","#123456"),"#123456");
});
test("black or white foreground reaches at least 4.5:1 across a representative color grid",()=>{
 for(let r=0;r<=255;r+=17)for(let g=0;g<=255;g+=17)for(let b=0;b<=255;b+=17){
   const color="#"+[r,g,b].map(v=>v.toString(16).padStart(2,"0")).join("");
   assert.ok(contrast(color,readableInk(color))>=4.5,color);
 }
});
