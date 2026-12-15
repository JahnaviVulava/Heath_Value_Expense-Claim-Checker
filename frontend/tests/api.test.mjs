import test from 'node:test'
import assert from 'node:assert/strict'
import { ApiRequestError, checkClaim, getApiHealth, submitAuthenticatedClaim } from '../src/api/client.mjs'

const payload={claim_id:'C-1',employee_id:'E-1',employee_grade:'standard',trip_purpose:'Visit',travel_start:'2026-05-01',travel_end:'2026-05-01',vendor:'Cafe',bill_date:'2026-05-01',invoice_number:'I-1',amount:10,category:'meal',bill_text:'VENDOR: Cafe'}
const result={claim_id:'C-1',decision:'APPROVE',detected_issues:[],policy_rules:['B0'],explanation:'Valid'}
test('claim client posts only the supplied API payload and returns the service result',async()=>{
 let seen
 const returned=await checkClaim(payload,{baseUrl:'https://api.example.test/',fetchImpl:async(url,init)=>{seen={url,init};return new Response(JSON.stringify(result),{status:200})}})
 assert.equal(seen.url,'https://api.example.test/claims/check');assert.equal(seen.init.method,'POST');assert.deepEqual(JSON.parse(seen.init.body),payload);assert.deepEqual(returned,result)
})
test('health check validates real API response',async()=>{assert.deepEqual(await getApiHealth({baseUrl:'https://api.test',fetchImpl:async()=>new Response('{"status":"ok"}',{status:200})}),{status:'ok'})})
test('authenticated claim sends operational approval and train metadata without client identity', async()=>{
 let sent
 const payload={claim_id:'C-2',employee_id:'spoof',employee_grade:'spoof',company_id:'spoof',trip_purpose:'Travel',travel_start:'2026-05-01',travel_end:'2026-05-01',vendor:'Rail',bill_date:'2026-05-01',invoice_number:'R-1',amount:10,category:'train',train_class:'2A',manager_approval_reference:'APR-2',bill_text:'ticket'}
 await submitAuthenticatedClaim(payload,{baseUrl:'https://api.test',fetchImpl:async(url,init)=>{sent={url,init};return new Response(JSON.stringify(result),{status:200})}})
 const body=JSON.parse(sent.init.body)
 assert.equal(sent.url,'https://api.test/claims')
 assert.equal(body.train_class,'2A');assert.equal(body.manager_approval_reference,'APR-2')
 assert.equal('employee_id' in body,false);assert.equal('employee_grade' in body,false);assert.equal('company_id' in body,false)
})
test('422 response returns useful validation errors without backend internals',async()=>{
 await assert.rejects(checkClaim(payload,{baseUrl:'https://api.test',fetchImpl:async()=>new Response(JSON.stringify({detail:[{loc:['body','amount'],msg:'Input should be greater than or equal to 0'}]}),{status:422})}),e=>e instanceof ApiRequestError&&e.status===422&&/amount/.test(e.message))
})
test('503, connection errors, timeout and unexpected result are handled safely',async()=>{
 await assert.rejects(checkClaim(payload,{baseUrl:'https://api.test',fetchImpl:async()=>new Response('private SQL detail',{status:503})}),/temporarily unavailable/)
 await assert.rejects(checkClaim(payload,{baseUrl:'https://api.test',fetchImpl:async()=>{throw new Error('credential secret')}}),e=>!e.message.includes('credential'))
 await assert.rejects(checkClaim(payload,{baseUrl:'https://api.test',fetchImpl:async()=>new Response('{}',{status:200})}),/unexpected claim result/)
 await assert.rejects(checkClaim(payload),/API URL is not configured/)
})
