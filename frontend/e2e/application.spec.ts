import { test, expect, type Page } from '@playwright/test'

const browserErrors = new WeakMap<Page,string[]>()
test.beforeEach(async({page})=>{
  const errors:string[]=[];browserErrors.set(page,errors)
  page.on('pageerror',error=>errors.push(error.message))
  page.on('console',message=>{if(message.type()==='error'&&!message.text().includes('responded with a status of 503'))errors.push(message.text())})
  await page.context().addCookies([{name:'expense_session_csrf',value:'e2e-csrf',url:'http://127.0.0.1:18080',sameSite:'Lax'}])
  await page.route('**/auth/me',route=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({user:{id:'USER-E2E',email:'employee@example.test'},membership:{id:'MEM-E2E',company_id:'COMPANY-E2E',company_name:'Example',employee_id:'EMP-E2E',roles:['EMPLOYEE']}})}))
  await page.route('**/auth/login',route=>route.fulfill({status:200,contentType:'application/json',body:'{"authenticated":true}'}))
  await page.route('**/auth/activate',route=>route.fulfill({status:200,contentType:'application/json',body:'{"activated":true}'}))
  await page.route('**/auth/logout',route=>route.fulfill({status:204,body:''}))
  await page.route('**/claims/*/ai-explanation',route=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({deterministic_decision:'APPROVE',deterministic_explanation:'Saved decision',ai_status:'disabled',ai_generated:false,plain_language_explanation:'AI explanations are disabled. The deterministic policy result remains authoritative.',detected_issues:[],applicable_sections:[],findings:[],missing_information:[],corrective_actions:[],advisory_observations:[],sources:[]})}))
  await page.route('**/claims',async route=>{
    const body=route.request().postDataJSON() as Record<string,unknown>
    expect(route.request().headers()['x-csrf-token']).toBe('e2e-csrf')
    const amount=Number(body.amount);const billText=String(body.bill_text||'');const duplicate=body.invoice_number==='E2E-HIST-INV'
    const billMatch=billText.match(/(?:AMOUNT|TOTAL)\s*:\s*₹?\s*([\d,.]+)/i)
    const receiptAmount=billMatch?Number(billMatch[1].replaceAll(',','')):amount
    let decision='APPROVE',detected_issues:string[]=[],policy_rules=['B0','B3','B4','B5']
    if(duplicate){decision='REJECT';detected_issues=['Invoice has already been reimbursed.'];policy_rules=['B6']}
    else if(Math.abs(amount-receiptAmount)>0.01){decision='NEEDS_INFO';detected_issues=[`Claim amount ₹${amount.toFixed(2)} does not match bill amount ₹${receiptAmount.toFixed(2)}.`];policy_rules=['B4']}
    else if(body.category==='meal'&&amount>1200){decision='REJECT';detected_issues=[`Combined daily meal expenditure ₹${amount.toFixed(2)} exceeds the ₹1,200.00 daily limit.`];policy_rules=['B8']}
    await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({persistent_claim_id:'PERSISTED-E2E',claim_id:body.claim_id,workflow_status:'SUBMITTED',decision,detected_issues,policy_rules,explanation:detected_issues.join(' ')||'Claim complies with the benchmark policy.',review_flags:[]})})
  })
})
test.afterEach(async({page})=>expect(browserErrors.get(page)).toEqual([]))

async function receiptImage(page: Page, mimeType = 'image/png') {
  const base64 = await page.evaluate(async (mimeType) => {
    const canvas = document.createElement('canvas'); canvas.width = 1400; canvas.height = 760
    const context = canvas.getContext('2d')!; context.fillStyle = 'white'; context.fillRect(0,0,1400,760)
    context.fillStyle = '#111'; context.font = 'bold 42px Arial'
    ;['Riverside Café','Good Food. Good Mood.','123 Business Park, New York','Invoice No: GLC-2026-1042','Date: Dec 14, 2026 Time: 12:30 PM','Item Amount (₹)','Caesar Salad 14.00','Grilled Chicken Sandwich 16.00','Iced Tea 3.00','Chocolate Cake 7.00','Subtotal: 40.00','Tax (8%): 3.20','Total: ₹43.20'].forEach((line,index)=>context.fillText(line,40,60+index*52))
    const buffer=await new Promise<Blob>((resolve,reject)=>canvas.toBlob(blob=>blob?resolve(blob):reject(new Error('Could not create synthetic test receipt')),mimeType)).then(blob=>blob.arrayBuffer())
    const bytes=new Uint8Array(buffer);let binary=''
    for(let start=0;start<bytes.length;start+=0x8000)binary+=String.fromCharCode(...bytes.subarray(start,start+0x8000))
    return btoa(binary)
  },mimeType)
  return Buffer.from(base64,'base64')
}

async function fillRequiredClaim(page: Page) {
  await page.locator('#trip_purpose').fill('Synthetic browser test')
  await page.locator('#travel_start').fill('2026-05-10')
  await page.locator('#travel_end').fill('2026-05-10')
  await page.locator('#vendor').fill('City Cafe')
  await page.locator('#bill_date').fill('2026-05-10')
  await page.locator('#invoice_number').fill('E2E-INV-01')
  await page.locator('#amount').fill('245.00')
  await page.locator('#category').selectOption('meal')
}

test('navigates all pages and remains within desktop, tablet, and mobile viewports',async({page})=>{
  await page.goto('/')
  await expect(page.getByRole('heading',{name:'Dashboard'})).toBeVisible()
  for(const label of ['Submit Claim','Claim History','About','Dashboard']){
    await page.getByRole('button',{name:label,exact:true}).click()
    await expect(page.getByRole('heading',{name:label==='Submit Claim'?'Submit a claim':label==='Claim History'?'Claim history':label})).toBeVisible()
  }
  for(const [width,height] of [[1440,900],[800,900],[390,844]]){
    await page.setViewportSize({width,height})
    if(width===390){await page.getByRole('button',{name:'Open navigation'}).click();await expect(page.getByRole('navigation',{name:'Main navigation'})).toBeVisible();await page.getByRole('button',{name:'About',exact:true}).click();await expect(page.getByRole('heading',{name:'About'})).toBeVisible()}
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true)
  }
  if(await page.getByRole('button',{name:'Open navigation'}).isVisible()) await page.getByRole('button',{name:'Open navigation'}).click()
  await page.getByRole('button',{name:'Submit Claim',exact:true}).click()
  for(const [width,height] of [[1440,900],[800,900],[390,844]]){
    await page.setViewportSize({width,height})
    await expect(page.getByRole('heading',{name:'Upload Bill or Receipt'})).toBeVisible()
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true)
  }
})

test('TXT receipt is reviewed, mocked API decision appears in local history and dashboard counts',async({page})=>{
  await page.goto('/');await page.getByRole('button',{name:'Submit Claim',exact:true}).click()
  const claimId=await page.locator('#claim_id').inputValue()
  expect(claimId).toMatch(/^CLM-\d{4}-\d{4}$/)
  await page.getByRole('button',{name:'Review claim'}).click()
  await expect(page.getByRole('alert')).toContainText('required fields')
  await page.locator('#trip_purpose').fill('Client meeting')
  await page.locator('#travel_start').fill('2026-05-10')
  await page.locator('#travel_end').fill('2026-05-10')
  const bill='VENDOR: City Cafe\nDATE: 2026-05-10\nINVOICE: E2E-INV-01\nAMOUNT: 245.00\nCATEGORY: meal'
  await page.locator('[aria-label="Receipt drop zone"]').evaluate((element,text)=>{
    const data=new DataTransfer();data.items.add(new File([text as string],'bill.txt',{type:'text/plain'}))
    element.dispatchEvent(new DragEvent('dragover',{bubbles:true,cancelable:true,dataTransfer:data}))
    element.dispatchEvent(new DragEvent('drop',{bubbles:true,cancelable:true,dataTransfer:data}))
  },bill)
  await expect(page.getByText('bill.txt',{exact:true})).toBeVisible()
  await expect(page.locator('#vendor')).toHaveValue('City Cafe')
  await expect(page.locator('#invoice_number')).toHaveValue('E2E-INV-01')
  await expect(page.locator('#bill_date')).toHaveValue('2026-05-10')
  await expect(page.locator('#amount')).toHaveValue('245.00')
  await expect(page.locator('#category')).toHaveValue('meal')
  await page.getByRole('button',{name:'Review claim'}).click()
  await expect(page.getByRole('heading',{name:'Final Claim Review and Submit'})).toBeVisible()
  for(const value of [claimId,'EMP-E2E','Standard','Client meeting','2026-05-10 to 2026-05-10','E2E-INV-01','City Cafe','₹245.00','Meal']) await expect(page.getByText(value,{exact:true})).toBeVisible()
  await page.getByRole('button',{name:'Edit claim'}).click()
  await expect(page.locator('#employee_id')).toHaveValue('EMP-E2E')
  await page.getByRole('button',{name:'Review claim'}).click()
  await page.getByRole('button',{name:'Submit claim',exact:true}).click()
  await expect(page.getByRole('heading',{name:'Claim result'})).toBeVisible()
  await expect(page.getByText(/APPROVE|REJECT|NEEDS INFORMATION/).first()).toBeVisible()
  await page.getByRole('button',{name:'Claim History',exact:true}).click()
  await expect(page.getByText(claimId)).toBeVisible()
  await page.getByRole('button',{name:'Dashboard',exact:true}).click()
  await expect(page.getByText('1',{exact:true}).first()).toBeVisible()
  await page.getByRole('button',{name:'Claim History',exact:true}).click()
  await page.getByRole('button',{name:'Clear local history'}).click()
  await expect(page.getByText(claimId)).toHaveCount(0)
  await expect(page.getByRole('heading',{name:'No saved claim checks'})).toBeVisible()
})

test('blocks missing frontend fields and displays mocked API amount and meal policy results',async({page})=>{
  await page.goto('/');await page.getByRole('button',{name:'Submit Claim',exact:true}).click()
  await fillRequiredClaim(page)
  await page.getByRole('button',{name:'Review claim'}).click()
  await expect(page.getByRole('alert')).toContainText('required fields')
  await expect(page.locator('#bill_text')).toHaveAttribute('aria-invalid','true')
  await expect(page.getByRole('heading',{name:'Final Claim Review and Submit'})).toHaveCount(0)

  await page.goto('/');await page.getByRole('button',{name:'Submit Claim',exact:true}).click()
  await fillRequiredClaim(page);await page.locator('#vendor').fill('')
  await page.getByRole('button',{name:'Review claim'}).click()
  await expect(page.getByRole('alert')).toContainText('required fields')
  await expect(page.locator('#vendor')).toHaveAttribute('aria-invalid','true')

  await page.goto('/');await page.getByRole('button',{name:'Submit Claim',exact:true}).click()
  await fillRequiredClaim(page);await page.locator('#invoice_number').fill('')
  await page.getByRole('button',{name:'Review claim'}).click()
  await expect(page.getByRole('alert')).toContainText('required fields')
  await expect(page.locator('#invoice_number')).toHaveAttribute('aria-invalid','true')

  async function submitManualBill(amount:number, receiptAmount:number) {
    await page.goto('/');await page.getByRole('button',{name:'Submit Claim',exact:true}).click()
    await fillRequiredClaim(page);await page.locator('#amount').fill(String(amount))
    await page.getByText('Review or enter bill content sent to the checker').click()
    await page.locator('#bill_text').fill(`VENDOR: City Cafe\nDATE: 2026-05-10\nINVOICE: E2E-INV-01\nAMOUNT: ${receiptAmount.toFixed(2)}\nCATEGORY: meal`)
    await page.getByRole('button',{name:'Review claim'}).click()
    await page.getByRole('button',{name:'Submit claim',exact:true}).click()
    await expect(page.getByRole('heading',{name:'Claim result'})).toBeVisible()
  }

  await submitManualBill(600,500)
  await expect(page.getByRole('heading',{name:'NEEDS INFORMATION'})).toBeVisible()
  await expect(page.getByText('B4 Claim agrees with receipt')).toBeVisible()
  await expect(page.getByRole('listitem').filter({hasText:/Claim amount ₹600\.00 does not match bill amount ₹500\.00/})).toBeVisible()

  await submitManualBill(1300,1300)
  await expect(page.getByRole('heading',{name:'REJECT'})).toBeVisible()
  await expect(page.getByText('B8 Daily meal ceiling')).toBeVisible()
  await expect(page.getByRole('listitem').filter({hasText:/Combined daily meal expenditure ₹1300\.00 exceeds/})).toBeVisible()
})

test('authenticated claim submission uses bill_text, CSRF, and omits client identity and file paths',async({page})=>{
  let submitted:Record<string,unknown>|null=null
  await page.unroute('**/claims')
  await page.route('**/claims',async route=>{
    expect(route.request().headers()['x-csrf-token']).toBe('e2e-csrf')
    submitted=route.request().postDataJSON() as Record<string,unknown>
    await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({persistent_claim_id:'PERSISTED-E2E',claim_id:submitted.claim_id,workflow_status:'SUBMITTED',decision:'APPROVE',detected_issues:[],policy_rules:['B0'],explanation:'Valid',review_flags:[]})})
  })
  await page.goto('/');await page.getByRole('button',{name:'Submit Claim',exact:true}).click()
  await fillRequiredClaim(page)
  await page.getByText('Review or enter bill content sent to the checker').click()
  await page.locator('#bill_text').fill('VENDOR: City Cafe\nDATE: 2026-05-10\nINVOICE: E2E-INV-01\nAMOUNT: 245.00')
  await page.getByRole('button',{name:'Review claim'}).click()
  await page.getByRole('button',{name:'Submit claim',exact:true}).click()
  await expect(page.getByRole('heading',{name:'Claim result'})).toBeVisible()
  expect(submitted).not.toBeNull()
  for(const field of ['employee_id','employee_grade','company_id','bill_text_path'])expect(Object.hasOwn(submitted!,field)).toBe(false)
  expect(submitted!.bill_text).toContain('VENDOR: City Cafe')
  expect(submitted!.claim_id).toMatch(/^CLM-/)
})

test('uncertain submission retains the same claim ID across reload without storing receipt text',async({page})=>{
  let attempts=0
  const submittedIds:string[]=[]
  await page.unroute('**/claims')
  await page.route('**/claims',async route=>{
    const body=route.request().postDataJSON() as Record<string,unknown>
    submittedIds.push(String(body.claim_id));attempts+=1
    if(attempts===1){await route.fulfill({status:503,contentType:'application/json',body:'{"detail":"unavailable"}'});return}
    await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({persistent_claim_id:'PERSISTED-RETRY',claim_id:body.claim_id,workflow_status:'SUBMITTED',decision:'APPROVE',detected_issues:[],policy_rules:['B0'],explanation:'Saved',review_flags:[]})})
  })
  const enterClaim=async()=>{
    await page.locator('#trip_purpose').fill('Retry check')
    await page.locator('#travel_start').fill('2026-05-10');await page.locator('#travel_end').fill('2026-05-10')
    await page.locator('#vendor').fill('City Cafe');await page.locator('#bill_date').fill('2026-05-10');await page.locator('#invoice_number').fill('RETRY-INV')
    await page.locator('#amount').fill('245.00');await page.locator('#category').selectOption('meal')
    await page.getByText('Review or enter bill content sent to the checker').click()
    await page.locator('#bill_text').fill('VENDOR: City Cafe\nDATE: 2026-05-10\nINVOICE: RETRY-INV\nTOTAL: 245.00')
    await page.getByRole('button',{name:'Review claim'}).click()
  }
  await page.goto('/');await page.getByRole('button',{name:'Submit Claim',exact:true}).click()
  const firstId=await page.locator('#claim_id').inputValue()
  await enterClaim();await page.getByRole('button',{name:'Submit claim',exact:true}).click()
  await expect(page.getByRole('alert')).toContainText('temporarily unavailable')
  const stored=await page.evaluate(()=>JSON.stringify(localStorage))
  expect(stored).toContain(firstId);expect(stored).not.toContain('TOTAL: 245.00');expect(stored).not.toContain('e2e-csrf')
  await page.reload();await page.getByRole('button',{name:'Submit Claim',exact:true}).click()
  await expect(page.getByRole('status')).toContainText('previous submission may have completed')
  await expect(page.locator('#claim_id')).toHaveValue(firstId)
  await enterClaim();await page.getByRole('button',{name:'Submit claim',exact:true}).click()
  await expect(page.getByRole('heading',{name:'Claim result'})).toBeVisible()
  expect(submittedIds).toEqual([firstId,firstId])
})

test('image OCR extracts common receipt fields, flags conflicts, and sends reviewed values to a mocked API',async({page})=>{
  await page.goto('/');await page.getByRole('button',{name:'Submit Claim',exact:true}).click()
  const claimId=await page.locator('#claim_id').inputValue();expect(claimId).toMatch(/^CLM-\d{4}-\d{4}$/)
  await page.locator('#trip_purpose').fill('Client meeting')
  await page.locator('#travel_start').fill('2026-12-14');await page.locator('#travel_end').fill('2026-12-14');await page.locator('#vendor').fill('Green Leaf Cafe')
  await page.locator('#amount').fill('850')
  await page.getByLabel('Choose bill text or receipt').setInputFiles({name:'receipt.png',mimeType:'image/png',buffer:await receiptImage(page)})
  await expect(page.getByRole('status').filter({hasText:'Receipt text is ready'})).toBeVisible({timeout:90_000})
  await expect(page.locator('#bill_text')).toContainText('VENDOR: Riverside Café')
  await expect(page.locator('#bill_text')).toContainText('DATE: 2026-12-14')
  await expect(page.locator('#bill_text')).toContainText('INVOICE: GLC-2026-1042')
  await expect(page.locator('#bill_text')).not.toContainText('CATEGORY:')
  await expect(page.locator('#bill_date')).toHaveValue('2026-12-14')
  await expect(page.locator('#invoice_number')).toHaveValue('GLC-2026-1042')
  await expect(page.locator('#vendor')).toHaveValue('Green Leaf Cafe')
  await expect(page.locator('#amount')).toHaveValue('850')
  const amountReview=page.locator('li').filter({hasText:'amount'})
  await expect(amountReview).toContainText('43.20')
  await expect(amountReview).toContainText('₹850.00')
  await page.getByRole('button',{name:'Confirm ₹43.20'}).click()
  await expect(page.locator('#amount')).toHaveValue('43.20')
  await expect(page.locator('#bill_text')).toContainText('AMOUNT: 43.20')
  await expect(page.locator('li').filter({hasText:'vendor'})).toContainText('Riverside Café')
  await expect(page.locator('li').filter({hasText:'vendor'})).toContainText('Green Leaf Cafe')
  await expect(page.locator('#category')).toHaveValue('')
  await expect(page.getByRole('button',{name:'Confirm Meal suggestion'})).toBeVisible()
  await page.getByRole('button',{name:'Confirm Meal suggestion'}).click()
  await expect(page.locator('#category')).toHaveValue('meal')
  await page.locator('#category').selectOption('hotel')
  await expect(page.locator('#category')).toHaveValue('hotel')
  await page.locator('#category').selectOption('meal')
  await page.locator('#vendor').fill('Riverside Café')
  await page.getByRole('button',{name:'Review claim'}).click()
  await expect(page.getByRole('heading',{name:'Final Claim Review and Submit'})).toBeVisible()
  await expect(page.getByText(claimId,{exact:true})).toBeVisible()
  await expect(page.getByText('Riverside Café',{exact:true})).toBeVisible()
  await expect(page.getByText('₹43.20',{exact:true})).toBeVisible()
  await page.getByRole('button',{name:'Edit claim'}).click()
  await expect(page.locator('#amount')).toHaveValue('43.20')
  await page.getByRole('button',{name:'Review claim'}).click()
  await page.getByRole('button',{name:'Submit claim',exact:true}).click()
  await expect(page.getByRole('heading',{name:'Claim result'})).toBeVisible()
  await expect(page.getByRole('heading', { name: 'APPROVE' })).toBeVisible()
  await page.getByRole('button',{name:'Claim History',exact:true}).click()
  await expect(page.getByText(claimId)).toBeVisible()
})

test('JPG receipts show an image preview and OCR loading state',async({page})=>{
  await page.goto('/');await page.getByRole('button',{name:'Submit Claim',exact:true}).click()
  await page.getByLabel('Choose bill text or receipt').setInputFiles({name:'receipt.jpg',mimeType:'image/jpeg',buffer:await receiptImage(page,'image/jpeg')})
  await expect(page.getByText('receipt.jpg',{exact:true})).toBeVisible()
  await expect(page.getByAltText('Selected receipt preview')).toBeVisible()
  await expect(page.getByRole('status').filter({hasText:'Reading receipt'})).toBeVisible({timeout:20_000})
  await expect(page.getByRole('status').filter({hasText:'Receipt text is ready'})).toBeVisible({timeout:90_000})
})

test('rejects invalid receipt files and stores, reloads, changes and removes a local profile photo',async({page})=>{
  await page.goto('/')
  await page.getByRole('button',{name:'Submit Claim',exact:true}).click()
  await page.getByLabel('Choose bill text or receipt').setInputFiles({name:'not-supported.pdf',mimeType:'application/pdf',buffer:Buffer.from('not a receipt')})
  await expect(page.getByRole('alert')).toContainText('Choose a TXT, JPG, JPEG, or PNG')
  const profile=page.getByRole('button',{name:'Profile photo options'})
  await profile.click()
  const upload=page.getByLabel('Choose profile photo')
  await upload.setInputFiles({name:'profile.png',mimeType:'image/png',buffer:await receiptImage(page)})
  await expect(page.getByAltText('Local profile')).toBeVisible()
  await page.reload();await expect(page.getByAltText('Local profile')).toBeVisible()
  await page.getByRole('button',{name:'Profile photo options'}).click()
  await page.getByRole('button',{name:'Change photo'}).click()
  await page.getByLabel('Choose profile photo').setInputFiles({name:'new-profile.png',mimeType:'image/png',buffer:await receiptImage(page)})
  await expect(page.getByAltText('Local profile')).toBeVisible()
  await page.getByRole('button',{name:'Profile photo options'}).click()
  await page.getByRole('button',{name:'Remove photo'}).click()
  await expect(page.getByAltText('Local profile')).toHaveCount(0)
})

test('shows a safe API error message on service unavailability',async({page})=>{
  await page.route('**/claims',route=>route.fulfill({status:503,body:'private database diagnostic'}))
  await page.goto('/');await page.getByRole('button',{name:'Submit Claim',exact:true}).click()
  await fillRequiredClaim(page);await page.getByText('Review or enter bill content sent to the checker').click();await page.locator('#bill_text').fill('VENDOR: City Cafe\nDATE: 2026-05-10\nINVOICE: E2E-INV-01\nAMOUNT: 245.00\nCATEGORY: meal')
  await page.getByRole('button',{name:'Review claim'}).click()
  await page.getByRole('button',{name:'Submit claim',exact:true}).click()
  await expect(page.getByRole('alert')).toContainText('temporarily unavailable')
  await expect(page.getByRole('alert')).not.toContainText('private database diagnostic')
})

test('unauthenticated login restores profile after success and shows generic failure',async({page})=>{
  let authenticated=false
  await page.unroute('**/auth/me')
  await page.route('**/auth/me',route=>authenticated?route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({user:{id:'U1',email:'employee@example.test'},membership:{id:'M1',company_id:'C1',company_name:'Example',employee_id:'EMP-E2E',roles:['EMPLOYEE']}})}):route.fulfill({status:401,body:'Authentication failed.'}))
  await page.route('**/auth/login',async route=>{const body=route.request().postDataJSON() as {email:string,password:string};if(body.password==='wrong-password')await route.fulfill({status:401,body:'Authentication failed.'});else{authenticated=true;await route.fulfill({status:200,contentType:'application/json',body:'{"authenticated":true}'})}})
  await page.goto('/');await expect(page.getByRole('heading',{name:'Sign in'})).toBeVisible()
  await page.locator('#login-email').fill('employee@example.test');await page.locator('#login-password').fill('wrong-password');await page.getByRole('button',{name:'Sign in'}).click()
  await expect(page.getByRole('alert')).toContainText('Email or password is incorrect')
  await expect(page.getByRole('alert')).not.toContainText('wrong-password')
  await page.locator('#login-password').fill('correct-password');await page.getByRole('button',{name:'Sign in'}).click()
  await expect(page.getByRole('heading',{name:'Dashboard'})).toBeVisible()
})

test('a 401 during claim submission returns to sign in while a 403 preserves the session',async({page})=>{
  await page.route('**/claims',route=>route.fulfill({status:403,body:'Forbidden'}))
  await page.goto('/');await page.getByRole('button',{name:'Submit Claim',exact:true}).click();await fillRequiredClaim(page)
  await page.getByText('Review or enter bill content sent to the checker').click();await page.locator('#bill_text').fill('VENDOR: City Cafe\nDATE: 2026-05-10\nINVOICE: E2E-INV-01\nAMOUNT: 245.00')
  await page.getByRole('button',{name:'Review claim'}).click();await page.getByRole('button',{name:'Submit claim',exact:true}).click()
  await expect(page.getByRole('alert')).toContainText('denied')
  await expect(page.getByRole('button',{name:'Sign out'})).toBeVisible()
  await page.unroute('**/claims');await page.route('**/claims',route=>route.fulfill({status:401,body:'Authentication failed.'}))
  await page.getByRole('button',{name:'Submit claim',exact:true}).click();await page.getByRole('button',{name:'Review claim'}).click();await page.getByRole('button',{name:'Submit claim',exact:true}).click()
  await expect(page.getByRole('heading',{name:'Sign in'})).toBeVisible()
})

test('activation sends the one-time URL token, removes it from the address bar, and reports success',async({page})=>{
  await page.unroute('**/auth/me');await page.route('**/auth/me',route=>route.fulfill({status:401,body:'Authentication failed.'}))
  let activationBody:Record<string,string>|null=null
  await page.route('**/auth/activate',async route=>{activationBody=route.request().postDataJSON() as Record<string,string>;await route.fulfill({status:200,contentType:'application/json',body:'{"activated":true}'})})
  const token='a'.repeat(43)
  await page.goto(`/activate?activation_token=${token}`)
  await page.locator('#activation-password').fill('correct horse battery')
  await page.locator('#activation-confirm').fill('correct horse battery')
  await page.getByRole('button',{name:'Set password'}).click()
  await expect(page.getByRole('status')).toContainText('account is ready')
  expect(new URL(page.url()).search).toBe('')
  expect(activationBody).toEqual({activation_token:token,password:'correct horse battery'})
})
