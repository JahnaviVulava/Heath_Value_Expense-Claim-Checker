import test from 'node:test'
import assert from 'node:assert/strict'
import { CLAIM_HISTORY_KEY, clearClaimHistory, loadClaimHistory, saveClaimResult } from '../src/storage/claimHistory.mjs'
import { loadProfilePhoto } from '../src/storage/profilePhoto.mjs'

class MemoryStorage { values=new Map();getItem(k){return this.values.get(k)||null}setItem(k,v){this.values.set(k,v)}removeItem(k){this.values.delete(k)} }
const result={claim_id:'C-1',decision:'REJECT',detected_issues:['B6 duplicate'],policy_rules:['B6'],explanation:'Duplicate invoice'}
const claim={claim_id:'C-1',employee_id:'E-1',employee_grade:'standard',trip_purpose:'Visit',travel_start:'2026-05-01',travel_end:'2026-05-01',vendor:'Cafe',bill_date:'2026-05-01',invoice_number:'I-1',amount:22.5,category:'meal',bill_text:'receipt secret text'}

test('saves actual result summary and minimal claim details in browser storage',()=>{
 const storage=new MemoryStorage();const saved=saveClaimResult(result,claim,storage);assert.equal(saved.saved,true)
 const loaded=loadClaimHistory(storage);assert.equal(loaded.entries.length,1);assert.equal(loaded.entries[0].decision,'REJECT');assert.equal(loaded.entries[0].amount,22.5)
 const serialized=storage.getItem(CLAIM_HISTORY_KEY);assert.doesNotMatch(serialized,/receipt secret text|employee_id|invoice_number|vendor/)
})
test('handles corrupt and unavailable localStorage gracefully',()=>{
 const storage=new MemoryStorage();storage.setItem(CLAIM_HISTORY_KEY,'invalid');assert.deepEqual(loadClaimHistory(storage),{entries:[],available:false})
 assert.equal(loadClaimHistory({getItem(){throw new Error('blocked')}}).available,false)
 assert.equal(saveClaimResult(result,claim,{getItem(){throw new Error('blocked')}}).saved,false)
})
test('clears local history explicitly',()=>{const storage=new MemoryStorage();saveClaimResult(result,claim,storage);assert.equal(clearClaimHistory(storage),true);assert.equal(loadClaimHistory(storage).entries.length,0)})
test('profile photo access fails safely when IndexedDB is unavailable',async()=>{const original=globalThis.indexedDB;delete globalThis.indexedDB;try{await assert.rejects(loadProfilePhoto(),/unavailable/)}finally{if(original)globalThis.indexedDB=original}})
