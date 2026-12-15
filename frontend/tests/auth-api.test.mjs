import test from 'node:test'
import assert from 'node:assert/strict'
import { activateAccount, getClaimAIExplanation, getCurrentUser, login, logout, submitAuthenticatedClaim } from '../src/api/client.mjs'

const claim = { claim_id:'CLM-1', employee_id:'EMP-private', employee_grade:'G5-private', trip_purpose:'Meeting', travel_start:'2026-05-01', travel_end:'2026-05-01', vendor:'Cafe', bill_date:'2026-05-01', invoice_number:'INV-1', amount:43.2, category:'meal', bill_text:'VENDOR: Cafe\nAMOUNT: 43.20', bill_text_path:'C:/private/receipt.txt' }
const profile = { user:{id:'U1',email:'staff@example.test'}, membership:{id:'M1',company_id:'C1',company_name:'Example',employee_id:'E1',roles:['EMPLOYEE']} }

test('login uses the real endpoint, cookies, and never exposes password in returned data', async () => {
  let request
  const result = await login({email:'staff@example.test',password:'private-password',baseUrl:'https://api.example.test',fetchImpl:async(url,init)=>{request={url,init};return new Response('{"authenticated":true}',{status:200})}})
  assert.equal(request.url,'https://api.example.test/auth/login')
  assert.equal(request.init.credentials,'include')
  assert.deepEqual(JSON.parse(request.init.body),{email:'staff@example.test',password:'private-password'})
  assert.deepEqual(result,{authenticated:true})
})

test('/auth/me restores only the profile supplied by the server', async () => {
  let request
  const result=await getCurrentUser({baseUrl:'https://api.example.test',fetchImpl:async(url,init)=>{request={url,init};return new Response(JSON.stringify(profile),{status:200})}})
  assert.equal(request.url,'https://api.example.test/auth/me');assert.equal(request.init.credentials,'include');assert.deepEqual(result,profile)
})

test('activation sends token only to the activation endpoint and handles invalid tokens generically', async () => {
  let request
  await activateAccount({activation_token:'a'.repeat(43),password:'long-enough-password',baseUrl:'https://api.test',fetchImpl:async(url,init)=>{request={url,init};return new Response('{"activated":true}',{status:200})}})
  assert.equal(request.url,'https://api.test/auth/activate');assert.equal(request.init.credentials,'include')
  await assert.rejects(activateAccount({activation_token:'a'.repeat(43),password:'x',baseUrl:'https://api.test',fetchImpl:async()=>new Response('private backend detail',{status:400})}),error=>error.status===400&&/invalid, expired, or already used/.test(error.message)&&!error.message.includes('private backend'))
})

test('activation validation errors distinguish token problems from password rules safely', async () => {
  for (const [field, expected] of [
    ['activation_token', 'activation link is malformed or incomplete'],
    ['password', 'password that meets the password requirements'],
  ]) {
    await assert.rejects(activateAccount({activation_token:'private-activation-token',password:'private-password',baseUrl:'https://api.test',fetchImpl:async()=>new Response(JSON.stringify({detail:[{loc:['body',field],msg:'invalid',input:`private-${field}`}]}),{status:422})}), error => error.status===422 && error.message.includes(expected) && !error.message.includes('private-'))
  }
})

test('authenticated submission sends CSRF and bill_text but no client identity or file path', async (t) => {
  const oldDocument=globalThis.document
  globalThis.document={cookie:'expense_session=not-readable; expense_session_csrf=csrf-value'}
  t.after(()=>{if(oldDocument===undefined)delete globalThis.document;else globalThis.document=oldDocument})
  let request
  const result=await submitAuthenticatedClaim(claim,{baseUrl:'https://api.test',csrfCookieName:'expense_session_csrf',csrfHeaderName:'X-CSRF-Token',fetchImpl:async(url,init)=>{request={url,init};return new Response(JSON.stringify({persistent_claim_id:'P1',claim_id:'CLM-1',workflow_status:'SUBMITTED',decision:'APPROVE',detected_issues:[],policy_rules:['B0'],explanation:'Valid',review_flags:[]}),{status:200})}})
  assert.equal(request.url,'https://api.test/claims');assert.equal(request.init.method,'POST');assert.equal(request.init.credentials,'include')
  assert.equal(request.init.headers['X-CSRF-Token'],'csrf-value')
  const body=JSON.parse(request.init.body)
  assert.equal(body.bill_text,claim.bill_text)
  for(const forbidden of ['company_id','employee_id','employee_grade','bill_text_path'])assert.equal(Object.hasOwn(body,forbidden),false)
  assert.equal(result.decision,'APPROVE')
})

test('logout uses configured CSRF cookie/header and credentials', async (t) => {
  const oldDocument=globalThis.document
  globalThis.document={cookie:'configured_csrf=token-1'}
  t.after(()=>{if(oldDocument===undefined)delete globalThis.document;else globalThis.document=oldDocument})
  let request
  await logout({baseUrl:'https://api.test',csrfCookieName:'configured_csrf',csrfHeaderName:'X-Configured-CSRF',fetchImpl:async(url,init)=>{request={url,init};return new Response(null,{status:204})}})
  assert.equal(request.url,'https://api.test/auth/logout');assert.equal(request.init.credentials,'include');assert.equal(request.init.headers['X-Configured-CSRF'],'token-1')
})

test('401 and 403 remain distinguishable without reflecting backend response text', async () => {
  await assert.rejects(
    getCurrentUser({baseUrl:'https://api.test',fetchImpl:async()=>new Response('secret',{status:401})}),
    error=>error.status===401&&/session has expired/.test(error.message)&&!error.message.includes('secret'),
  )
  await assert.rejects(
    submitAuthenticatedClaim(claim,{baseUrl:'https://api.test',csrfCookieName:'missing',csrfHeaderName:'X-CSRF-Token',fetchImpl:async()=>new Response('secret',{status:403})}),
    error=>error.status===403&&/denied/.test(error.message)&&!error.message.includes('secret'),
  )
})

test('claim validation errors identify field names without reflecting submitted values', async () => {
  await assert.rejects(
    submitAuthenticatedClaim(claim,{baseUrl:'https://api.test',csrfCookieName:'missing',csrfHeaderName:'X-CSRF-Token',fetchImpl:async()=>new Response(JSON.stringify({detail:[{loc:['body','amount'],msg:'Invalid amount',input:'private-amount-value'}]}),{status:422})}),
    error=>error.status===422&&error.message.includes('amount')&&!error.message.includes('private-amount-value'),
  )
})

test('AI explanation uses the authenticated company-scoped read route and validates its response',async()=>{
  let request
  const explanation={deterministic_decision:'NEEDS_INFO',deterministic_explanation:'Receipt incomplete',ai_status:'disabled',ai_generated:false,plain_language_explanation:'AI explanations are disabled.',detected_issues:['B3 missing receipt'],applicable_sections:[],findings:[],missing_information:[],corrective_actions:[],advisory_observations:[],sources:[]}
  const result=await getClaimAIExplanation('CLAIM/1',{baseUrl:'https://api.test',fetchImpl:async(url,init)=>{request={url,init};return new Response(JSON.stringify(explanation),{status:200})}})
  assert.equal(request.url,'https://api.test/claims/CLAIM%2F1/ai-explanation');assert.equal(request.init.credentials,'include');assert.deepEqual(result,explanation)
  await assert.rejects(getClaimAIExplanation('C1',{baseUrl:'https://api.test',fetchImpl:async()=>new Response('{"unexpected":true}',{status:200})}),error=>/unexpected response/.test(error.message))
})

test('uncertain claim failure explains that the retry identifier is retained',async()=>{
  await assert.rejects(submitAuthenticatedClaim(claim,{baseUrl:'https://api.test',fetchImpl:async()=>new Response('unavailable',{status:503})}),error=>error.status===503&&error.message.includes('retry identifier is saved'))
})
