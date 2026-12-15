import test from 'node:test'
import assert from 'node:assert/strict'
import { CLAIM_HISTORY_KEY, CLAIM_ID_COUNTER_KEY, PENDING_SUBMISSION_KEY, clearClaimHistory, clearPendingSubmissionId, generateClaimId, getPendingSubmissionId, loadClaimHistory, saveClaimResult, setPendingSubmissionId } from '../src/storage/claimHistory.mjs'
import { loadProfilePhoto } from '../src/storage/profilePhoto.mjs'

class MemoryStorage { values=new Map();getItem(k){return this.values.get(k)||null}setItem(k,v){this.values.set(k,v)}removeItem(k){this.values.delete(k)} }
const result={claim_id:'C-1',decision:'REJECT',detected_issues:['B6 duplicate'],policy_rules:['B6'],explanation:'Duplicate invoice'}
const claim={claim_id:'C-1',employee_id:'E-1',employee_grade:'standard',trip_purpose:'Visit',travel_start:'2026-05-01',travel_end:'2026-05-01',vendor:'Cafe',bill_date:'2026-05-01',invoice_number:'I-1',amount:22.5,category:'meal',bill_text:'receipt secret text'}
const memberA='membership-company-a', memberB='membership-company-b'

test('saves actual result summary and minimal claim details in browser storage',()=>{
 const storage=new MemoryStorage();const saved=saveClaimResult(result,claim,memberA,storage);assert.equal(saved.saved,true)
 const loaded=loadClaimHistory(storage,memberA);assert.equal(loaded.entries.length,1);assert.equal(loaded.entries[0].decision,'REJECT');assert.equal(loaded.entries[0].amount,22.5)
 const serialized=storage.getItem(CLAIM_HISTORY_KEY);assert.doesNotMatch(serialized,/receipt secret text|invoice_number|vendor/);assert.equal(loaded.entries[0].employee_id,'E-1')
})
test('handles corrupt and unavailable localStorage gracefully',()=>{
 const storage=new MemoryStorage();storage.setItem(CLAIM_HISTORY_KEY,'invalid');assert.deepEqual(loadClaimHistory(storage,memberA),{entries:[],available:false})
 assert.equal(loadClaimHistory({getItem(){throw new Error('blocked')}},memberA).available,false)
 assert.equal(saveClaimResult(result,claim,memberA,{getItem(){throw new Error('blocked')}}).saved,false)
})
test('clears only this membership history and preserves other tenants',()=>{
 const storage=new MemoryStorage();saveClaimResult(result,claim,memberA,storage);saveClaimResult({...result,claim_id:'C-2'},{...claim,claim_id:'C-2'},memberB,storage)
 assert.equal(clearClaimHistory(storage,memberB),true)
 assert.equal(loadClaimHistory(storage,memberA).entries.length,1);assert.equal(loadClaimHistory(storage,memberB).entries.length,0)
})
test('identical employee IDs in different companies have isolated history',()=>{
 const storage=new MemoryStorage();saveClaimResult(result,claim,memberA,storage);saveClaimResult({...result,claim_id:'C-2'},{...claim,claim_id:'C-2'},memberB,storage)
 assert.equal(loadClaimHistory(storage,memberA).entries.length,1);assert.equal(loadClaimHistory(storage,memberB).entries.length,1)
 assert.equal(loadClaimHistory(storage,memberA).entries[0].claim_id,'C-1');assert.equal(loadClaimHistory(storage,memberB).entries[0].claim_id,'C-2')
})
test('missing membership identity fails closed for reading, adding, and clearing',()=>{
 const storage=new MemoryStorage();saveClaimResult(result,claim,memberA,storage)
 assert.equal(loadClaimHistory(storage).entries.length,0);assert.equal(saveClaimResult(result,claim,'',storage).saved,false)
 assert.equal(clearClaimHistory(storage),false);assert.equal(loadClaimHistory(storage,memberA).entries.length,1)
})
test('generates sequential claim IDs that skip this membership history IDs',()=>{
 const storage=new MemoryStorage()
 const date=new Date('2026-12-15T12:00:00Z')
 assert.equal(generateClaimId(storage,date,memberA),'CLM-2026-0001')
 storage.setItem(CLAIM_HISTORY_KEY,JSON.stringify([
  {...result,local_id:'a',submitted_at:'2026-12-14T00:00:00Z',amount:1,category:'meal',bill_date:'2026-12-14',claim_id:'CLM-2026-0001'},
  {...result,local_id:'b',submitted_at:'2026-12-13T00:00:00Z',amount:1,category:'meal',bill_date:'2026-12-13',claim_id:'CLM-2026-0003'},
 ]))
 assert.equal(generateClaimId(storage,date,memberA),'CLM-2026-0002')
 assert.equal(storage.getItem(`${CLAIM_ID_COUNTER_KEY}:${encodeURIComponent(memberA)}`),'3')
 clearClaimHistory(storage,memberA)
 assert.equal(generateClaimId(storage,date,memberA),'CLM-2026-0003')
})
test('pending retry survives a new page instance with only the claim ID persisted',()=>{
 const storage=new MemoryStorage();assert.equal(setPendingSubmissionId(memberA,'CLM-RETRY',storage),true)
 const reloadedId=getPendingSubmissionId(memberA,new MemoryStorageProxy(storage))
 assert.equal(reloadedId,'CLM-RETRY')
 const serialized=[...storage.values.entries()].map(([key,value])=>`${key}=${value}`).join('\n')
 assert.match(serialized,new RegExp(PENDING_SUBMISSION_KEY));assert.doesNotMatch(serialized,/receipt secret text|session-token|csrf-token|password/i)
 assert.equal(clearPendingSubmissionId(memberA,storage),true);assert.equal(getPendingSubmissionId(memberA,storage),'')
})
test('a new claim starts with a fresh generated ID after explicit abandonment',()=>{
 const storage=new MemoryStorage();setPendingSubmissionId(memberA,'CLM-OLD',storage);clearPendingSubmissionId(memberA,storage)
 assert.notEqual(generateClaimId(storage,new Date('2026-12-15T12:00:00Z'),memberA),'CLM-OLD')
})
test('profile photo access fails safely when IndexedDB is unavailable',async()=>{const original=globalThis.indexedDB;delete globalThis.indexedDB;try{await assert.rejects(loadProfilePhoto(),/unavailable/)}finally{if(original)globalThis.indexedDB=original}})

function MemoryStorageProxy(source) { return { getItem(key){return source.getItem(key)}, setItem(key,value){source.setItem(key,value)}, removeItem(key){source.removeItem(key)} } }
