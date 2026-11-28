import assert from 'node:assert/strict';
import { test } from 'node:test';
import { openVault, saveVault, discardVault, hasVault } from './offlineQueueVault.ts';

// Browser APIs are simulated; AES-GCM/PBKDF2 execute using real Web Crypto.
const storage=new Map(),locks=new Map();
Object.defineProperty(globalThis,'window',{value:{isSecureContext:true},configurable:true});
Object.defineProperty(globalThis,'localStorage',{value:{getItem:k=>storage.get(k)??null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},configurable:true});
Object.defineProperty(globalThis,'navigator',{value:{locks:{request(k,fn){const result=(locks.get(k)??Promise.resolve()).then(fn);locks.set(k,result.catch(()=>{}));return result;}}},configurable:true});
const pass='synthetic-private-passphrase',scope='synthetic-user:branch-1';

test('encrypts, restores, and rotates IV without plaintext',async()=>{
  const slot='roundtrip';const {vault}=await openVault(slot,scope,pass);
  assert.equal(hasVault(slot),false);const data=[{note:'synthetic report marker'}];
  await saveVault(vault,data);const first=storage.get(slot);
  assert.ok(!first.includes('synthetic report marker'));assert.ok(!first.includes(scope));assert.ok(!first.includes(pass));
  const reopened=await openVault(slot,scope,pass);assert.deepEqual(reopened.data,data);
  await saveVault(reopened.vault,data);assert.notDeepEqual(JSON.parse(first).iv,JSON.parse(storage.get(slot)).iv);
});
test('wrong passphrase and wrong scope fail closed',async()=>{
  const slot='scope';const {vault}=await openVault(slot,scope,pass);await saveVault(vault,[1]);
  await assert.rejects(openVault(slot,scope,'wrong-synthetic-passphrase'));
  await assert.rejects(openVault(slot,'different-user',pass),/another account/);
});
test('tampering fails authentication',async()=>{
  const slot='tamper';const {vault}=await openVault(slot,scope,pass);await saveVault(vault,[1]);
  const envelope=JSON.parse(storage.get(slot));envelope.cipher[0]^=1;storage.set(slot,JSON.stringify(envelope));
  await assert.rejects(openVault(slot,scope,pass));
});
test('stale writer and stale discard cannot replace newer data',async()=>{
  const slot='race';const {vault}=await openVault(slot,scope,pass);await saveVault(vault,[1]);
  const a=await openVault(slot,scope,pass),b=await openVault(slot,scope,pass);const stale=b.vault.raw;
  const results=await Promise.allSettled([saveVault(a.vault,[2]),saveVault(b.vault,[3])]);
  assert.equal(results.filter(x=>x.status==='fulfilled').length,1);
  await assert.rejects(discardVault(slot,stale),/another tab/);
  const current=await openVault(slot,scope,pass);assert.deepEqual(current.data,[2]);
  await discardVault(slot,current.vault.raw);assert.equal(hasVault(slot),false);
});
test('expiry prevents writes and restoration',async()=>{
  const slot='expiry';const {vault}=await openVault(slot,scope,pass);await saveVault(vault,[1]);
  vault.expires=Date.now()-1;await assert.rejects(saveVault(vault,[2]),/expired/);
  const envelope=JSON.parse(storage.get(slot));envelope.expires=Date.now()-1;storage.set(slot,JSON.stringify(envelope));
  await assert.rejects(openVault(slot,scope,pass),/expired/);
});
test('weak passphrase and unsupported browser are rejected',async()=>{
  await assert.rejects(openVault('weak',scope,'short'),/passphrase/);
  window.isSecureContext=false;try{await assert.rejects(openVault('unsafe',scope,pass),/secure browser/);}finally{window.isSecureContext=true;}
});
