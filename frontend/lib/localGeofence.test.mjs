import assert from "node:assert/strict";
import {test} from "node:test";
import {assessFence,distanceMetres} from "./localGeofence.ts";
const now=1900000000000;
const fence={latitude:0,longitude:0,radius_m:100,max_accuracy_m:50};
const position={latitude:0,longitude:0,accuracy:5,timestamp:now};
test("accuracy envelope distinguishes inside, outside and boundary uncertainty",()=>{
 assert.equal(assessFence(fence,position,now),"inside_estimate");
 assert.equal(assessFence(fence,{...position,longitude:0.002},now),"outside_estimate");
 assert.equal(assessFence(fence,{...position,longitude:0.0009,accuracy:20},now),"uncertain");
});
test("stale, invalid and excessively inaccurate readings are uncertain",()=>{
 for(const change of [{accuracy:0},{accuracy:51},{accuracy:NaN},{latitude:91},{longitude:Infinity},{timestamp:now-30001},{timestamp:now+1001}]){
  assert.equal(assessFence(fence,{...position,...change},now),"uncertain");
 }
 assert.equal(assessFence({...fence,radius_m:0},position,now),"uncertain");
});
test("distance handles the antimeridian and identical points",()=>{
 assert.equal(distanceMetres(position,position),0);
 const across=distanceMetres({latitude:0,longitude:179.999},{latitude:0,longitude:-179.999});
 assert.ok(across>220&&across<225,across);
 assert.ok(Number.isNaN(distanceMetres(position,{latitude:100,longitude:0})));
});
